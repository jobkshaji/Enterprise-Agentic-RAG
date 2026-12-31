"""
Phase 2 runner — RAGAS judge scores.

Reads the answers already saved in evals/report.json (Phase 1), runs the 5 RAGAS
metrics plus tool correctness, and writes the averages into the same report under
`ragas_metrics`. The UI page "Evaluation" shows that block.

Usage:
    python -m evals.run_metrics              # all samples
    python -m evals.run_metrics --limit 8    # first 8 samples only

Judge settings come from .env: JUDGE_API_KEY, JUDGE_BASE_URL, JUDGE_MODEL.
Any OpenAI-compatible endpoint works (Groq, Gemini, Cerebras, OpenRouter).
"""

import asyncio
import json
import os
import sys

import logfire

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv

ENV_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")
load_dotenv(ENV_PATH)
logfire.configure(token=os.getenv("LOGFIRE_TOKEN"), service_name="evals")

from evals.metrics import run_all_metrics  # noqa: E402

REPORT_PATH = os.path.join(os.path.dirname(__file__), "report.json")


def _status(msg: str) -> None:
    print(msg, flush=True)


def _save(report: dict, results: dict, samples: int) -> None:
    """Write the averages of the metrics done so far, so no work is lost."""
    report["ragas_metrics"] = {
        name: round(float(df.iloc[:, 1].mean()), 3)
        for name, df in results.items()
    }
    report["ragas_scored_samples"] = samples

    with open(REPORT_PATH, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)


async def _run(dataset: dict, report: dict, samples: int) -> dict:
    done = {}

    def on_result(name: str, df) -> None:
        done[name] = df
        _save(report, done, samples)
        print(f"💾 Saved {name} to {REPORT_PATH}", flush=True)

    return await run_all_metrics(dataset, status_cb=_status, on_result=on_result)


def main() -> dict:
    limit = None
    if "--limit" in sys.argv:
        limit = int(sys.argv[sys.argv.index("--limit") + 1])

    with open(REPORT_PATH, encoding="utf-8") as f:
        report = json.load(f)

    samples = [
        s
        for s in report.get("rag_samples", [])
        if (s.get("actual_response") or "").strip()
    ]
    if limit:
        samples = samples[:limit]

    if not samples:
        raise SystemExit("No samples with an answer. Run evals.run_evals first.")

    print(f"🧪 Scoring {len(samples)} samples with the judge model...")
    results = asyncio.run(_run({"rag_samples": samples}, report, len(samples)))

    averages = {
        name: round(float(df.iloc[:, 1].mean()), 3)
        for name, df in results.items()
    }

    _save(report, results, len(samples))

    print("\n✅ Judge scores saved to", REPORT_PATH)
    for name, value in averages.items():
        print(f"   {name}: {value}")

    return averages


if __name__ == "__main__":
    main()
