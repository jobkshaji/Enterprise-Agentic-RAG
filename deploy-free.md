# Free deployment guide (no AWS)

This replaces the AWS ECS setup in `aws.md` and `deployment_plan.md`.
Every service below has a free tier and none of them needs a card.
Qdrant Cloud now asks for payment details, so vectors live in Neon Postgres with the `pgvector`
extension. Neon is already in use for memory.

## What runs where

| Part | Free service | Notes |
|---|---|---|
| API (`app/main.py`) | Railway, free plan | $5 usage credit a month, no card, 0.5 GB RAM, sleeps when idle |
| Chat UI (`ui/app.py`) | Railway, free plan | same project, second service, small image |
| Vector DB | Neon Postgres + `pgvector` | same free database, no card, 0.5 GB storage |
| Memory (LangGraph) | Neon free Postgres | you already use this |
| Rate limit | Upstash Redis free | 250 MB, 500K commands a month |
| Image build + lint | GitHub Actions | free for public repos |

Not needed: S3 or any object storage. This app keeps documents in `DATA/` in the repo and writes
`processed_data/` on the local disk. Nothing reads a bucket.

Not possible: Vercel cannot host Streamlit. Vercel serves static files and serverless functions only.
Streamlit needs a long-running Python server, so it goes on Railway here.

## Step 1: Repair the three broken services

Your `.env` has three dead services. Fix them before deploy.

1. **Portkey is gone.** Portkey closed its free plan. The code no longer uses it. It calls Groq
   directly with `GROQ_API_KEY`, and retries with `GROQ_FALLBACK_API_KEY` if the first call fails.
   Delete the old `PORTKEY_*` lines from `.env`. Nothing else is needed.
2. **Upstash Redis (host name does not resolve).** Create a free Redis database at
   `https://console.upstash.com`. Copy the REST URL and REST token:
   ```
   UPSTASH_REDIS_REST_URL=https://<name>.upstash.io
   UPSTASH_REDIS_REST_TOKEN=<token>
   ```
3. **Qdrant is gone.** Qdrant Cloud now asks for payment details. The code no longer uses it.
   Vectors go into your existing Neon database, and the `vector` extension is created on the first run.
   Delete the old `QDRANT_*` lines from `.env` and keep this one:
   ```
   VECTOR_TABLE=enterprise_rag
   ```

Check all of them with one command:

```bash
.venv/Scripts/python.exe -m app.services.health.connection_checker
```

## Step 2: Put the code on GitHub

Railway deploys from a GitHub repo. Push this folder to a repository (public or private).

```bash
git add -A
git commit -m "Prepare free deployment"
git push
```

## Step 3: Deploy the API on Railway

Install the CLI once, then sign in. No card is needed for the free plan.

```bash
npm install -g @railway/cli
railway login
```

Create the project and the API service:

```bash
railway init --name enterprise-rag
railway add --service api
```

Set the API variables. `RAILWAY_DOCKERFILE_PATH` tells Railway to use the root `Dockerfile`.
The build context stays the repo root, so the UI image and the API image can share one repo.

```bash
railway variable set -s api --skip-deploys "RAILWAY_DOCKERFILE_PATH=Dockerfile" "NEON_DB_URL=<from .env>" "UPSTASH_REDIS_REST_URL=<from .env>" "UPSTASH_REDIS_REST_TOKEN=<from .env>" "JINA_API_KEY=<from .env>" "GROQ_API_KEY=<from .env>" "GROQ_FALLBACK_API_KEY=<from .env>" "LLM_MODEL=openai/gpt-oss-120b" "VECTOR_TABLE=enterprise_rag" "RAG_API_KEY=<pick a strong secret>" "RATE_LIMIT_PER_MINUTE=20" "LOGFIRE_TOKEN=<from .env>" "LANGSMITH_API_KEY=<from .env>" "LANGSMITH_PROJECT=rag_scale_test"
```

Do not set `STRICT_STARTUP=1`. Do not set `JUDGE_GROQ_API_KEY` — only the evals use it.
Do not set `LOGFIRE_BASE_URL` — the app picks the EU or US endpoint from the token.

Deploy, then make a public domain:

```bash
railway up -s api
railway domain -s api
```

Open the domain, then check:

```bash
curl https://<api-domain>/health
curl https://<api-domain>/ready
```

`/health` must return `{"status":"ok"}`. `/ready` should say `"status":"ready"`.
The first request after a sleep can take 20 to 60 seconds. Send it twice.

## Step 4: Deploy the UI on Railway

Same repo, second service, different Dockerfile:

```bash
railway add --service ui
railway variable set -s ui --skip-deploys "RAILWAY_DOCKERFILE_PATH=ui/Dockerfile" "BACKEND_URL=https://<api-domain from step 3>" "RAG_API_KEY=<same value as on the API>" "LOGFIRE_TOKEN=<from .env>"
railway up -s ui
railway domain -s ui
```

Open the UI domain and ask a technical question. Sources must appear under the answer.
Streamlit binds to `$PORT`, so Railway passes traffic through without extra settings.

## Step 5: Load the documents into the vector table

The table is not empty. It already holds 3,340 chunks from 88 files in `DATA/`, loaded from this PC.
The API in the cloud reads the same Neon table, so nothing more is needed.

Only reload if you change the documents. This command resumes and adds new files only:

```bash
.venv/Scripts/python.exe -m app.ingestion.processor DATA --skip-existing
```

Use `--wipe` instead of `--skip-existing` to clear the table and start again. That costs Jina calls
and takes about 25 minutes for the full set.

## Step 6: CI on GitHub Actions

`.github/workflows/ci.yml` runs on every push: it lints with ruff and builds both Docker images.
Railway redeploys by itself when you push to `main`.

## Limits you will feel on the free plan

- **Idle sleep.** Railway stops a service after a few minutes without traffic. The first request then waits
  about 20 to 60 seconds. The UI may time out on the first try; send the question again.
- **Memory.** Each service gets about 0.5 GB. The API image installs `torch` because of the local fallback
  embedding model. That model only loads when the Jina API fails, so normal use stays under the limit.
- **Credit.** The free plan gives $5 of usage a month. If it runs out, services stop until the next month.
- **Neon storage.** The free plan gives 0.5 GB. Each 1024-dimension vector takes about 4 KB, so a few
  thousand chunks fit easily. Delete and reload the table if you change documents often.

## Local check before you deploy

```bash
docker compose up --build
```

The API answers on `http://localhost:8000` and the UI on `http://localhost:8501`.
