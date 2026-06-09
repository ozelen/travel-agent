"""Anthropic LLM client — real provider behind the :class:`LLMClient` protocol.

Skeleton implementation: makes a streaming request to the Anthropic
Messages API. We import the SDK lazily so the dependency is optional —
``AGENT_API_LLM_PROVIDER=mock`` (the default) keeps the SDK out of the
import graph.

Real model id MUST come from ``AGENT_API_LLM_MODEL`` — no hard-coded
model strings in source.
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


class AnthropicLLMClient:
    """:class:`LLMClient` over Anthropic Messages API (streaming)."""

    provider: str = "anthropic"  # str (not Literal) to satisfy LLMClient Protocol

    def __init__(
        self,
        *,
        model_id: str,
        api_key: str,
        usage_hook: TokenUsageHook | None = None,
    ) -> None:
        if not model_id:
            raise ValueError(
                "AnthropicLLMClient requires a model id (AGENT_API_LLM_MODEL)."
            )
        if not api_key:
            raise ValueError("AnthropicLLMClient requires AGENT_API_LLM_API_KEY.")
        self.model_id = model_id
        self._api_key = api_key
        self._usage_hook = usage_hook
        self._client: Any = None

    def _ensure_client(self) -> Any:
        if self._client is None:  # pragma: no cover - exercised only in live runs
            from anthropic import AsyncAnthropic

            self._client = AsyncAnthropic(api_key=self._api_key)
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
        anthropic_messages = _to_anthropic_messages(messages)
        system_prompt = _extract_system(messages)
        response = await client.messages.create(
            model=self.model_id,
            max_tokens=max_tokens or 1024,
            system=system_prompt,
            messages=anthropic_messages,
            temperature=temperature if temperature is not None else 0.2,
        )
        text = "".join(block.text for block in response.content if block.type == "text")
        usage = TokenUsageRecord(
            provider=self.provider,
            model_id=self.model_id,
            input_tokens=getattr(response.usage, "input_tokens", 0),
            output_tokens=getattr(response.usage, "output_tokens", 0),
        )
        if self._usage_hook is not None:
            await self._usage_hook(usage)
        finish = _map_finish(getattr(response, "stop_reason", None))
        del purpose  # carried into the usage hook by callers
        return LLMCompletion(text=text, finish_reason=finish, usage=usage)

    async def stream(
        self,
        messages: list[ChatMessage],
        *,
        purpose: str,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> AsyncIterator[str]:  # pragma: no cover - exercised only in live runs
        client = self._ensure_client()
        anthropic_messages = _to_anthropic_messages(messages)
        system_prompt = _extract_system(messages)
        usage = TokenUsageRecord(provider=self.provider, model_id=self.model_id)
        async with client.messages.stream(
            model=self.model_id,
            max_tokens=max_tokens or 1024,
            system=system_prompt,
            messages=anthropic_messages,
            temperature=temperature if temperature is not None else 0.2,
        ) as stream:
            async for text in stream.text_stream:
                yield text
            final = await stream.get_final_message()
            usage = TokenUsageRecord(
                provider=self.provider,
                model_id=self.model_id,
                input_tokens=getattr(final.usage, "input_tokens", 0),
                output_tokens=getattr(final.usage, "output_tokens", 0),
            )
        if self._usage_hook is not None:
            await self._usage_hook(usage)
        del purpose


def _to_anthropic_messages(messages: list[ChatMessage]) -> list[dict[str, str]]:
    return [
        {"role": "user" if m.role == "user" else "assistant", "content": m.content}
        for m in messages
        if m.role in ("user", "assistant")
    ]


def _extract_system(messages: list[ChatMessage]) -> str:
    return "\n\n".join(m.content for m in messages if m.role == "system")


def _map_finish(
    stop_reason: str | None,
) -> Literal["stop", "length", "tool_use", "content_filter", "error"]:
    return {
        "end_turn": "stop",
        "max_tokens": "length",
        "tool_use": "tool_use",
        "stop_sequence": "stop",
    }.get(stop_reason or "", "stop")  # type: ignore[return-value]
