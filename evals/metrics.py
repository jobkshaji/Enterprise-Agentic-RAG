"""
Phase 2 — RAGAS + Tool Correctness metrics.
Uses a dedicated OpenAI judge key so production OPENAI_API_KEY is never exhausted by eval runs.
All LLM-based metrics run one sample at a time with short cooldowns between sub-batches
and experiments as a conservative rate-limit buffer.
Contexts are truncated to 300 chars (2 chunks max) so no single request exceeds the limit.
"""

import asyncio
import os

import logfire
import pandas as pd
from openai import AsyncOpenAI
from ragas.embeddings import HuggingFaceEmbeddings
from ragas.llms import llm_factory
from ragas.metrics.collections import (
    AnswerCorrectness,
    AnswerRelevancy,
    ContextPrecision,
    ContextRecall,
    Faithfulness,
)

# The judge can be any OpenAI-compatible endpoint (Groq, Gemini, Cerebras, OpenRouter).
# Set JUDGE_BASE_URL, JUDGE_MODEL and JUDGE_API_KEY in .env to switch provider.
# These are read at call time: the package __init__ imports this module before .env loads.
def _judge_base_url() -> str:
    return os.getenv("JUDGE_BASE_URL", "https://api.groq.com/openai/v1")


def _judge_model() -> str:
    return os.getenv("JUDGE_MODEL", "openai/gpt-oss-120b")


def _cooldown_standard() -> int:
    return int(os.getenv("JUDGE_COOLDOWN_STANDARD", "62"))


def _cooldown_sample() -> int:
    return int(os.getenv("JUDGE_COOLDOWN_SAMPLE", "40"))
GENERAL_BATCH_SIZE = 1  # one sample at a time: abatch_score fires calls concurrently per sample,
# so batch>1 stacks multiple samples' async calls inside the same second
CONTEXT_TRUNCATE = None  # None = keep each context chunk in full (no character cut)
CONTEXT_LIMIT = None  # None = pass all retrieved context chunks to RAGAS per sample


def _clean_context(text: str) -> str:
    """Remove the 'CONTENT: ' wrapper, stringified dicts and literal escape codes."""
    if not isinstance(text, str):
        return str(text)

    text = text.strip()

    if text.startswith("CONTENT:"):
        text = text[len("CONTENT:"):]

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


def _judge_keys() -> list:
    """All judge keys. Use JUDGE_API_KEYS (comma separated) to spread the load."""
    raw = os.getenv("JUDGE_API_KEYS", "").replace(";", ",").replace("\n", ",")
    keys = [k.strip() for k in raw.split(",") if k.strip()]

    if keys:
        return keys

    single = (
        os.getenv("JUDGE_API_KEY")
        or os.getenv("JUDGE_GROQ_API_KEY")
        or os.getenv("GROQ_API_KEY")
    )

    return [single] if single else []


def _build_judge():
    keys = _judge_keys()

    if not keys:
        raise ValueError(
            "No judge key. Set JUDGE_API_KEYS or JUDGE_API_KEY in .env."
        )

    print(
        f"🧑‍⚖️ Judge: model={_judge_model()} base_url={_judge_base_url()} "
        f"keys={len(keys)}"
    )

    # Free judges often answer with 429 (rate limit). The OpenAI client retries those
    # by itself when it waits for the time the error asks for.
    # Reasoning judges (gpt-oss and other) spend part of max_tokens on thinking.
    # A small cap makes them stop before the JSON ends, so keep it high.
    max_tokens = int(os.getenv("JUDGE_MAX_TOKENS", "8192"))

    llms = [
        llm_factory(
            _judge_model(),
            provider="openai",
            client=AsyncOpenAI(
                api_key=key,
                base_url=_judge_base_url(),
                max_retries=int(os.getenv("JUDGE_MAX_RETRIES", "8")),
                timeout=float(os.getenv("JUDGE_TIMEOUT", "180")),
            ),
            max_tokens=max_tokens,
        )
        for key in keys
    ]

    embeddings = HuggingFaceEmbeddings(
        model="sentence-transformers/all-MiniLM-L6-v2",
        use_api=False,
    )

    return llms, embeddings


async def _cooldown(seconds: int, label: str, status_cb=None):
    msg = f"⏳ {seconds}s cooldown after {label} (rate-limit buffer)..."

    if status_cb:
        status_cb(msg)

    for _ in range(max(1, seconds // 10)):
        await asyncio.sleep(10 if seconds >= 10 else seconds)

    if status_cb:
        status_cb("✅ Ready — starting next experiment.")


def _prep_samples(golden_dataset: dict) -> list:
    """
    Returns only samples with actual_response populated.
    Uses the full contexts (no character cut, all chunks) unless CONTEXT_TRUNCATE /
    CONTEXT_LIMIT are set in this file.
    """
    valid = []

    for s in golden_dataset["rag_samples"]:
        response = s.get("actual_response", "").strip()

        if not response:
            continue

        raw_contexts = (
            s.get("actual_contexts")
            or s.get("relevant_contexts")
            or []
        )

        max_chunks = len(raw_contexts) if CONTEXT_LIMIT is None else CONTEXT_LIMIT
        contexts = [
            _clean_context(c) if CONTEXT_TRUNCATE is None else _clean_context(c)[:CONTEXT_TRUNCATE]
            for c in raw_contexts[:max_chunks]
        ]

        valid.append({
            **s,
            "actual_contexts": contexts
        })

    return valid


def _is_daily_limit(err: Exception) -> bool:
    """True when the provider says the key has used its requests-per-day quota."""
    text = str(err).lower()
    return "429" in text and ("per day" in text or "rpd" in text)


def _score_df(metric_key: str, samples: list, scores) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "question": s["question"][:65],
                metric_key: round(float(r.value), 3)
            }
            for s, r in zip(samples, scores)
        ]
    )


async def _batched_score(
    metric,
    inputs: list,
    samples: list,
    status_cb=None,
    label: str = "",
    llms: list | None = None,
) -> list:
    """
    Runs abatch_score in chunks of GENERAL_BATCH_SIZE with cooldowns between chunks.
    Keeps bursts small as a conservative rate-limit buffer.
    When a key is out of daily requests, the batch moves to the next key.
    """

    all_scores = []

    batches = [
        inputs[i: i + GENERAL_BATCH_SIZE]
        for i in range(0, len(inputs), GENERAL_BATCH_SIZE)
    ]

    for b_idx, batch in enumerate(batches):
        if b_idx > 0:
            await _cooldown(
                _cooldown_sample(),
                f"{label} batch {b_idx}",
                status_cb
            )

        attempts = max(1, len(llms or []))

        for attempt in range(attempts):
            try:
                scores = await metric.abatch_score(batch)
                break
            except Exception as err:
                if not llms or attempt == attempts - 1 or not _is_daily_limit(err):
                    raise

                metric.llm = llms[(attempt + 1) % len(llms)]

                if status_cb:
                    status_cb(
                        f"🔁 Daily key limit hit on {label} batch {b_idx + 1} "
                        f"— switching judge key and retrying..."
                    )

        all_scores.extend(scores)

    return all_scores


async def run_all_metrics(golden_dataset: dict, status_cb=None, on_result=None) -> dict:
    """
    Runs all 6 experiments. Returns dict keyed by metric name → DataFrame.
    status_cb(message: str) is called for live UI updates.
    on_result(name, df) is called after each metric, so a caller can save partial work.
    """

    judge_llms, ragas_embeddings = _build_judge()
    samples = _prep_samples(golden_dataset)

    if not samples:
        raise ValueError(
            "No samples with actual_response found. Run Phase 1 first."
        )

    results = {}

    def _store(key: str, df: pd.DataFrame) -> None:
        results[key] = df

        if on_result:
            on_result(key, df)

    with logfire.span(
        "🧪 Eval Phase 2 — All Metrics",
        total_samples=len(samples)
    ):

        # ── Exp 1: Faithfulness ───────────────────────────────────────────────

        if status_cb:
            status_cb(
                f"🧪 Exp 1/6 — Faithfulness ({len(samples)} samples)..."
            )

        with logfire.span("🧪 Exp 1 — Faithfulness"):

            inputs = [
                {
                    "user_input": s["question"],
                    "response": s["actual_response"],
                    "retrieved_contexts": s["actual_contexts"],
                }
                for s in samples
            ]

            scores = await _batched_score(
                Faithfulness(llm=judge_llms[0]),
                inputs,
                samples,
                status_cb,
                "Faithfulness",
                llms=judge_llms,
            )

            df = _score_df(
                "faithfulness",
                samples,
                scores
            )

            _store("faithfulness", df)

            logfire.info(
                "🧪 Faithfulness done",
                avg=round(df["faithfulness"].mean(), 3)
            )

        await _cooldown(
            _cooldown_standard(),
            "Faithfulness",
            status_cb
        )

        # ── Exp 2: Answer Relevancy ───────────────────────────────────────────

        if status_cb:
            status_cb(
                f"🧪 Exp 2/6 — Answer Relevancy ({len(samples)} samples)..."
            )

        with logfire.span("🧪 Exp 2 — Answer Relevancy"):

            inputs = [
                {
                    "user_input": s["question"],
                    "response": s["actual_response"]
                }
                for s in samples
            ]

            scores = await _batched_score(
                AnswerRelevancy(
                    llm=judge_llms[1 % len(judge_llms)],
                    embeddings=ragas_embeddings
                ),
                inputs,
                samples,
                status_cb,
                "Answer Relevancy",
                llms=judge_llms,
            )

            df = _score_df(
                "answer_relevancy",
                samples,
                scores
            )

            _store("answer_relevancy", df)

            logfire.info(
                "🧪 Answer Relevancy done",
                avg=round(df["answer_relevancy"].mean(), 3)
            )

        await _cooldown(
            _cooldown_standard(),
            "Answer Relevancy",
            status_cb
        )

        # ── Exp 3: Context Precision ──────────────────────────────────────────

        if status_cb:
            status_cb(
                f"🧪 Exp 3/6 — Context Precision ({len(samples)} samples)..."
            )

        with logfire.span("🧪 Exp 3 — Context Precision"):

            inputs = [
                {
                    "user_input": s["question"],
                    "reference": s["reference"],
                    "retrieved_contexts": s["actual_contexts"],
                }
                for s in samples
            ]

            scores = await _batched_score(
                ContextPrecision(llm=judge_llms[2 % len(judge_llms)]),
                inputs,
                samples,
                status_cb,
                "Context Precision",
                llms=judge_llms,
            )

            df = _score_df(
                "context_precision",
                samples,
                scores
            )

            _store("context_precision", df)

            logfire.info(
                "🧪 Context Precision done",
                avg=round(df["context_precision"].mean(), 3)
            )

        await _cooldown(
            _cooldown_standard(),
            "Context Precision",
            status_cb
        )

        # ── Exp 4: Context Recall ─────────────────────────────────────────────

        if status_cb:
            status_cb(
                f"🧪 Exp 4/6 — Context Recall ({len(samples)} samples)..."
            )

        with logfire.span("🧪 Exp 4 — Context Recall"):

            inputs = [
                {
                    "user_input": s["question"],
                    "reference": s["reference"],
                    "retrieved_contexts": s["actual_contexts"],
                }
                for s in samples
            ]

            scores = await _batched_score(
                ContextRecall(llm=judge_llms[3 % len(judge_llms)]),
                inputs,
                samples,
                status_cb,
                "Context Recall",
                llms=judge_llms,
            )

            df = _score_df(
                "context_recall",
                samples,
                scores
            )

            _store("context_recall", df)

            logfire.info(
                "🧪 Context Recall done",
                avg=round(df["context_recall"].mean(), 3)
            )

        await _cooldown(
            _cooldown_standard(),
            "Context Recall",
            status_cb
        )

        # ── Exp 5: Answer Correctness ─────────────────────────────────────────

        if status_cb:
            status_cb(
                "🧪 Exp 5/6 — Answer Correctness batch 1/2..."
            )

        with logfire.span("🧪 Exp 5 — Answer Correctness"):

            inputs = [
                {
                    "user_input": s["question"],
                    "response": s["actual_response"],
                    "reference": s["reference"],
                }
                for s in samples
            ]

            all_scores = await _batched_score(
                AnswerCorrectness(
                    llm=judge_llms[4 % len(judge_llms)],
                    embeddings=ragas_embeddings
                ),
                inputs,
                samples,
                status_cb,
                "Answer Correctness",
                llms=judge_llms,
            )

            df = _score_df(
                "answer_correctness",
                samples,
                all_scores
            )

            _store("answer_correctness", df)

            logfire.info(
                "🧪 Answer Correctness done",
                avg=round(df["answer_correctness"].mean(), 3)
            )

        await _cooldown(
            _cooldown_standard(),
            "Answer Correctness",
            status_cb
        )

        # ── Exp 6: Tool Correctness (no LLM — Jaccard) ───────────────────────

        if status_cb:
            status_cb(
                "⚡ Exp 6/6 — Tool Correctness (zero LLM calls)..."
            )

        with logfire.span("🧪 Exp 6 — Tool Correctness"):

            tool_rows = []

            for s in samples:

                called = set(
                    s.get("actual_tools_called") or []
                )

                expected = set(
                    s.get("expected_tools") or []
                )

                union = len(called | expected)

                score = (
                    len(called & expected) / union
                    if union > 0
                    else 0.0
                )

                tool_rows.append({
                    "question": s["question"][:65],
                    "tool_correctness": round(score, 3)
                })

            df = pd.DataFrame(tool_rows)

            _store("tool_correctness", df)

            logfire.info(
                "🧪 Tool Correctness done",
                avg=round(df["tool_correctness"].mean(), 3)
            )

        if status_cb:
            status_cb(
                "✅ All 6 experiments complete!"
            )

    return results