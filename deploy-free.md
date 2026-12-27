# Free deployment guide (no AWS, no card)

**Live now:**

| Service | URL |
|---|---|
| Chat UI | `https://enterprise-rag-ui-yu17.onrender.com` |
| API | `https://enterprise-rag-api-fuhs.onrender.com` |
| API docs | `https://enterprise-rag-api-fuhs.onrender.com/docs` |

Every service below has a free tier and none of them needs a card.
Qdrant Cloud asks for payment details, so vectors live in Neon Postgres with the `pgvector`
extension. Neon is already in use for memory.

Railway was the first choice, but its free trial now ends and it asks for a plan with a card.
Render is the host below: 512 MB and 0.1 CPU per free web service, no card, and it sleeps when idle.

## What runs where

| Part | Free service | Notes |
|---|---|---|
| API (`app/main.py`) | Render free web service | 512 MB RAM, sleeps after 15 idle minutes, ~1 minute to wake |
| Chat UI (`ui/app.py`) | Render free web service | same repo, second service, small image |
| Vector DB | Neon Postgres + `pgvector` | same free database, no card, 0.5 GB storage |
| Memory (LangGraph) | Neon free Postgres | you already use this |
| Rate limit | Upstash Redis free | 250 MB, 500K commands a month |
| Image build + lint | GitHub Actions | free for public repos |

Not needed: S3 or any object storage. This app keeps documents in `DATA/` in the repo and writes
`processed_data/` on the local disk. Nothing reads a bucket.

Not possible: Vercel cannot host Streamlit. Vercel serves static files and serverless functions only.
Streamlit needs a long-running Python server.

## Step 1: Repair the three broken services

Your `.env` had three dead services. All three are fixed now.

1. **Portkey is gone.** Portkey closed its free plan. The app calls Groq directly with
   `GROQ_API_KEY`, and retries with `GROQ_FALLBACK_API_KEY` if the first call fails.
2. **Upstash Redis.** A working free database exists. The app makes its TLS link from the REST URL
   and REST token:
   ```
   UPSTASH_REDIS_REST_URL=https://<name>.upstash.io
   UPSTASH_REDIS_REST_TOKEN=<token>
   ```
3. **Qdrant is gone.** Vectors go into your Neon database with `pgvector`. Keep this line:
   ```
   VECTOR_TABLE=enterprise_rag
   ```

Check all of them with one command:

```bash
.venv/Scripts/python.exe -m app.services.health.connection_checker
```

## Step 2: Put the code on GitHub

Render deploys from a GitHub repo. `render.yaml` in the repo root tells Render about both services.

```bash
git add -A
git commit -m "Add Render blueprint for the free deploy"
git push
```

## Step 3: Create the Render blueprint

1. Open `https://dashboard.render.com/register` and sign in with GitHub. No card is needed.
2. Click **New** → **Blueprint**.
3. Pick your repo. Render reads `render.yaml` and shows two services:
   `enterprise-rag-api` and `enterprise-rag-ui`.
4. Render asks for the values marked `sync: false`. Fill them from your `.env`:

**API service**

```
NEON_DB_URL
UPSTASH_REDIS_REST_URL=https://united-anemone-239784.upstash.io
UPSTASH_REDIS_REST_TOKEN
JINA_API_KEY
GROQ_API_KEY
GROQ_FALLBACK_API_KEY
RAG_API_KEY           # pick a strong secret; the UI sends it as a bearer token
LOGFIRE_TOKEN
LANGSMITH_API_KEY
```

Already fixed in the file, so you do not type them: `LLM_MODEL=openai/gpt-oss-120b`,
`VECTOR_TABLE=enterprise_rag`, `LANGSMITH_PROJECT=rag_scale_test`, `RATE_LIMIT_PER_MINUTE=20`.

Do not set `STRICT_STARTUP=1` — one failed check would stop the container.
Do not set `JUDGE_GROQ_API_KEY` — only the evals use it.
Do not set `LOGFIRE_BASE_URL` — the app picks the EU or US endpoint from the token.

5. Click **Apply**. Render builds the API image first. It takes 5 to 15 minutes, because the image
   installs many Python packages.
6. When the API is live, copy its URL (like `https://enterprise-rag-api.onrender.com`).
7. Open the UI service and set `BACKEND_URL` to that URL, with `https://` and no trailing slash.
   Set `RAG_API_KEY` to the same secret. Save; Render redeploys the UI.

## Step 4: Check the API

```bash
curl https://<api-domain>/health
curl https://<api-domain>/ready
```

`/health` must return `{"status":"ok"}`. `/ready` should say `"status":"ready"`.
A free service sleeps after 15 minutes without traffic. The first call then takes about a minute.
Send it twice.

## Step 5: Check the UI

Open `https://enterprise-rag-ui-yu17.onrender.com` and ask "What does a Kubernetes CronJob do?".
The answer must show sources under it. If the page says the backend is offline, check
`BACKEND_URL` on the UI service. It must be `https://enterprise-rag-api-fuhs.onrender.com`, with no
slash at the end. `RAG_API_KEY` on the UI must match the API.
If the page times out, the API was asleep. Send the question again.

## Step 6: Load the documents into the vector table

The table is not empty. It already holds 3,340 chunks from 88 files in `DATA/`, loaded from this PC.
The cloud API reads the same Neon table, so nothing more is needed.

Only reload if you change the documents. This command resumes and adds new files only:

```bash
.venv/Scripts/python.exe -m app.ingestion.processor DATA --skip-existing
```

Use `--wipe` instead of `--skip-existing` to clear the table and start again. That costs Jina calls
and takes about 25 minutes for the full set.

## Step 7: CI on GitHub Actions

`.github/workflows/ci.yml` runs on every push: it lints with ruff and builds both Docker images.
Render redeploys on every push to `main` when auto deploy is on.

## Limits you will feel on the free plan

- **Idle sleep.** A free service sleeps after 15 minutes without traffic and takes about a minute to
  wake. Local files are lost at each sleep, so never store data on the disk.
- **Instance hours.** One workspace gets 750 free hours a month, shared by both services. Hours count
  only while a service runs, so the sleep saves them. Two busy services can use up the month early.
- **Memory.** 512 MB and 0.1 CPU per service. The API image installs `torch` for the local fallback
  embedding model. That model loads only when the Jina API fails, so normal use stays under the limit.
- **Neon storage.** The free plan gives 0.5 GB. Each 1024-dimension vector takes about 4 KB, so a few
  thousand chunks fit easily.

## Local check before you deploy

```bash
docker compose up --build
```

The API answers on `http://localhost:8000` and the UI on `http://localhost:8501`.
