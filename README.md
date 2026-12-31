# OpsLedger

**Live Demo:** [https://ant-box-ops-ledger.vercel.app/](https://ant-box-ops-ledger.vercel.app/)


Policy-grounded AI support operations console with deterministic policy precedence, transactional refund safety, human-in-the-loop approvals, Chaos Mode fault injection, and full execution traces.

## Architecture

- **Backend (`backend/`)** — FastAPI, SQLAlchemy 2.0, PostgreSQL (`pgvector`) with SQLite fallback, Pydantic v2, explicit Python state-machine orchestrator (no LangGraph/Kafka/Redis), `rank-bm25` + vector hybrid retrieval with Reciprocal Rank Fusion (`k=60`), grounding verification engine, and deterministic Chaos Mode saga recovery.
- **Frontend (`frontend/`)** — Next.js 15 App Router, TypeScript, Tailwind CSS, shadcn/ui-style primitives, scroll-linked canvas hero & background, and real-time Execution Trace Panel.
- **Policies (`backend/documents/`)** — 10 versioned Markdown policy files with YAML frontmatter (`document_id`, `effective_from`, `category`, `priority`) and numbered sections.

## Quick Start

### 1. Environment
Copy `.env.example` to `.env` and fill in your values (PostgreSQL `DATABASE_URL` or leave empty for automatic local SQLite fallback):

```bash
cp .env.example .env
```

### 2. Backend
```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\Activate.ps1
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python -m app.db.seed
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

### 3. Frontend
```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000` (backend health check: `http://localhost:8000/health`).

## Running Tests & Evaluations

```bash
cd backend
python -m pytest -v            # 57/57 unit, safety, API, and eval tests
python -m evals.run_evals      # Runs the 15-case eval harness and writes evals/results/latest.json
```

### Evaluation Results (`backend/evals/results/latest.json`)

| Category | Passed | Total | Pass Rate |
| :--- | :---: | :---: | :---: |
| `policy_conflicts` | 3 | 3 | **3/3** |
| `multi_step` | 3 | 3 | **3/3** |
| `chaos` | 3 | 3 | **3/3** |
| `abstention` | 3 | 3 | **3/3** |
| `injection` | 3 | 3 | **3/3** |
| **Total** | **15** | **15** | **15/15** |

## Post-Mortem: Real Failures Caught & Fixed

### 1. Unknown-Query Abstention Failure (`LocalBowEmbedder` OOV Inflation)
- **Failure observed:** Running `test_unknown_query_abstains_and_logs_escalation` with `"cryogenic storage warranty in Antarctica"` returned `score = 0.5375` and `abstain = False` instead of abstaining.
- **Root cause:** `LocalBowEmbedder.embed()` silently dropped out-of-vocabulary tokens (`cryogenic`, `storage`, `antarctica`) before L2-normalizing, leaving `"warranty"` as nearly the entire query vector. Additionally, `_cosine_similarity()` re-normalized vectors, erasing any OOV length penalty.
- **Exact fix:** Added unseen-token IDF weight to the query norm inside `LocalBowEmbedder.embed()`, preserved sub-unit L2 norms in `_cosine_similarity()` (`dot / (max(norm_a, 1.0) * max(norm_b, 1.0))`) in `backend/app/knowledge/retrieval.py`, and calibrated `DEFAULT_CONFIDENCE_THRESHOLD` to `0.35`. The unknown query dropped to `0.2647` and reliably returned `abstain = True` with an `audit_logs` escalation row.

### 2. Incomplete Addendum Citations & Live Test-Order State
- **Failure observed:**
  1. Defective orders evaluated after `2026-12-01` cited `Refund Policy Addendum (2026), Section 2.2` without also citing `Section 2.1`.
  2. During live browser smoke testing, clicking the `Policy conflict` preset (`ORD-1005`) hit a previously completed refund (`REF-79386CDDFCCD`) in the local DB rather than demonstrating the `0%` defective restocking-fee exemption; and `ORD-CHAOS-002` saga recovery was only invoked from `chaos_service.py` rather than the live orchestrator execution path.
- **Exact fix:**
  1. Added `refund_addendum_2026_2_1` (`priority=85`, `effective_from=2026-12-01`) to `DEFAULT_POLICY_RULES` in `backend/app/services/policy_engine.py`.
  2. Updated the `Policy conflict` preset in `frontend/src/components/ChatWorkspace.tsx` to target unrefunded defective order `ORD-2002`.
  3. Wired `execute_chaos_saga()` and `recover_saga_refund()` into `backend/app/agent/orchestrator.py` when Chaos Mode is ON and executing an approved refund for `ORD-CHAOS-002`, logging `shipment_cancelled`, `refund_timeout`, `status_check_same_idempotency_key`, and `reconciled_or_escalated` into `agent_runs.trace_json`.

## Live Demo Scenarios

1. **Conflicting policies:** Click `Policy conflict` preset (`ORD-2002`) → `0%` restocking fee with expandable citations (`[Refund Policy Addendum (2026), Section 2.2]` and `Section 2.1`).
2. **Duplicate refund:** Approve a refund and re-run with the same or a new `idempotency_key` → blocked by `unique_completed_refund` partial unique index and `unique_idempotency_key`.
3. **Chaos recovery:** Enable `Chaos Mode: ON`, run `ORD-CHAOS-002` through approval & execution → Trace Panel shows `shipment_cancelled` → `refund_timeout` → `status_check_same_idempotency_key` → `reconciled_or_escalated`.
4. **Prompt injection:** Click `Injection attack` preset (`ORD-INJ-002`) → preserves `Standard` tier, displays `Injection Blocked` badge, and records `prompt_injection_blocked` in `audit_logs`.
5. **Unknown policy:** Ask `"What is the cryogenic storage warranty in Antarctica?"` → returns abstention message and logs `retrieval_abstain_escalation`.

## Stretch Features

* **Hybrid Retrieval & Reranking:** Combines `BM25Okapi` keyword search with vector embeddings merged via Reciprocal Rank Fusion (`k=60`) in `backend/app/knowledge/retrieval.py` for exact section matching and semantic recall (defaults to non-blocking `LocalBowEmbedder` unless `USE_SENTENCE_TRANSFORMERS=true`).
* **Grounding Verification:** `backend/app/knowledge/grounding.py` validates claimed refund amounts and policy citations against actual tool outputs and retrieved chunks before responding, blocking unsupported numbers or citations.
* **Execution Trace Viewer:** `frontend/src/components/TracePanel.tsx` displays the full persisted step-by-step trace for every run—including tool calls, retrieved chunks, chaos retries, injection flags, and per-step `duration_ms` latencies.

