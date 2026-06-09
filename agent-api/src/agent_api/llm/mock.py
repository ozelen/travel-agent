"""In-memory deterministic LLM client for tests and local dev.

The mock produces a predictable string and accounts a fixed token usage
so contract tests and graph tests stay stable across runs.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from agent_api.llm.interface import (
    ChatMessage,
    LLMCompletion,
    TokenUsageHook,
    TokenUsageRecord,
)


class MockLLMClient:
    """Deterministic mock matching the :class:`LLMClient` protocol."""

    provider: str = "mock"

    def __init__(
        self,
        model_id: str = "mock-model",
        usage_hook: TokenUsageHook | None = None,
        *,
        reply: str = "Mock reply.",
    ) -> None:
        self.model_id = model_id
        self._reply = reply
        self._usage_hook = usage_hook

    async def complete(
        self,
        messages: list[ChatMessage],
        *,
        purpose: str,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> LLMCompletion:
        del purpose, max_tokens, temperature  # unused in the mock
        usage = TokenUsageRecord(
            provider=self.provider,
            model_id=self.model_id,
            input_tokens=sum(len(m.content.split()) for m in messages),
            output_tokens=len(self._reply.split()),
        )
        if self._usage_hook is not None:
            await self._usage_hook(usage)
        return LLMCompletion(text=self._reply, finish_reason="stop", usage=usage)

    async def stream(
        self,
        messages: list[ChatMessage],
        *,
        purpose: str,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> AsyncIterator[str]:
        del messages, purpose, max_tokens, temperature  # unused
        for word in self._reply.split():
            yield word + " "
