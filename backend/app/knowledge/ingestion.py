"""Parse operational policy markdown files into metadata-tagged chunks."""

from dataclasses import asdict, dataclass
from pathlib import Path
import re
from typing import Any

DEFAULT_DOCUMENTS_DIR = Path(__file__).resolve().parents[2] / "documents"

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?", re.DOTALL)
_SECTION_HEADING_RE = re.compile(r"^##\s+Section\s+([0-9]+(?:\.[0-9]+)*)(?:\s*:\s*(.*))?$", re.MULTILINE)


@dataclass
class PolicyChunk:
    """Metadata-tagged chunk extracted from a policy markdown file."""

    chunk_id: str
    document_id: str
    section: str
    section_title: str
    text: str
    effective_from: str
    category: str
    priority: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _parse_frontmatter(content: str) -> tuple[dict[str, str], str]:
    """Extract simple key: value YAML frontmatter and return (metadata, body)."""
    match = _FRONTMATTER_RE.match(content)
    if not match:
        return {}, content

    raw_meta = match.group(1)
    body = content[match.end():]
    meta: dict[str, str] = {}
    for line in raw_meta.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        meta[key.strip()] = value.strip()
    return meta, body


def parse_policy_file(file_path: Path) -> list[PolicyChunk]:
    """Parse a single policy markdown file into section-level PolicyChunk objects."""
    raw = file_path.read_text(encoding="utf-8")
    meta, body = _parse_frontmatter(raw)

    document_id = meta.get("document_id", file_path.stem)
    effective_from = meta.get("effective_from", "1970-01-01")
    category = meta.get("category", "general")
    priority = meta.get("priority", "standard")

    matches = list(_SECTION_HEADING_RE.finditer(body))
    if not matches:
        text = body.strip()
        if not text:
            return []
        return [
            PolicyChunk(
                chunk_id=f"{document_id}::0.0",
                document_id=document_id,
                section="0.0",
                section_title=document_id,
                text=text,
                effective_from=effective_from,
                category=category,
                priority=priority,
            )
        ]

    chunks: list[PolicyChunk] = []
    for idx, match in enumerate(matches):
        section_num = match.group(1).strip()
        section_title = (match.group(2) or "").strip()
        start = match.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(body)
        section_body = body[start:end].strip()

        full_text = f"Section {section_num}: {section_title}\n{section_body}".strip()
        chunks.append(
            PolicyChunk(
                chunk_id=f"{document_id}::{section_num}",
                document_id=document_id,
                section=section_num,
                section_title=section_title,
                text=full_text,
                effective_from=effective_from,
                category=category,
                priority=priority,
            )
        )
    return chunks


def ingest_policy_documents(documents_dir: Path | str | None = None) -> list[PolicyChunk]:
    """Load and parse all markdown policy files from the documents directory."""
    target_dir = Path(documents_dir) if documents_dir is not None else DEFAULT_DOCUMENTS_DIR
    if not target_dir.exists():
        raise FileNotFoundError(f"Policy documents directory not found: {target_dir}")

    chunks: list[PolicyChunk] = []
    for md_file in sorted(target_dir.glob("*.md")):
        chunks.extend(parse_policy_file(md_file))
    return chunks
