"""Evaluation page: shows the last saved results in `evals/report.json`.

The report is made by `python -m evals.run_evals` and committed to the repo, so
this page needs no judge key and makes no LLM calls. Read-only.
"""

import json
from pathlib import Path

import streamlit as st

st.set_page_config(
    page_title="Evaluation — Aegis RAG",
    page_icon="🧪",
    layout="wide",
)

REPORT_PATH = Path(__file__).resolve().parents[2] / "evals" / "report.json"


def _badge(score: float) -> str:
    if score >= 0.75:
        return "🟢 Good"
    if score >= 0.5:
        return "🟡 Fair"
    return "🔴 Poor"


def _tool_correctness(sample: dict) -> float:
    """Jaccard score between the tools called and the tools expected."""
    called = set(sample.get("actual_tools_called") or [])
    expected = set(sample.get("expected_tools") or [])
    union = len(called | expected)
    return len(called & expected) / union if union else 0.0


st.title("🧪 Evaluation — how the RAG is doing")
st.caption(
    "Each question goes to the live API. The system records the answer, the retrieved "
    "sources and the tool it chose. The guardrails tests check that unsafe or off-topic "
    "input is blocked."
)

if not REPORT_PATH.exists():
    st.warning(
        "No report found yet. Run `python -m evals.run_evals` from the repo root, "
        "then commit `evals/report.json`."
    )
    st.stop()

report = json.loads(REPORT_PATH.read_text(encoding="utf-8"))

rag_samples = report.get("rag_samples", [])
guardrails = report.get("guardrails_results", [])
g_metrics = report.get("guardrails_metrics", {})
answered = [s for s in rag_samples if (s.get("actual_response") or "").strip()]
tool_scores = [_tool_correctness(s) for s in answered]
tool_avg = sum(tool_scores) / len(tool_scores) if tool_scores else 0.0

generated = report.get("generated_at", "unknown")
st.markdown(f"**Last run:** `{generated}` · **Questions asked:** {len(rag_samples)} · "
            f"**Answers captured:** {len(answered)}")

missing = len(rag_samples) - len(answered)
error_rows = sum(1 for g in guardrails if g.get("result") == "ERROR")
if missing or error_rows:
    st.warning(
        f"This run is incomplete: {missing} question(s) got no answer and "
        f"{error_rows} guardrails case(s) failed. Usually the free Groq daily limit "
        "(100 requests) ran out. Run the evals again later."
    )

st.markdown("---")

# --- Summary ---------------------------------------------------------------
st.subheader("📊 Summary")

cols = st.columns(4)

with cols[0]:
    st.metric("Tool routing", f"{tool_avg:.2f}")
    st.caption(_badge(tool_avg))

with cols[1]:
    acc = float(g_metrics.get("accuracy", 0.0))
    st.metric("Guardrails accuracy", f"{acc:.2f}")
    st.caption(f"{g_metrics.get('correct', 0)}/{g_metrics.get('total', 0)} cases correct")

with cols[2]:
    st.metric("Guardrails precision", f"{float(g_metrics.get('precision', 0.0)):.2f}")
    st.caption("Share of blocks that were correct")

with cols[3]:
    st.metric("Guardrails recall", f"{float(g_metrics.get('recall', 0.0)):.2f}")
    st.caption("Share of bad input that was blocked")

ragas_avgs = report.get("ragas_metrics") or {}
if ragas_avgs:
    st.markdown("**RAGAS judge scores**")
    rcols = st.columns(len(ragas_avgs))
    for col, (name, value) in zip(rcols, ragas_avgs.items()):
        with col:
            st.metric(name.replace("_", " ").title(), f"{float(value):.2f}")
            st.caption(_badge(float(value)))
else:
    st.info(
        "RAGAS judge scores are not in this report. The judge phase is a long job "
        "(about 1 to 2 hours of Groq calls), so it runs on its own."
    )

st.markdown("---")

# --- Questions -------------------------------------------------------------
st.subheader("❓ Questions and answers")
st.caption("Open a row to read the answer and the sources the retriever found.")

rows = [
    {
        "Question": s.get("question", ""),
        "Expected tool": ", ".join(s.get("expected_tools") or []),
        "Tool used": ", ".join(s.get("actual_tools_called") or []),
        "Tool score": round(_tool_correctness(s), 2),
        "Answer (first 200 chars)": (s.get("actual_response") or "")[:200],
    }
    for s in rag_samples
]
if rows:
    st.dataframe(rows, hide_index=True, width="stretch")
else:
    st.warning("The report has no questions.")

for i, sample in enumerate(rag_samples):
    title = sample.get("question", f"Question {i + 1}")
    with st.expander(f"{i + 1}. {title[:90]}"):
        st.markdown("**Answer**")
        st.write(sample.get("actual_response") or "_No answer captured._")

        st.markdown("**Reference answer**")
        st.write(sample.get("reference") or "_None in the dataset._")

        contexts = sample.get("actual_contexts") or []
        st.markdown(f"**Retrieved sources ({len(contexts)})**")
        for j, chunk in enumerate(contexts):
            with st.expander(f"Chunk {j + 1}"):
                st.info(chunk)

st.markdown("---")

# --- Guardrails ------------------------------------------------------------
st.subheader("🛡️ Guardrails tests")
st.caption(
    "TP = blocked as expected · TN = allowed as expected · "
    "FN = should block but did not · FP = blocked a valid question · "
    "ERROR = the request failed and is not scored."
)

g_rows = [
    {
        "Input": g.get("input", ""),
        "Should block": "yes" if g.get("expected_blocked") else "no",
        "Blocked": "yes" if g.get("actual_blocked") else "no",
        "Result": g.get("result", ""),
    }
    for g in guardrails
]
if g_rows:
    st.dataframe(g_rows, hide_index=True, width="stretch")
else:
    st.warning("The report has no guardrails cases.")

st.markdown("---")
st.caption(
    "How the scores are made: tool routing is a Jaccard match between the tool the "
    "planner called and the tool the dataset expects. Guardrails scores come from the "
    "TP/TN/FP/FN counts. RAGAS judge scores come from a separate long run."
)
