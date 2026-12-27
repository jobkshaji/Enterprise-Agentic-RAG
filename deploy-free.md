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

1. Go to `https://railway.com` and sign in with GitHub. No card is needed for the free plan.
2. **New Project → Deploy from GitHub repo** → pick your repo.
3. Open the service → **Settings**:
   - **Build → Dockerfile Path:** `Dockerfile`
   - **Networking → Public Networking:** click **Generate Domain**. Copy the URL.
4. **Variables:** add every key below. Copy the values from your `.env`.

```
GROQ_API_KEY
GROQ_FALLBACK_API_KEY
JUDGE_GROQ_API_KEY
LLM_MODEL=openai/gpt-oss-120b
VECTOR_TABLE=enterprise_rag
NEON_DB_URL
UPSTASH_REDIS_REST_URL
UPSTASH_REDIS_REST_TOKEN
JINA_API_KEY
RAG_API_KEY           # pick a strong secret; the UI sends it as a bearer token
RATE_LIMIT_PER_MINUTE=20
LOGFIRE_TOKEN
LOGFIRE_BASE_URL=https://logfire-us.pydantic.dev
LANGSMITH_API_KEY
LANGSMITH_PROJECT=rag_scale_test
LOGFIRE_IGNORE_NO_CONFIG=1
```

Do not set `STRICT_STARTUP=1`. If one check fails, the container will stop.

5. Open `https://<api-domain>/health`. It must return `{"status":"ok"}`.
   Then open `https://<api-domain>/ready`. It should say `"status":"ready"`.

## Step 4: Deploy the UI on Railway

1. In the same project: **New → GitHub repo** → the same repo again.
2. **Settings → Build → Dockerfile Path:** `ui/Dockerfile`.
3. **Networking → Generate Domain.**
4. **Variables:**
   ```
   BACKEND_URL=https://<api-domain from step 3>
   RAG_API_KEY=<same value as on the API>
   LOGFIRE_TOKEN
   ```
5. Open the UI domain. Ask a technical question and check that sources appear.

## Step 5: Load the documents into the vector table

The table is empty until you run ingestion. Run it from your PC; it writes to the same Neon database:

```bash
.venv/Scripts/python.exe -m app.ingestion.processor DATA --wipe
```

This reads `DATA/`, makes 1500-character chunks, embeds them with Jina, and writes them to the
`enterprise_rag` table. The API reads the same table, so no restart is needed.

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
