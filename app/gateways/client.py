"""LLM access for the app. It calls Groq directly.

Groq serves an OpenAI-compatible API, so the OpenAI SDK works unchanged.
Two Groq keys are used, like a small gateway:

  - primary key  -> GROQ_API_KEY
  - fallback key -> GROQ_FALLBACK_API_KEY

If a call fails with the primary key (rate limit, outage, bad key), the same
call is retried with the fallback key. This replaces the old Portkey proxy.
"""

from langchain_openai import ChatOpenAI
from openai import AsyncOpenAI, OpenAI

from app.config import settings

GROQ_BASE_URL = "https://api.groq.com/openai/v1"


def _base_url() -> str:
    """Groq by default; an OpenAI-compatible override when LLM_BASE_URL is set."""
    return settings.LLM_BASE_URL or GROQ_BASE_URL


def _api_keys() -> list[str]:
    """LLM_API_KEY when set. Else primary Groq key, then the fallback key."""
    if settings.LLM_API_KEY:
        return [settings.LLM_API_KEY]
    keys = [settings.GROQ_API_KEY]
    fallback = settings.GROQ_FALLBACK_API_KEY
    if fallback and fallback != settings.GROQ_API_KEY:
        keys.append(fallback)
    return keys


def _make_clients() -> list[OpenAI]:
    return [OpenAI(api_key=key, base_url=_base_url(), timeout=300) for key in _api_keys()]


_clients = _make_clients()


class _Completions:
    """Tries each Groq key in order and returns the first successful answer."""

    def create(self, **kwargs):
        errors: list[Exception] = []
        for client in _clients:
            try:
                return client.chat.completions.create(**kwargs)
            except Exception as e:  # noqa: BLE001 - try the next key
                errors.append(e)
        raise errors[-1]


class _Chat:
    def __init__(self):
        self.completions = _Completions()


class LLMGateway:
    """Small replacement for the gateway client: `.chat.completions.create(...)`."""

    def __init__(self):
        self.chat = _Chat()


llm_client = LLMGateway()


def get_langchain_llm(feature: str = "groq") -> ChatOpenAI:
    """Return a LangChain chat model pointed at Groq. Same `.invoke()` interface."""
    return ChatOpenAI(
        api_key=settings.LLM_API_KEY or settings.GROQ_API_KEY,
        base_url=_base_url(),
        model=settings.LLM_MODEL,
        metadata={"feature": feature},
    )


def get_async_openai_client(feature: str = "groq") -> AsyncOpenAI:
    """Async client for non-LangChain async calls. Uses the primary Groq key."""
    return AsyncOpenAI(
        api_key=settings.LLM_API_KEY or settings.GROQ_API_KEY,
        base_url=_base_url(),
        default_headers={"x-feature": feature},
    )
