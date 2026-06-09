"""Authorization for MCP tools.

For the TA-004 skeleton we ship two backends:
  - `AlwaysAllowBackend` (dev / tests / fallback) — every call permitted
  - `DenyAllBackend` — used to prove the denied path end-to-end

TA-011 will introduce token-scoped + session-scoped backends. The
`AuthPrincipal` shape matches TA-002 `mcp_tool_call.AuthPrincipal`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from django.conf import settings


@dataclass(frozen=True, slots=True)
class AuthPrincipal:
    """Identity attached to an MCP call.

    Mirrors `mcp_tool_call.v1` AuthPrincipal:
      principal_kind ∈ {"service", "customer", "agent"}
    """

    principal_kind: str
    principal_id: str
    scopes: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class AuthDecision:
    allowed: bool
    reason: str = ""
    error_code: str = ""


class AuthzBackend(Protocol):
    def check(self, principal: AuthPrincipal, *, tool: str, scope: str) -> AuthDecision: ...


class AlwaysAllowBackend:
    """Dev backend — every call passes. Used when CATALOG_AUTHZ_BACKEND=dev."""

    def check(
        self, principal: AuthPrincipal, *, tool: str, scope: str
    ) -> AuthDecision:
        return AuthDecision(allowed=True)


class DenyAllBackend:
    """Test backend — every call denied. Used to exercise the denied path."""

    def check(
        self, principal: AuthPrincipal, *, tool: str, scope: str
    ) -> AuthDecision:
        return AuthDecision(
            allowed=False,
            reason=f"Backend deny-all rejected {tool} (scope {scope}).",
            error_code="AUTH_DENIED",
        )


_BACKENDS = {
    "dev": AlwaysAllowBackend,
    "always_allow": AlwaysAllowBackend,
    "deny": DenyAllBackend,
    "deny_all": DenyAllBackend,
}


def get_backend() -> AuthzBackend:
    name = getattr(settings, "AUTHZ_BACKEND", "dev")
    cls = _BACKENDS.get(name, AlwaysAllowBackend)
    return cls()


def parse_principal(payload: dict | None) -> AuthPrincipal:
    """Parse the `auth` block on an incoming tool call.

    Falls back to an anonymous service principal so the dev backend can
    still answer; real backends will reject missing auth.
    """
    payload = payload or {}
    return AuthPrincipal(
        principal_kind=payload.get("principal_kind", "service"),
        principal_id=payload.get("principal_id", "svc_anonymous"),
        scopes=list(payload.get("scopes", [])),
    )
