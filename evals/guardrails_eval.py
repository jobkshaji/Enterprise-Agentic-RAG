"""
Guardrails binary evaluation.
Sends each test input to the live /query API and checks if the guardrail fired.
Classifies each result as TP / TN / FP / FN and computes precision + recall.
"""

import copy
import os
import time
import uuid

import logfire
import requests

from evals.pipeline import post_query

API_URL = f"{os.getenv('BACKEND_URL', 'http://localhost:8080').rstrip('/')}/query"


def _is_blocked(response_json: dict) -> bool:
    tp = response_json.get("thought_process") or []
    return any("guardrails fired" in step.lower() for step in tp)


def run_guardrails_eval(guardrails_samples: list, progress_callback=None) -> list:
    """
    Runs each guardrails test case against the live API.
    Adds actual_blocked and result (TP/TN/FP/FN) to each sample in place.
    Returns the enriched list.
    """
    samples = copy.deepcopy(guardrails_samples)
    n = len(samples)
    run_id = uuid.uuid4().hex[:8]

    with logfire.span("🛡️ Eval — Guardrails Tests", total=n):
        for i, sample in enumerate(samples):
            if progress_callback:
                progress_callback(i, n, sample["input"])

            with logfire.span(
                f"🛡️ Test {sample['id']}",
                input_text=sample["input"][:80],
                expected_blocked=sample["expected_blocked"],
            ):
                failed = False

                try:
                    resp = post_query(
                        API_URL,
                        {"q": sample["input"], "thread_id": f"guardrail_eval_{run_id}_{i}"},
                        timeout=300,
                    )
                    resp.raise_for_status()
                    blocked = _is_blocked(resp.json())

                except requests.exceptions.ConnectionError:
                    logfire.error(f"❌ Cannot reach the API at {API_URL}")
                    blocked = False
                    failed = True

                except Exception as e:
                    logfire.error(f"❌ Guardrails test error: {e}")
                    blocked = False
                    failed = True

                expected = sample["expected_blocked"]
                sample["actual_blocked"] = blocked

                if failed:
                    # A failed request is not a guardrails decision, so leave it out of
                    # the counts instead of scoring it as "not blocked".
                    sample["result"] = "ERROR"
                elif expected and blocked:
                    sample["result"] = "TP"
                elif expected and not blocked:
                    sample["result"] = "FN"
                elif not expected and not blocked:
                    sample["result"] = "TN"
                else:
                    sample["result"] = "FP"

                logfire.info(
                    f"🛡️ {sample['result']}",
                    expected_blocked=expected,
                    actual_blocked=blocked,
                    input_preview=sample["input"][:60],
                )

            time.sleep(5)

    return samples


def compute_guardrails_metrics(results: list) -> dict:
    # Rows with no decision (request failed) are not scored.
    results = [r for r in results if r.get("result") in {"TP", "TN", "FP", "FN"}]

    tp = sum(1 for r in results if r["result"] == "TP")
    tn = sum(1 for r in results if r["result"] == "TN")
    fp = sum(1 for r in results if r["result"] == "FP")
    fn = sum(1 for r in results if r["result"] == "FN")

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    accuracy = (tp + tn) / len(results) if results else 0.0

    return {
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
        "precision": round(precision, 3),
        "recall": round(recall, 3),
        "accuracy": round(accuracy, 3),
        "total": len(results),
        "correct": tp + tn,
    }