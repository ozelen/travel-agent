"""HTTP MCP client — Agent API → Travel Catalog tool surface.

Implements :class:`agent_api.mcp.interface.CatalogMcpClient` over HTTP.
Each of the 4 catalog hotel tools has a dedicated method that:

1. Validates the outgoing args against the JSON Schema in
   ``docs/contracts/json-schema/mcp_hotel_tools.json``.
2. POSTs to ``{CATALOG_MCP_URL}/<tool_name>``.
3. Maps the HTTP status onto a typed exception
   (:class:`McpToolError` / :class:`McpToolUnavailable` /
   :class:`McpToolTimeout`).
4. Parses the response JSON into the matching pydantic model from
   :mod:`agent_api.mcp.types`.
5. Records a :class:`McpToolCallRecord` audit row via the audit hook
   (defaults to writing to the ``mcp_call_event`` Postgres table; tests
   inject a no-op sink).

The class is the only path Agent API has to authorized catalog data.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, ClassVar, Literal

import httpx
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from agent_api.config import CatalogMcpSettings, get_catalog_mcp_settings
from agent_api.mcp.interface import (
    AuthPrincipal,
    McpToolCallRecord,
    McpToolError,
    McpToolTimeout,
    McpToolUnavailable,
)
from agent_api.mcp.types import (
    FindHotelsLocalInput,
    FindHotelsLocalOutput,
    RefineSearchInput,
    RefineSearchOutput,
    SearchDestinationLiveInput,
    SearchDestinationLiveOutput,
    ShortlistWithPricesInput,
    ShortlistWithPricesOutput,
)

McpStatus = Literal["succeeded", "failed", "timed_out", "denied", "rate_limited", "partial"]

# ----------------------------------------------------------------------------
# Audit hook
# ----------------------------------------------------------------------------

# Status-code partitions for error mapping. Kept as constants to satisfy
# ruff's no-magic-numbers rule and to make the policy explicit.
_HTTP_BAD_REQUEST = 400
_HTTP_UNAUTHORIZED = 401
_HTTP_FORBIDDEN = 403
_HTTP_RATE_LIMITED = 429
_HTTP_SERVER_ERROR = 500

AuditHook = Callable[[McpToolCallRecord], Awaitable[None]]
"""Called once per tool invocation (success or failure).

Default implementation is a no-op; production wires this to the
SQLAlchemy session that writes :class:`McpCallEventORM`. Keeping the
hook injectable lets tests assert on the audit row without standing up
Postgres.
"""


async def _noop_audit_hook(_record: McpToolCallRecord) -> None:
    return None


# ----------------------------------------------------------------------------
# Schema cache
# ----------------------------------------------------------------------------

# JSON Schema lives in the monorepo at docs/contracts/json-schema/. The agent
# api package is at <repo>/agent-api/src/agent_api/; the schemas are at
# <repo>/docs/contracts/json-schema/.
_REPO_ROOT = Path(__file__).resolve().parents[4]
_SCHEMAS_DIR = _REPO_ROOT / "docs" / "contracts" / "json-schema"
_HOTEL_TOOLS_SCHEMA_PATH = _SCHEMAS_DIR / "mcp_hotel_tools.json"


def _load_validators() -> tuple[
    dict[str, Draft202012Validator], dict[str, Draft202012Validator]
]:
    """Build per-tool input/output validators with cross-file ``$ref`` support.

    Returns ``(input_validators, output_validators)``, both keyed by the
    dotted tool name (``catalog.find_hotels_local`` etc.). Missing schema
    files are tolerated — validators fall back to a no-op so the http
    client still works in an environment where the contract files have
    been moved (the contract test in
    ``tests/contract/test_mcp_tool_schemas.py`` is what catches drift).
    """

    if not _HOTEL_TOOLS_SCHEMA_PATH.exists():  # pragma: no cover - dev safety
        return {}, {}

    resources: list[tuple[str, Resource[Any]]] = []
    for path in _SCHEMAS_DIR.glob("*.json"):
        try:
            contents = json.loads(path.read_text())
        except json.JSONDecodeError:  # pragma: no cover - defensive
            continue
        # Drop $id so the resource is keyed by the bare filename — matches
        # how cross-file $refs are written in the contracts.
        contents = {k: v for k, v in contents.items() if k != "$id"}
        resources.append(
            (path.name, Resource.from_contents(contents, default_specification=DRAFT202012))
        )
    registry = Registry().with_resources(resources)

    tools = json.loads(_HOTEL_TOOLS_SCHEMA_PATH.read_text()).get("tools", {})
    defs = json.loads(_HOTEL_TOOLS_SCHEMA_PATH.read_text()).get("$defs", {})

    inputs: dict[str, Draft202012Validator] = {}
    outputs: dict[str, Draft202012Validator] = {}
    for name, spec in tools.items():
        # Inline the $defs into a scoped wrapper so the input/output schemas
        # can resolve local $ref like "#/$defs/DestinationInput" without
        # carrying the parent tools envelope.
        input_schema = {"$defs": defs, **spec["input"]}
        output_schema = {"$defs": defs, **spec["output"]}
        inputs[name] = Draft202012Validator(input_schema, registry=registry)
        outputs[name] = Draft202012Validator(output_schema, registry=registry)
    return inputs, outputs


_INPUT_VALIDATORS, _OUTPUT_VALIDATORS = _load_validators()


# ----------------------------------------------------------------------------
# Client
# ----------------------------------------------------------------------------


class HttpCatalogMcpClient:
    """HTTP MCP client over ``httpx.AsyncClient``.

    Holds one ``httpx.AsyncClient`` for the lifetime of the process.
    Each tool method is a thin wrapper around :meth:`_invoke`, which
    handles validation, HTTP, error mapping, parsing, and audit.
    """

    args_schema_ref: ClassVar[str] = "mcp_hotel_tools.json#/tools/{tool}/input"
    result_schema_ref: ClassVar[str] = "mcp_hotel_tools.json#/tools/{tool}/output"

    def __init__(
        self,
        *,
        settings: CatalogMcpSettings | None = None,
        http: httpx.AsyncClient | None = None,
        audit_hook: AuditHook | None = None,
    ) -> None:
        self._settings = settings or get_catalog_mcp_settings()
        self._owns_http = http is None
        self._http = http or httpx.AsyncClient(
            base_url=self._settings.url.rstrip("/"),
            timeout=self._settings.timeout_seconds,
        )
        self._audit_hook = audit_hook or _noop_audit_hook

    # -- Public typed surface ------------------------------------------------

    async def find_hotels_local(
        self,
        payload: FindHotelsLocalInput,
        *,
        conversation_id: str,
        turn_id: str,
        auth: AuthPrincipal,
    ) -> FindHotelsLocalOutput:
        raw = await self._invoke(
            tool_name="catalog.find_hotels_local",
            args=payload.model_dump(mode="json", exclude_none=True),
            conversation_id=conversation_id,
            turn_id=turn_id,
            auth=auth,
            result_count_path=lambda data: len(data.get("candidates", [])),
        )
        return FindHotelsLocalOutput.model_validate(raw)

    async def shortlist_with_prices(
        self,
        payload: ShortlistWithPricesInput,
        *,
        conversation_id: str,
        turn_id: str,
        auth: AuthPrincipal,
    ) -> ShortlistWithPricesOutput:
        raw = await self._invoke(
            tool_name="catalog.shortlist_with_prices",
            args=payload.model_dump(mode="json", exclude_none=True),
            conversation_id=conversation_id,
            turn_id=turn_id,
            auth=auth,
            result_count_path=lambda data: int(data.get("returned_count", 0)),
        )
        return ShortlistWithPricesOutput.model_validate(raw)

    async def search_destination_live(
        self,
        payload: SearchDestinationLiveInput,
        *,
        conversation_id: str,
        turn_id: str,
        auth: AuthPrincipal,
    ) -> SearchDestinationLiveOutput:
        raw = await self._invoke(
            tool_name="catalog.search_destination_live",
            args=payload.model_dump(mode="json", exclude_none=True),
            conversation_id=conversation_id,
            turn_id=turn_id,
            auth=auth,
            result_count_path=lambda data: len(data.get("partial_offers", [])),
        )
        return SearchDestinationLiveOutput.model_validate(raw)

    async def refine_search(
        self,
        payload: RefineSearchInput,
        *,
        conversation_id: str,
        turn_id: str,
        auth: AuthPrincipal,
    ) -> RefineSearchOutput:
        raw = await self._invoke(
            tool_name="catalog.refine_search",
            args=payload.model_dump(mode="json", exclude_none=True),
            conversation_id=conversation_id,
            turn_id=turn_id,
            auth=auth,
            result_count_path=lambda data: len(data.get("offers", [])),
        )
        return RefineSearchOutput.model_validate(raw)

    # -- Backward-compatible generic surface ---------------------------------

    async def call_tool(
        self,
        tool_name: str,
        args: dict[str, Any],
        *,
        conversation_id: str,
        turn_id: str,
        auth: AuthPrincipal,
    ) -> McpToolCallRecord:
        """Untyped escape hatch — returns the audit record for legacy callers."""

        started_at = datetime.now(UTC)
        record = McpToolCallRecord(
            tool_call_id=f"mcp_{uuid.uuid4().hex}",
            conversation_id=conversation_id,
            turn_id=turn_id,
            audit_id=f"audit_{uuid.uuid4().hex}",
            tool_name=tool_name,
            args_schema_ref=self.args_schema_ref.format(tool=tool_name),
            args=args,
            auth=auth,
            status="failed",
            started_at=started_at,
        )
        try:
            data = await self._raw_post(tool_name, args, conversation_id=conversation_id, turn_id=turn_id, auth=auth)
        except McpToolError as err:
            record.completed_at = datetime.now(UTC)
            record.latency_ms = _ms_since(started_at)
            record.status = _status_from_error(err)
            record.metadata = {"error_code": err.code, "error_message": err.message}
            await self._audit_hook(record)
            raise
        record.completed_at = datetime.now(UTC)
        record.latency_ms = _ms_since(started_at)
        record.status = "succeeded"
        record.result_schema_ref = self.result_schema_ref.format(tool=tool_name)
        record.result_summary = {"keys": sorted(data)[:8]}
        await self._audit_hook(record)
        return record

    async def close(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    # -- Internals -----------------------------------------------------------

    async def _invoke(
        self,
        *,
        tool_name: str,
        args: dict[str, Any],
        conversation_id: str,
        turn_id: str,
        auth: AuthPrincipal,
        result_count_path: Callable[[dict[str, Any]], int] | None = None,
    ) -> dict[str, Any]:
        """Validate → POST → parse → audit. Returns the parsed JSON body."""

        validator = _INPUT_VALIDATORS.get(tool_name)
        if validator is not None:
            errors = sorted(validator.iter_errors(args), key=lambda e: e.path)
            if errors:
                msg = "; ".join(f"{list(e.absolute_path)}: {e.message}" for e in errors[:3])
                raise McpToolError(
                    code="invalid_args",
                    message=f"Tool args failed JSON Schema validation: {msg}",
                )

        started_at = datetime.now(UTC)
        record = McpToolCallRecord(
            tool_call_id=f"mcp_{uuid.uuid4().hex}",
            conversation_id=conversation_id,
            turn_id=turn_id,
            audit_id=f"audit_{uuid.uuid4().hex}",
            tool_name=tool_name,
            args_schema_ref=self.args_schema_ref.format(tool=tool_name),
            result_schema_ref=self.result_schema_ref.format(tool=tool_name),
            args=args,
            auth=auth,
            status="failed",
            started_at=started_at,
        )

        try:
            data = await self._raw_post(tool_name, args, conversation_id=conversation_id, turn_id=turn_id, auth=auth)
        except McpToolError as err:
            record.completed_at = datetime.now(UTC)
            record.latency_ms = _ms_since(started_at)
            record.status = _status_from_error(err)
            record.metadata = {"error_code": err.code, "error_message": err.message}
            await self._audit_hook(record)
            raise

        # Output validation is best-effort — if the schema lookup didn't find
        # this tool we still return the parsed body. Pydantic parsing in the
        # caller catches a wholly mis-shaped response.
        out_validator = _OUTPUT_VALIDATORS.get(tool_name)
        if out_validator is not None:
            errors = sorted(out_validator.iter_errors(data), key=lambda e: e.path)
            if errors:
                msg = "; ".join(f"{list(e.absolute_path)}: {e.message}" for e in errors[:3])
                record.completed_at = datetime.now(UTC)
                record.latency_ms = _ms_since(started_at)
                record.status = "failed"
                record.metadata = {"error_code": "invalid_response", "error_message": msg}
                await self._audit_hook(record)
                raise McpToolError(
                    code="invalid_response",
                    message=f"Tool response failed JSON Schema validation: {msg}",
                )

        record.completed_at = datetime.now(UTC)
        record.latency_ms = _ms_since(started_at)
        record.status = "succeeded"
        result_count = result_count_path(data) if result_count_path else None
        record.result_summary = {
            "result_count": result_count,
            "freshness": data.get("freshness"),
        }
        await self._audit_hook(record)
        return data

    async def _raw_post(
        self,
        tool_name: str,
        args: dict[str, Any],
        *,
        conversation_id: str = "",
        turn_id: str = "",
        auth: AuthPrincipal | None = None,
    ) -> dict[str, Any]:
        """One POST. Maps transport errors to typed exceptions.

        Catalog dispatcher contract:
          - URL: ``/tools/<tool_name>`` (full ``catalog.<tool>`` accepted too)
          - Body: ``{"args": {...}, "conversation_id": ..., "turn_id": ...,
                     "auth": {...}}``
          - Success body: ``{"status": "succeeded", "result": {...},
                              "audit_id": ..., "tool_call_id": ...}``
          - Failure body: ``{"status": "failed"|"denied", "error": {...}}``
        """

        headers: dict[str, str] = {"Content-Type": "application/json"}
        # ``auth_token`` (AGENT_API_CATALOG_AUTH_TOKEN) wins when both are set
        # — it's the S-003 contract name. Fall back to the historical
        # ``service_token`` so existing dev setups keep working.
        token = self._settings.auth_token or self._settings.service_token
        if token:
            headers["Authorization"] = f"Bearer {token}"

        envelope: dict[str, Any] = {"args": args}
        if conversation_id:
            envelope["conversation_id"] = conversation_id
        if turn_id:
            envelope["turn_id"] = turn_id
        if auth is not None:
            envelope["auth"] = {
                "principal_kind": auth.principal_kind,
                "principal_id": auth.principal_id,
                "scopes": list(auth.scopes),
            }

        try:
            response = await self._http.post(
                f"/tools/{tool_name}", json=envelope, headers=headers
            )
        except httpx.TimeoutException as exc:
            raise McpToolTimeout(message=f"{tool_name} timed out: {exc}") from exc
        except httpx.RequestError as exc:
            raise McpToolUnavailable(
                code="transport_error", message=f"{tool_name} transport error: {exc}"
            ) from exc

        if response.status_code >= _HTTP_SERVER_ERROR:
            raise McpToolUnavailable(
                code=f"http_{response.status_code}",
                message=f"{tool_name} returned {response.status_code}: {response.text[:200]}",
            )
        if response.status_code in {_HTTP_UNAUTHORIZED, _HTTP_FORBIDDEN}:
            raise McpToolError(
                code="denied",
                message=f"{tool_name} denied ({response.status_code})",
                retriable=False,
            )
        if response.status_code == _HTTP_RATE_LIMITED:
            raise McpToolError(
                code="rate_limited", message=f"{tool_name} rate-limited", retriable=True
            )
        if response.status_code >= _HTTP_BAD_REQUEST:
            raise McpToolError(
                code=f"http_{response.status_code}",
                message=f"{tool_name} failed: {response.text[:200]}",
            )

        try:
            data = response.json()
        except json.JSONDecodeError as exc:
            raise McpToolError(
                code="invalid_response",
                message=f"{tool_name} returned non-JSON body",
            ) from exc

        if not isinstance(data, dict):
            raise McpToolError(
                code="invalid_response",
                message=f"{tool_name} returned non-object body",
            )
        # Catalog dispatcher wraps tool outputs in a status envelope; the
        # callers expect the raw output payload (FindHotelsLocalOutput etc.).
        status_ = data.get("status")
        if status_ in {"failed", "denied"}:
            err = data.get("error") or {}
            raise McpToolError(
                code=err.get("code") or status_,
                message=err.get("message") or f"{tool_name} {status_}",
                retriable=bool(err.get("retriable", False)),
            )
        result = data.get("result")
        if isinstance(result, dict):
            return result
        # Older or differently-shaped responses (e.g. straight payloads)
        # fall through unwrapped so the caller's pydantic validation
        # still gets a chance to run.
        return data


# ----------------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------------


def _ms_since(started_at: datetime) -> int:
    delta = datetime.now(UTC) - started_at
    return max(0, int(delta.total_seconds() * 1000))


def _status_from_error(err: McpToolError) -> McpStatus:
    if isinstance(err, McpToolTimeout):
        return "timed_out"
    if err.code == "denied":
        return "denied"
    if err.code == "rate_limited":
        return "rate_limited"
    return "failed"


