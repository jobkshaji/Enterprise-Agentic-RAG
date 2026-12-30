import logfire
from tenacity import before_sleep_log, retry, stop_after_attempt, wait_exponential

from app.agents.state import AgentState
from app.config import settings
from app.gateways import llm_client


def generate_node(state: AgentState):
    """
    Synthesizes a response using both Documentation Context AND Conversation History.
    Uses the OpenAI-compatible Groq client (not LangChain) so the call goes
    straight to the provider, with the fallback key as a retry target.
    """
    query = state["current_query"]

    history_str = ""
    for msg in state["messages"][:-1]:
        role = "User" if msg["role"] == "user" else "Assistant"
        history_str += f"{role}: {msg['content']}\n"

    user_msg = state["messages"][-1]["content"] if state["messages"] else ""

    if query == "CONVERSATIONAL":
        logfire.info("Generating conversational response using memory.")
        prompt = f"""
        You are a friendly and helpful Enterprise AI Assistant.
        Answer the user's latest message using the CONVERSATION HISTORY below.

        CONVERSATION HISTORY:
        {history_str}

        LATEST MESSAGE:
        "{user_msg}"
        """
    else:
        logfire.info("Generating technical RAG response.")
        max_context_chars = 25000
        full_context = ""

        for doc in state["documents"]:
            if len(full_context) + len(doc) < max_context_chars:
                full_context += doc + "\n\n"
            else:
                logfire.warning("Context truncated to fit Groq TPM limits.")
                break

        prompt = f"""
        You are a Senior Technical Architect.
        Answer the question using ONLY the TECHNICAL CONTEXT provided.

        Rules:
        - Every command, number, version, URL and name in your answer must come from the TECHNICAL CONTEXT.
        - Do not add facts, examples or versions from your own knowledge.
        - If the context has only part of the answer, answer with the part that the context supports. Do not add missing details.
        - Say "The provided documents do not cover this." only when the context has no useful information for the question.
        - Write the answer in full sentences. Put every command inside a sentence and wrap the command in backticks.
          Good: "Run `kubectl apply -f https://k8s.io/examples/application/job/redis/redis-pod.yaml` to create the Redis pod."
          Bad: a bare line with only a command and no sentence around it.
        - Do not write a summary or lead-in sentence like "Here is how to do it". Start directly with the first step, written as a sentence.
        - Keep the answer short and direct. Give the steps in order, each step in its own sentence.
        - Do not use bold headings. Do not close with a note or a comment unless the context has it as a required step.

        TECHNICAL CONTEXT:
        {full_context}

        CONVERSATION HISTORY:
        {history_str}

        USER QUESTION:
        "{user_msg}"
        """

    with logfire.span("✍️ LLM Synthesis"):
        try:
            response = _generate_response(prompt)
            content = response.choices[0].message.content
            logfire.info("✅ Response synthesised via LLM.")

            return {
                "final_answer": content,
                "status": "Response generated.",
                "plan": state["plan"],
                "messages": [{"role": "assistant", "content": content}],
            }

        except Exception as e:
            logfire.error(f"LLM Generation failed after retries: {e}")
            raise e


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=1, max=5),
    reraise=True,
    before_sleep=before_sleep_log(logfire, "warning"), 
)
def _generate_response(prompt: str):
    """Call Groq with retry logic for transient failures."""
    return llm_client.chat.completions.create(
        model=settings.LLM_MODEL,
        messages=[{"role": "user", "content": prompt}],
    )