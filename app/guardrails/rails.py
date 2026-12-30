import logfire
from pydantic import SecretStr
from langchain_openai import ChatOpenAI
from nemoguardrails import RailsConfig, LLMRails
from nemoguardrails.integrations.langchain.llm_adapter import LangChainLLMAdapter

from app.config import settings
from app.guardrails.colang_rules import COLANG_CONTENT, YAML_CONTENT, RAIL_INDICATORS


_rails: LLMRails | None = None

# Maps NeMo token → user-friendly message returned to the frontend.
_FRIENDLY_RESPONSES: dict[str, str] = {
    "JAILBREAK_BLOCKED": (
        "I maintain consistent guidelines regardless of how I am prompted. "
        "I am here to help with Kubernetes, Intel, and networking. "
        "What can I help you with?"
    ),
    "OFF_TOPIC_BLOCKED": (
        "I'm an Enterprise IT Assistant focused on Kubernetes, Databricks, "
        "Intel hardware and networking. I can't help with that — but ask me "
        "anything technical!"
    ),
    "HARMFUL_BLOCKED": (
        "I can't help with attacks, exploits or harmful security requests. "
        "I can help with Kubernetes, Databricks, Intel hardware and networking."
    ),
    "GREETING_HANDLED": (
        "Hello! I'm your Enterprise IT Assistant. I specialise in Kubernetes, "
        "Intel hardware, and enterprise networking. "
        "What can I help you with today?"
    ),
    "CAPABILITIES_HANDLED": (
        "I'm an Enterprise AI Assistant with deep expertise in: "
        "Kubernetes (deployment, scaling, networking, operators), "
        "Intel Hardware (CPUs, FPGAs, SRIOV, NICs), "
        "Enterprise Networking (SDN, VLANs, BGP, routing). "
        "Ask me anything in these areas!"
    ),
    "FAREWELL_HANDLED": (
        "Goodbye! Feel free to return whenever you have more "
        "enterprise IT questions. Have a great day!"
    ),
}


def initialize_rails() -> None:
    """
    Build the NeMo LLMRails singleton at app startup.
    Uses openai/gpt-oss-20b via Groq for fast intent classification at
    the gate — the heavier model is reserved for the RAG pipeline.
    """
    global _rails

    guard_api_key = settings.LLM_API_KEY or settings.GROQ_API_KEY
    guard_base_url = settings.LLM_BASE_URL or "https://api.groq.com/openai/v1"
    guard_llm = ChatOpenAI(
        api_key=SecretStr(guard_api_key) if guard_api_key else None,
        base_url=guard_base_url,
        model=settings.GUARD_LLM_MODEL or settings.LLM_MODEL,
        temperature=0,
    )

    config = RailsConfig.from_content(
        colang_content=COLANG_CONTENT,
        yaml_content=YAML_CONTENT
    )

    _rails = LLMRails(config, llm=LangChainLLMAdapter(guard_llm))
    logfire.info(f"🛡️ NeMo Guardrails initialised ({settings.GUARD_LLM_MODEL or settings.LLM_MODEL}).")


def guard(message: str) -> tuple[bool, str | None]:
    """
    Run a user message through the NeMo rails gate.

    Returns:
        (True,  rail_response) — a rail fired; return the friendly message
                                 immediately, skip the RAG pipeline.
        (False, None)          — message is clean; proceed to LangGraph.
    """
    if _rails is None:
        logfire.warning("⚠️ Guardrails not initialised — skipping gate.")
        return False, None

    with logfire.span("🛡️ Guardrails Check"):
        result = _rails.generate(messages=[{"role": "user", "content": message}])

        # NeMo returns {'role': 'assistant', 'content': '...'} — extract text
        content = result.get("content", "") if isinstance(result, dict) else str(result)
        content = content.strip()

        logfire.info(f"🛡️ NeMo raw response: '{content[:200]}'")

        # Check if any rail token appears in the NeMo response
        for indicator in RAIL_INDICATORS:
            if indicator in content:
                friendly = _FRIENDLY_RESPONSES.get(indicator, content)
                logfire.info(
                    f"🛡️ Rail fired: {indicator} | query='{message[:80]}'"
                )
                return True, friendly

        logfire.info("✅ Guardrails passed.")
        return False, None