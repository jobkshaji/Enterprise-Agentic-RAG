"""
Phase 1 — Live Pipeline.
Calls the running FastAPI /query endpoint for each golden sample.
Captures: actual_response (truncated to 300 chars), actual_contexts (from sources),
and actual_tools_called (detected from thought_process).
"""

import copy
import json
import os
import time
import uuid

import logfire
import requests

_BACKEND = os.getenv("BACKEND_URL", "http://localhost:8080").rstrip("/")
API_URL = f"{_BACKEND}/query"
STATUS_URL_TEMPLATE = f"{_BACKEND}/query/status/{{job_id}}"


# The API limits each client to 20 requests a minute. A free Render service can also
# return 5xx while it wakes up, so every /query call is retried with a wait.
RETRY_STATUS = {429, 500, 502, 503, 504}
RETRY_WAITS = (20, 45, 60)


def _headers() -> dict:
    """Bearer token for the protected /query endpoint (empty in local dev)."""
    token = os.getenv("RAG_API_KEY")
    return {"Authorization": f"Bearer {token}"} if token else {}


def post_query(url: str, payload: dict, timeout: int = 120) -> requests.Response:
    """POST to /query and retry on rate limit or transient server errors."""
    resp = requests.post(url, json=payload, headers=_headers(), timeout=timeout)
    for wait in RETRY_WAITS:
        if resp.status_code not in RETRY_STATUS:
            return resp
        logfire.warning(f"⏳ HTTP {resp.status_code} from {url} — retry in {wait}s")
        time.sleep(wait)
        resp = requests.post(url, json=payload, headers=_headers(), timeout=timeout)
    return resp
RESPONSE_TRUNCATE = None  # None = keep the full answer (no character cut) for the judge


def clean_context(text: str) -> str:
    """Remove the RAG prompt wrapper and the literal escape codes from a context chunk."""
    if not isinstance(text, str):
        return str(text)

    text = text.strip()

    if text.startswith("CONTENT:"):
        text = text[len("CONTENT:"):]

    # Older API builds returned a stringified dict: {'text': '...'}
    if text.lstrip().startswith("{'text':"):
        text = text.lstrip()[len("{'text':"):].lstrip()
        text = text.rstrip("}").rstrip()
        text = text.strip("'\"")

    return (
        text.replace("\\r\\n", "\n")
        .replace("\\n", "\n")
        .replace("\\t", " ")
        .strip()
    )
DELAY_BETWEEN_CALLS = 10  # seconds — stays within Groq RPM on the main key
REQUEST_TIMEOUT = 300  # seconds — a slow local/remote LLM can take >2 min per answer
POLL_INTERVAL = 3  # seconds between job status polls
MAX_POLL_ATTEMPTS = 60  # ~3 minutes max wait per sample


def detect_tool(thought_process: list) -> str:
    """
    Maps the thought_process list from /query response to a tool name.
    Planner sets:  'Intent: Technical' + 'Search Term: ...' → retrieve_documents
                   'Intent: Conversational/Memory'           → direct_answer
    main.py sets:  'Intent: Guardrails Fired'                → guardrails
    """
    joined = " ".join(thought_process).lower()
    if "guardrails fired" in joined:
        return "guardrails"
    if "intent: technical" in joined or "search term:" in joined or "context retrieved" in joined:
        return "retrieve_documents"
    if "conversational" in joined or "memory" in joined:
        return "direct_answer"
    return "unknown"


def _poll_for_result(job_id: str) -> dict:
    """Poll /query/status until the Celery job completes or times out."""
    url = STATUS_URL_TEMPLATE.format(job_id=job_id)
    for attempt in range(MAX_POLL_ATTEMPTS):
        with logfire.span("🔄 Eval polling job", job_id=job_id, attempt=attempt + 1):
            resp = requests.get(url, headers=_headers(), timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
            data = resp.json()

        status = data.get("status", "UNKNOWN")
        if status == "SUCCESS":
            return data.get("result", {})
        if status == "FAILURE":
            error = data.get("error", "unknown failure")
            raise RuntimeError(f"RAG job failed: {error}")
        time.sleep(POLL_INTERVAL)

    raise RuntimeError(f"Polling timed out for job {job_id}")


def _fetch_query_result(question: str, thread_id: str) -> dict:
    """Submit a query and return the final result (handling sync block + async jobs)."""
    resp = post_query(
        API_URL,
        {"q": question, "thread_id": thread_id},
        timeout=REQUEST_TIMEOUT,
    )
    resp.raise_for_status()
    data = resp.json()

    # Guardrails can block synchronously without creating a job.
    if data.get("status") == "Blocked by guardrails." or "answer" in data:
        return data

    job_id = data.get("job_id")
    if not job_id:
        raise RuntimeError(f"Unexpected /query response: {data}")

    return _poll_for_result(job_id)


def run_pipeline(golden_dataset: dict, progress_callback=None) -> dict:
    """
    Enriches each rag_sample in golden_dataset with live API results.
    Returns a deep copy with actual_response, actual_contexts, actual_tools_called filled.
    progress_callback(i, total, question, stage, response="") is called per step.
    """
    dataset = copy.deepcopy(golden_dataset)
    samples = dataset["rag_samples"]
    n = len(samples)
    # Unique thread per run. A fixed thread id reuses the old chat history
    # stored in Postgres, so the planner sees earlier answers and stops searching.
    run_id = uuid.uuid4().hex[:8]

    with logfire.span("🚀 Eval Phase 1 — Live Pipeline", total_samples=n):
        for i, sample in enumerate(samples):
            question = sample["question"]

            if progress_callback:
                progress_callback(i, n, question, "calling")

            with logfire.span(
                f"📤 Live Query {i + 1}/{n}",
                question=question[:80],
                domain=sample.get("domain", ""),
            ):
                try:
                    data = _fetch_query_result(question, thread_id=f"eval_run_{run_id}_{i}")

                    raw_answer = data.get("answer") or ""
                    thought_process = data.get("thought_process") or []
                    sources = data.get("sources") or []

                    sample["actual_response"] = (
                        raw_answer if RESPONSE_TRUNCATE is None else raw_answer[:RESPONSE_TRUNCATE]
                    )
                    sample["actual_contexts"] = [
                        clean_context(s) for s in sources[:5]
                    ]
                    sample["actual_tools_called"] = [detect_tool(thought_process)]

                    logfire.info(
                        "✅ Response captured",
                        tool=sample["actual_tools_called"][0],
                        response_chars=len(raw_answer),
                        context_chunks=len(sources),
                    )

                except requests.exceptions.ConnectionError:
                    logfire.error("❌ Cannot reach FastAPI — is the app running on :8000?")
                    sample["actual_response"] = ""
                    sample["actual_contexts"] = sample.get("relevant_contexts", [])
                    sample["actual_tools_called"] = ["unknown"]

                except Exception as e:
                    logfire.error(f"❌ Query failed: {e}")
                    sample["actual_response"] = ""
                    sample["actual_contexts"] = sample.get("relevant_contexts", [])
                    sample["actual_tools_called"] = ["unknown"]

            if progress_callback:
                progress_callback(i, n, question, "done", sample["actual_response"])

            if i < n - 1:
                time.sleep(DELAY_BETWEEN_CALLS)

    return dataset


def save_results(dataset: dict, path: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(dataset, f, indent=2, ensure_ascii=False)


def load_golden_dataset() -> dict:
    golden_path = os.path.join(os.path.dirname(__file__), "golden_dataset.json")
    with open(golden_path, encoding="utf-8") as f:
        return json.load(f)