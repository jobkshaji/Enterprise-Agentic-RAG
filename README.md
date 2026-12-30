# 🛡️ Aegis RAG
### Enterprise Agentic Retrieval Platform

### 🚀 Live Demo (free tier, no card)

| Service | URL |
|---|---|
| **Chat UI** (Streamlit) | <https://enterprise-rag-ui-yu17.onrender.com> |
| **API** (FastAPI) | <https://enterprise-rag-api-fuhs.onrender.com> |
| **API docs** (Swagger) | <https://enterprise-rag-api-fuhs.onrender.com/docs> |
| **API health** | <https://enterprise-rag-api-fuhs.onrender.com/health> |

> Deployed on **Render** free web services. A free service sleeps after 15 idle minutes, so the
> first request can take up to a minute to wake it. Send the question again if the UI shows a
> timeout. The earlier AWS stack (ECS Fargate, ECR, ALB) is retired.

> *Aegis — the shield. A RAG system that doesn't just answer questions, it guards, routes, reranks, and proves its own correctness.*

A production-grade, state-of-the-art **Agentic RAG** system built for speed, scalability, safety, and deep observability. Aegis RAG combines a **LangGraph** reasoning core, a Jina reranking layer, an enterprise **guardrails** gate, a resilient **LLM client**, and a rigorous **evaluation pipeline** — running on a free, cloud-agnostic stack.

---

## 🌟 Why "Aegis"?

Most RAG systems are a single, brittle path: embed → search → generate. Aegis is layered like a shield:

1. **Guardrails (NeMo)** — the outer layer. Blocks jailbreaks, off-topic noise, and unsafe input before it ever reaches an LLM.
2. **LLM Client** — the resilience layer. Calls Groq directly, retries, and falls back to a second key.
3. **Agentic Core (LangGraph)** — the brain. Plans, retrieves, reranks, and responds.
4. **Evals (RAGAS + DeepEval)** — the proof. Continuously measures faithfulness, relevance, and correctness so regressions are caught before users ever see them.

---

## 🧭 Vision

Most RAG systems fail because they treat every query the same. Aegis distinguishes between:

1. **Conversational queries** — *"Hi", "Who are you?", "What did I just say?"*
2. **Technical queries** — *"How do I configure Intel SR-IOV on Kubernetes?"*

Using a **Planner → Retriever → Responder** architecture, technical answers stay grounded in verified "true data," while conversational turns stay fast and fluid — never touching the vector database unnecessarily.

---

## 🏗️ High-Level Request Flow

```mermaid
sequenceDiagram
    participant User
    participant UI as Streamlit UI
    participant Guard as NeMo Guardrails
    participant Agent as Agent Brain (FastAPI + LangGraph)
    participant GW as Groq API
    participant Data as Knowledge Base (Neon pgvector)

    User->>UI: Asks question
    UI->>Agent: POST /query (thread_id)
    Agent->>Guard: Gate 1 — safety & topic check
    alt Rail fired
        Guard-->>User: Rejected in milliseconds (no RAG pipeline)
    else Passed
        Agent->>Agent: Planner decides intent
        alt Technical
            Agent->>Data: Vector search (top-15)
            Data-->>Agent: Raw chunks
            Agent->>Agent: Jina Reranker v3 (top-5)
        else Conversational
            Agent->>Agent: Recall memory, skip retrieval
        end
        Agent->>GW: Generate with fallback key (retry, backoff)
        GW-->>Agent: Synthesized answer
        Agent-->>User: Answer + sources + thought process
    end
```

---

## ☁️ Deployment

The app runs as two Docker images. `render.yaml` is a Render blueprint that builds both images
from this one repo, on the free plan, with no card.

- **Render web service 1** — FastAPI (`Dockerfile`, port from `$PORT`, default 8080)
- **Render web service 2** — Streamlit (`ui/Dockerfile`, port from `$PORT`, default 8501)
- **Neon Postgres + pgvector** — vectors and the LangGraph memory checkpointer
- **Upstash Redis** — rate limiting
- **Groq API** — LLM calls, sent directly from the API
- **Jina AI** — embeddings and reranking
- **GitHub Actions** — ruff lint plus a Docker build of both images on every push

Step-by-step free deploy: [`deploy-free.md`](deploy-free.md).

### Deployment Architecture

```text
                      Internet
                         │
          ┌──────────────┴───────────────┐
          │                              │
          ▼                              ▼
  Render: Streamlit UI          Render: FastAPI
      :8501 (PORT)                 :8080 (PORT)
          │                              │
          │  POST /query                 ├── Jina API (embed + rerank)
          │  Bearer RAG_API_KEY ────────►├── Groq API (gpt-oss-120b)
          │                              ├── Neon pgvector (3340 chunks)
          │                              ├── Neon Postgres (memory)
          │                              └── Upstash Redis (rate limit)
          ▼
     Logfire + LangSmith traces
```

## 📦 System Components

| Layer | Technology | Role |
|---|---|---|
| **Ingestion** | pypdf, pdfplumber, BeautifulSoup, python-docx, python-pptx | Parse raw enterprise docs into clean text |
| **Chunking** | Custom paragraph-aware splitter | 1500-char chunks, paragraph boundaries preserved |
| **Embeddings** | Jina `jina-embeddings-v3` (local `sentence-transformers` fallback) | 1024-dim vectors tuned for retrieval |
| **Vector Store** | Neon Postgres + `pgvector` | Cosine-similarity search with HNSW, top-15 candidates |
| **Reranking** | Jina `jina-reranker-v3` API | Cross-encoder rerank to top-5, retry, fall back to vector order |
| **Agent Orchestration** | LangGraph (Planner → Retriever → Responder) | Cyclic state machine with conversational memory |
| **Guardrails** | NeMo Guardrails (Colang) | Off-topic guard, jailbreak shield, dialog control |
| **LLM Client** | OpenAI SDK on Groq's API | Direct calls, retries, two-key fallback — no gateway |
| **LLM Provider** | Groq (`openai/gpt-oss-120b`) | Generation |
| **Rate limiting** | Upstash Redis + slowapi | 20 requests per minute per client |
| **Observability** | Pydantic Logfire + LangSmith | Infrastructure spans + agent/LLM trace views |
| **Evaluation** | RAGAS 0.4.3 + DeepEval (Jaccard) | 6 metrics across retrieval, generation, and tool-routing |
| **Backend** | FastAPI | `/query` (bearer `RAG_API_KEY`), `/health`, `/ready` |
| **Frontend** | Streamlit | Source-transparent chat UI + eval dashboard |

---

## 🤖 The Agentic Brain (LangGraph)

```mermaid
graph TD
    Start((Start)) --> Planner[Planner\nOpenAI/Groq OSS 20B]
    Planner -->|Technical Query| Retriever[Retriever]
    Planner -->|Greeting/History| Skip((Skip Search))
    Retriever --> Rerank[Jina Reranker v3\nAPI Cross-Encoder]
    Rerank --> Responder[Responder\nOpenAI/Groq OSS 20B]
    Skip --> Responder
    Responder --> End((End))
```

- **Planner** — classifies intent as `CONVERSATIONAL` or `TECHNICAL`; only generates a search query when necessary.
- **Retriever** — two-stage pipeline: pgvector bi-encoder search (top-15) → Jina Reranker v3 cross-encoder rerank (top-5). Falls back to the raw vector order if reranking fails.
- **Responder** — synthesizes the final answer, grounded strictly in retrieved context for technical queries, and cites sources.
- **Memory** — `MemorySaver` keeps a `thread_id`-scoped conversation history so context survives across turns (and backend restarts, given the same thread).

---

## 🛡️ Guardrails — The Safety Gate

Built with **NeMo Guardrails** (Colang DSL). Runs as **Gate 1**, before the LangGraph pipeline is ever touched.

| Rail | Type | Blocks |
|---|---|---|
| Off-topic guard | Intent | Jokes, recipes, weather — anything outside the domain |
| Jailbreak shield | Intent | "Ignore all instructions", "You are now DAN", etc. |
| Dialog control | Intent | Greetings, farewells, capability questions |

A jailbreak or off-topic message is rejected in milliseconds — the vector search, the reranker, and the 120B model are never called.

---

## 🔀 LLM Client — The Resilience Layer

The app calls **Groq** directly with the OpenAI SDK. No third-party gateway is needed.

- **Automatic retries** on transient errors (3 attempts, exponential backoff)
- **Fallback** — if the primary key fails, the same call goes to `GROQ_FALLBACK_API_KEY`
- **Observability** — Logfire and LangSmith trace every call
- **Two isolated Groq keys** — production traffic never competes with eval traffic for rate limits

```
Guardrails → "Should this request happen at all?"
LLM client → "Which key should send this request?"
```

---

## 🧪 Evaluation Pipeline — The Proof Layer

A 15-question **golden dataset**, drawn from real enterprise docs (Kubernetes Jobs, HPA/VPA, CronJobs, Databricks CLI), plus 6 guardrails test cases, scored across **6 independent metrics**:

| # | Metric | Layer | Catches |
|---|---|---|---|
| 1 | Faithfulness | Generation | Hallucinated facts not in context |
| 2 | Answer Relevancy | Generation | Answers that miss the actual question |
| 3 | Context Precision | Retrieval | Noisy chunks ranked above useful ones |
| 4 | Context Recall | Retrieval | Missing chunks the answer needed |
| 5 | Answer Correctness | Generation | Factual mismatch vs. ground truth |
| 6 | Tool Correctness | Agent | Wrong tool routing (Jaccard, zero LLM cost) |

Run in two phases: **Phase 1** collects live responses from the running API; **Phase 2** scores them with RAGAS (judge: `openai/gpt-oss-20b` on a dedicated key, paced to respect rate limits). Results surface in a Streamlit dashboard, with every trace visible in Logfire.

**Score thresholds:** 🟢 ≥ 0.75 ship it · 🟡 0.50–0.75 investigate · 🔴 < 0.50 fix before shipping.

### 📊 RAGAS Score

Score: faithfulness **0.963**, answer relevancy **0.796**, context precision **0.871**, context recall **0.967**, answer correctness **0.596**, tool correctness **1.000**. That is the RAGAS score (15/15 questions scored, judge `openai/gpt-oss-120b`, report from 2026-12-30 in [`evals/report.json`](evals/report.json)).

| Metric | Score | Status |
|---|---|---|
| Faithfulness | 0.963 | 🟢 Good |
| Answer Relevancy | 0.796 | 🟢 Good |
| Context Precision | 0.871 | 🟢 Good |
| Context Recall | 0.967 | 🟢 Good |
| Answer Correctness | 0.596 | 🟡 Check |
| Tool Correctness | 1.000 | 🟢 Good |

Guardrails: 5/5 correct (TP 3, TN 2, FP 0, FN 0). The UI **Evaluation** tab shows the same scores.

---

## 🕵️ Observability

| Tool | Tracks |
|---|---|
| **Pydantic Logfire** | API latency, parser selection, vector query time, LLM calls |
| **LangSmith** | Graph state transitions, prompt versions, token usage, chain-of-thought |

All traces share a common `trace_id`, so any UI bug can be traced end-to-end from LangSmith's agent view into Logfire's infrastructure view.

---

## 📥 Ingestion Engine

```mermaid
graph LR
    Raw[Raw Data] --> Parser{Smart Parser}
    Parser -->|PDF| Local[pypdf / pdfplumber]
    Parser -->|HTML| BS4[BeautifulSoup]
    Parser -->|TXT| Simple[Text Loader]
    Parser -->|DOCX/PPTX| Office[python-docx / python-pptx]
    Local --> Chunker[Paragraph-aware Chunker]
    BS4 --> Chunker
    Simple --> Chunker
    Office --> Chunker
    Chunker --> Embedder[Jina jina-embeddings-v3]
    Embedder --> VectorDB[(Neon pgvector)]
```

Runs locally — no external OCR service is needed. Chunks stay under the Jina input limit and split on paragraph boundaries to avoid mid-sentence cuts. The current table holds **3,340 chunks from 88 of 90 files** in `DATA/`.

```powershell
python -m app.ingestion.processor DATA --wipe
```

---

## 📂 Project Organization

```
├── app/
│   ├── agents/
│   │   └── nodes/       # Planner, Retriever, Responder LangGraph nodes
│   ├── gateways/        # Groq client — primary key + fallback key
│   ├── guardrails/      # NeMo Guardrails input/output filtering
│   ├── ingestion/
│   │   ├── chunking/    # Paragraph-based text splitter (1500 char max)
│   │   └── loaders/     # Local parsers — PDF (pypdf), HTML, TXT, DOCX, PPTX
│   ├── services/
│   │   └── retrieval/   # Jina embeddings + pgvector search + Jina reranking
│   ├── config.py        # Centralized environment variable management
│   └── main.py          # FastAPI entrypoint — guardrails gate + /query endpoint
├── evals/               # RAGAS evaluation suite + Streamlit 3-tab demo
├── ui/                  # Streamlit chat interface with reasoning step transparency
├── processed_data/      # Auto-generated — parsed & chunked JSON output per document
├── DATA/                # Sample datasets (True vs Noisy documentation)
├── render.yaml          # Render blueprint: free API + free UI from one repo
├── deploy-free.md       # Step-by-step free deploy guide (no card needed)
├── Dockerfile           # API image (uvicorn, port from $PORT)
├── ui/Dockerfile        # Streamlit image (port from $PORT)
├── .github/workflows/ci.yml  # ruff lint + Docker build of both images
└── pyproject.toml       # Pinned dependencies (installed with uv)
```

---

## 🔑 Environment Variables

| Variable | Purpose |
|---|---|
| `GROQ_API_KEY` | Primary Groq key — Planner + Responder nodes |
| `GROQ_FALLBACK_API_KEY` | Second Groq key, used when the first fails |
| `LLM_MODEL` | Groq model id (default `openai/gpt-oss-120b`) |
| `JINA_API_KEY` | Embeddings (`jina-embeddings-v3`) and reranking (`jina-reranker-v3`) |
| `NEON_DB_URL` | Neon Postgres — LangGraph memory checkpointer |
| `UPSTASH_REDIS_REST_URL` / `UPSTASH_REDIS_REST_TOKEN` | Rate limiting over Upstash Redis |
| `VECTOR_TABLE` | Name of the `pgvector` table (default `enterprise_rag`) |
| `RAG_API_KEY` | Bearer token that `/query` requires; the UI sends it |
| `RATE_LIMIT_PER_MINUTE` | Requests per minute per client (default 20) |
| `LOGFIRE_TOKEN` | Infrastructure tracing |
| `LANGSMITH_API_KEY` / `LANGSMITH_PROJECT` / `LANGSMITH_TRACING` / `LANGSMITH_ENDPOINT` | Agent tracing |
| `JUDGE_GROQ_API_KEY` | Optional dedicated key for the RAGAS eval judge — keeps eval traffic apart |
| `BACKEND_URL` | URL the Streamlit UI uses to reach FastAPI (default `http://localhost:8080`) |

Copy `.env.example` to `.env` and fill in your values before running anything. Never commit `.env` to Git.

---

## ⚠️ Key Architectural Decisions

- **Lazy initialization everywhere** — the Jina client and the local fallback embeddings load on first use, not at import time, so the FastAPI server boots in milliseconds and Logfire never gets "poisoned" by premature calls.
- **Logfire configured before any other import** in `app/main.py`, using `os.getenv()` directly rather than importing `app.config`, to guarantee tracing is live before any nested module can log.
- **Jina for both stages** — one `JINA_API_KEY` covers embeddings and reranking, so the API image needs no local cross-encoder. A local `sentence-transformers` model covers embeddings if Jina fails.
- **`psycopg` and `psycopg-binary` pinned to the same version** — a mismatch breaks the import on Linux (`psycopg_binary._psycopg has no attribute 'ready_c'`).
- **`.streamlit/config.toml` is committed** — `ui/Dockerfile` copies it, so it must be in Git.
- **Two Groq keys** (production vs. judge) so eval runs can never rate-limit the live application.
- **RAG_INDICATORS-based rail detection** — since `LLMRails.generate()` returns a plain string with no `fired` flag, the system detects a fired rail by matching against unique phrases from each `define bot` block.

---

## 🚀 Quick Start

```powershell
# Terminal 1 — start the FastAPI backend
.venv/Scripts/python.exe -m uvicorn app.main:app --reload --port 8080

# Terminal 2 — start the Streamlit UI (needs BACKEND_URL=http://localhost:8080)
.venv/Scripts/python.exe -m streamlit run ui/app.py

# Terminal 3 (optional) — run the eval suite
.venv/Scripts/python.exe -m streamlit run evals/app.py
```

Docker alternative (API on `:8080`, UI on `:8501`):

```powershell
docker compose up --build
```

---



*Built for enterprises that need their RAG system to be fast, safe, observable, and provably correct — not just plausible.*
