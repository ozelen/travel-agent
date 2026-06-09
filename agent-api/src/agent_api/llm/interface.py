"""LLM provider interface and token-usage hook.

Production implementations (OpenAI, Anthropic) live behind this
interface so the graph code never imports a provider SDK directly. The
``TokenUsageRecord`` shape matches ``token_usage.v1`` from TA-002.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Literal, Protocol

from pydantic import BaseModel, Field

# --- Wire shapes ------------------------------------------------------------


class ChatMessage(BaseModel):
    """A single message in the prompt chain."""

    role: Literal["system", "user", "assistant", "tool"]
    content: str
    name: str | None = None


class TokenUsageRecord(BaseModel):
    """Subset of ``token_usage.v1`` returned with every completion."""

    schema_version: Literal["token_usage.v1"] = "token_usage.v1"
    provider: str
    model_id: str
    input_tokens: int = Field(default=0, ge=0)
    cached_input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    reasoning_tokens: int = Field(default=0, ge=0)
    cost_usd: float | None = None


class LLMCompletion(BaseModel):
    """Non-streamed completion result."""

    text: str
    finish_reason: Literal["stop", "length", "tool_use", "content_filter", "error"]
    usage: TokenUsageRecord


# Token-usage hook — called once per completion. Implementations route to
# the cost ledger (Postgres ``llm_usage_event`` table) and emit metrics.
TokenUsageHook = Callable[[TokenUsageRecord], Awaitable[None]]


# --- Interface --------------------------------------------------------------


class LLMClient(Protocol):
    """Provider-agnostic LLM client.

    Implementations MUST call the registered :data:`TokenUsageHook` exactly
    once per completion (including streamed ones — at stream close).
    """

    provider: str
    model_id: str

    async def complete(
        self,
        messages: list[ChatMessage],
        *,
        purpose: str,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> LLMCompletion: ...

    def stream(
        self,
        messages: list[ChatMessage],
        *,
        purpose: str,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> AsyncIterator[str]: ...


# --- Factory ---------------------------------------------------------------


def get_llm_client(usage_hook: TokenUsageHook | None = None) -> LLMClient:
    """Resolve the configured LLM client.

    Defaults to the mock client; production selects a real provider via
    ``AGENT_API_LLM_PROVIDER`` (one of ``mock``, ``anthropic``,
    ``openai``). The model id MUST be set via ``AGENT_API_LLM_MODEL`` —
    no hard-coded defaults in source for real providers.
    """

    import os

    from agent_api.config import get_settings
    from agent_api.llm.mock import MockLLMClient

    settings = get_settings()
    # AGENT_API_LLM_API_KEY is the canonical name; we also accept the
    # provider's native SDK env var so a user who already set
    # OPENAI_API_KEY / ANTHROPIC_API_KEY doesn't need a duplicate.
    if settings.llm_provider == "anthropic":
        from agent_api.llm.anthropic import AnthropicLLMClient

        api_key = settings.llm_api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        return AnthropicLLMClient(
            model_id=settings.llm_model,
            api_key=api_key,
            usage_hook=usage_hook,
        )
    if settings.llm_provider == "openai":
        from agent_api.llm.openai import OpenAILLMClient

        api_key = settings.llm_api_key or os.environ.get("OPENAI_API_KEY", "")
        return OpenAILLMClient(
            model_id=settings.llm_model,
            api_key=api_key,
            usage_hook=usage_hook,
        )
    return MockLLMClient(model_id=settings.llm_model, usage_hook=usage_hook)
