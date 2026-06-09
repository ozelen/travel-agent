"""LLM provider boundary.

The interface is provider-agnostic; production wires OpenAI/Anthropic
behind it; tests and local dev get the in-memory :class:`MockLLMClient`.
Provider is selected via ``AGENT_API_LLM_PROVIDER``.
"""

from agent_api.llm.interface import (
    ChatMessage,
    LLMClient,
    LLMCompletion,
    TokenUsageHook,
    TokenUsageRecord,
    get_llm_client,
)
from agent_api.llm.mock import MockLLMClient

__all__ = [
    "ChatMessage",
    "LLMClient",
    "LLMCompletion",
    "MockLLMClient",
    "TokenUsageHook",
    "TokenUsageRecord",
    "get_llm_client",
]
