"""OpenAI LLM client — skeleton.

Not the primary wire-up for S-003 (Anthropic is the fuller path);
provided here so swapping providers is a config-only change. Imports
the SDK lazily; raises on construction if no api key + model id.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import TYPE_CHECKING, Any, Literal

from agent_api.llm.interface import (
    ChatMessage,
    LLMCompletion,
    TokenUsageHook,
    TokenUsageRecord,
)

if TYPE_CHECKING:  # pragma: no cover
    pass


class OpenAILLMClient:
    """:class:`LLMClient` over OpenAI chat completions (streaming)."""

    provider: str = "openai"

    def __init__(
        self,
        *,
        model_id: str,
        api_key: str,
        usage_hook: TokenUsageHook | None = None,
    ) -> None:
        if not model_id:
            raise ValueError("OpenAILLMClient requires a model id (AGENT_API_LLM_MODEL).")
        if not api_key:
            raise ValueError("OpenAILLMClient requires AGENT_API_LLM_API_KEY.")
        self.model_id = model_id
        self._api_key = api_key
        self._usage_hook = usage_hook
        self._client: Any = None

    def _ensure_client(self) -> Any:
        if self._client is None:  # pragma: no cover - exercised only in live runs
            from openai import AsyncOpenAI

            self._client = AsyncOpenAI(api_key=self._api_key)
        return self._client

    async def complete(
        self,
        messages: list[ChatMessage],
        *,
        purpose: str,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> LLMCompletion:
        client = self._ensure_client()
        response = await client.chat.completions.create(
            model=self.model_id,
            messages=[{"role": m.role, "content": m.content} for m in messages],
            temperature=temperature if temperature is not None else 0.2,
            max_tokens=max_tokens,
        )
        choice = response.choices[0]
        text = choice.message.content or ""
        usage_payload = getattr(response, "usage", None)
        usage = TokenUsageRecord(
            provider=self.provider,
            model_id=self.model_id,
            input_tokens=getattr(usage_payload, "prompt_tokens", 0) or 0,
            output_tokens=getattr(usage_payload, "completion_tokens", 0) or 0,
        )
        if self._usage_hook is not None:
            await self._usage_hook(usage)
        del purpose
        return LLMCompletion(
            text=text, finish_reason=_map_finish(choice.finish_reason), usage=usage
        )

    async def stream(
        self,
        messages: list[ChatMessage],
        *,
        purpose: str,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> AsyncIterator[str]:  # pragma: no cover
        client = self._ensure_client()
        stream = await client.chat.completions.create(
            model=self.model_id,
            messages=[{"role": m.role, "content": m.content} for m in messages],
            temperature=temperature if temperature is not None else 0.2,
            max_tokens=max_tokens,
            stream=True,
        )
        async for chunk in stream:
            for choice in chunk.choices:
                delta = choice.delta.content
                if delta:
                    yield delta
        usage = TokenUsageRecord(provider=self.provider, model_id=self.model_id)
        if self._usage_hook is not None:
            await self._usage_hook(usage)
        del purpose


def _map_finish(
    finish_reason: str | None,
) -> Literal["stop", "length", "tool_use", "content_filter", "error"]:
    return {
        "stop": "stop",
        "length": "length",
        "tool_calls": "tool_use",
        "content_filter": "content_filter",
    }.get(finish_reason or "", "stop")  # type: ignore[return-value]
