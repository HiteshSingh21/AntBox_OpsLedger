"""Vector retrieval over ingested policy chunks with confidence-based abstention."""

from dataclasses import asdict, dataclass
import math
import os
import re
from typing import Any, Callable, Protocol

from app.knowledge.citations import format_citation
from app.knowledge.ingestion import PolicyChunk, ingest_policy_documents

DEFAULT_EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "all-MiniLM-L6-v2")
DEFAULT_CONFIDENCE_THRESHOLD = float(os.getenv("RETRIEVAL_CONFIDENCE_THRESHOLD", "0.35"))
DEFAULT_RRF_K = 60

_TOKEN_RE = re.compile(r"[a-z0-9]+")


class EmbeddingProvider(Protocol):
    """Protocol for text embedding backends."""

    def embed(self, texts: list[str]) -> list[list[float]]:
        ...


class SentenceTransformerEmbedder:
    """Lazy-loaded sentence-transformers embedding provider."""

    def __init__(self, model_name: str = DEFAULT_EMBEDDING_MODEL) -> None:
        self.model_name = model_name
        self._model: Any = None

    def _load(self) -> Any:
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name)
        return self._model

    def embed(self, texts: list[str]) -> list[list[float]]:
        model = self._load()
        vectors = model.encode(texts, normalize_embeddings=True)
        return [list(map(float, vec)) for vec in vectors]


class LocalBowEmbedder:
    """Lightweight deterministic TF-IDF-style bag-of-words embedder fallback.

    Useful when sentence-transformers or external embedding APIs are unavailable
    (for example, offline unit tests). Uses a fixed vocabulary fitted on the corpus.
    """

    def __init__(self) -> None:
        self._vocab: dict[str, int] = {}
        self._idf: list[float] = []

    def fit(self, corpus: list[str]) -> None:
        doc_freq: dict[str, int] = {}
        for text in corpus:
            tokens = set(_TOKEN_RE.findall(text.lower()))
            for tok in tokens:
                doc_freq[tok] = doc_freq.get(tok, 0) + 1

        self._vocab = {tok: idx for idx, tok in enumerate(sorted(doc_freq.keys()))}
        n_docs = max(len(corpus), 1)
        self._idf = [
            math.log((1 + n_docs) / (1 + doc_freq[tok])) + 1.0
            for tok in sorted(doc_freq.keys())
        ]

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not self._vocab:
            self.fit(texts)
        dim = len(self._vocab)
        oov_idf = max(self._idf) if self._idf else 1.0
        vectors: list[list[float]] = []
        for text in texts:
            counts: dict[int, float] = {}
            oov_sq_norm = 0.0
            for tok in _TOKEN_RE.findall(text.lower()):
                idx = self._vocab.get(tok)
                if idx is not None:
                    counts[idx] = counts.get(idx, 0.0) + 1.0
                else:
                    oov_sq_norm += oov_idf * oov_idf
            vec = [0.0] * dim
            for idx, count in counts.items():
                vec[idx] = count * self._idf[idx]
            norm = math.sqrt(sum(v * v for v in vec) + oov_sq_norm)
            if norm > 0:
                vec = [v / norm for v in vec]
            vectors.append(vec)
        return vectors


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    # Preserve sub-unit L2 norms (e.g. OOV-penalized TF-IDF query vectors).
    return dot / (max(norm_a, 1.0) * max(norm_b, 1.0))


@dataclass
class RetrievedChunk:
    """Single retrieved policy chunk with similarity score and formatted citation."""

    chunk_id: str
    document_id: str
    section: str
    text: str
    effective_from: str
    category: str
    priority: str
    score: float
    citation: str
    rrf_score: float = 0.0
    bm25_score: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RetrievalResult:
    """Response from policy retrieval including abstention flag."""

    query: str
    results: list[RetrievedChunk]
    top_score: float
    threshold: float
    abstain: bool
    backend: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "results": [r.to_dict() for r in self.results],
            "top_score": self.top_score,
            "threshold": self.threshold,
            "abstain": self.abstain,
            "backend": self.backend,
        }


class PolicyRetriever:
    """In-memory vector retriever over policy chunks with confidence threshold."""

    def __init__(
        self,
        chunks: list[PolicyChunk] | None = None,
        embedder: EmbeddingProvider | None = None,
        embed_fn: Callable[[list[str]], list[list[float]]] | None = None,
        confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
        use_local_fallback: bool = True,
    ) -> None:
        self.chunks: list[PolicyChunk] = chunks if chunks is not None else ingest_policy_documents()
        self.confidence_threshold = confidence_threshold
        self._embed_fn = embed_fn
        self._embedder = embedder
        self.backend = "custom" if (embedder is not None or embed_fn is not None) else "sentence-transformers"

        if self._embed_fn is None and self._embedder is None:
            use_st = os.getenv("USE_SENTENCE_TRANSFORMERS", "false").lower() in ("1", "true", "yes")
            if use_st:
                try:
                    import sentence_transformers  # noqa: F401

                    self._embedder = SentenceTransformerEmbedder()
                    self.backend = "sentence-transformers"
                except Exception:
                    if not use_local_fallback:
                        raise
                    bow = LocalBowEmbedder()
                    bow.fit([self._chunk_text(c) for c in self.chunks])
                    self._embedder = bow
                    self.backend = "local-bow-tfidf"
            else:
                bow = LocalBowEmbedder()
                bow.fit([self._chunk_text(c) for c in self.chunks])
                self._embedder = bow
                self.backend = "local-bow-tfidf"

        self._embeddings: list[list[float]] = self._embed([self._chunk_text(c) for c in self.chunks])
        self._tokenized_corpus: list[list[str]] = [
            _TOKEN_RE.findall(self._chunk_text(c).lower()) for c in self.chunks
        ]
        self._bm25: Any = None
        if self._tokenized_corpus:
            try:
                from rank_bm25 import BM25Okapi

                self._bm25 = BM25Okapi(self._tokenized_corpus)
            except Exception:
                self._bm25 = None

    @staticmethod
    def _chunk_text(chunk: PolicyChunk) -> str:
        return f"{chunk.document_id} {chunk.category} {chunk.text}"

    def _embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if self._embed_fn is not None:
            return self._embed_fn(texts)
        assert self._embedder is not None
        return self._embedder.embed(texts)

    def retrieve(
        self,
        query: str,
        top_k: int = 5,
        confidence_threshold: float | None = None,
        rrf_k: int = DEFAULT_RRF_K,
    ) -> RetrievalResult:
        """Hybrid BM25 + vector retrieval merged via Reciprocal Rank Fusion (k=60).

        Uses vector cosine similarity for the abstention confidence threshold so
        unknown queries still return abstain=True.
        """
        threshold = self.confidence_threshold if confidence_threshold is None else confidence_threshold
        if not query.strip() or not self.chunks:
            return RetrievalResult(
                query=query,
                results=[],
                top_score=0.0,
                threshold=threshold,
                abstain=True,
                backend=self.backend,
            )

        query_vec = self._embed([query])[0]
        vector_scores = [
            float(_cosine_similarity(query_vec, doc_vec))
            for doc_vec in self._embeddings
        ]
        top_score = max(vector_scores) if vector_scores else 0.0
        abstain = top_score < threshold

        # Rank indices by vector similarity (1-indexed for RRF)
        vector_order = sorted(
            range(len(self.chunks)),
            key=lambda i: vector_scores[i],
            reverse=True,
        )
        rrf_scores: dict[int, float] = {}
        for rank, idx in enumerate(vector_order, start=1):
            rrf_scores[idx] = rrf_scores.get(idx, 0.0) + (1.0 / (rrf_k + rank))

        # BM25 keyword retrieval + RRF merge
        bm25_scores: list[float] = [0.0] * len(self.chunks)
        if self._bm25 is not None:
            query_tokens = _TOKEN_RE.findall(query.lower())
            if query_tokens:
                raw_bm25 = self._bm25.get_scores(query_tokens)
                bm25_scores = [float(s) for s in raw_bm25]
                bm25_order = sorted(
                    range(len(self.chunks)),
                    key=lambda i: bm25_scores[i],
                    reverse=True,
                )
                for rank, idx in enumerate(bm25_order, start=1):
                    rrf_scores[idx] = rrf_scores.get(idx, 0.0) + (1.0 / (rrf_k + rank))

        # Sort primarily by fused RRF score, tie-break by vector similarity
        merged_order = sorted(
            range(len(self.chunks)),
            key=lambda i: (rrf_scores.get(i, 0.0), vector_scores[i]),
            reverse=True,
        )

        results = [
            RetrievedChunk(
                chunk_id=self.chunks[idx].chunk_id,
                document_id=self.chunks[idx].document_id,
                section=self.chunks[idx].section,
                text=self.chunks[idx].text,
                effective_from=self.chunks[idx].effective_from,
                category=self.chunks[idx].category,
                priority=self.chunks[idx].priority,
                score=round(vector_scores[idx], 4),
                citation=format_citation(self.chunks[idx].document_id, self.chunks[idx].section),
                rrf_score=round(rrf_scores.get(idx, 0.0), 6),
                bm25_score=round(bm25_scores[idx], 4),
            )
            for idx in merged_order[:top_k]
        ]

        return RetrievalResult(
            query=query,
            results=results,
            top_score=round(top_score, 4),
            threshold=threshold,
            abstain=abstain,
            backend=f"{self.backend}+bm25-rrf" if self._bm25 is not None else self.backend,
        )
