"""HTTP+JSON MCP dispatcher.

For TA-004 we ship a thin, transport-explicit dispatcher rather than pulling
in a Python MCP library; that lets contract tests focus on the schema-level
contract. The choice of FastMCP vs raw HTTP is tracked as an open question
on the work item.

Routes:
  GET  /mcp/                  → tool catalog (names + schema refs)
  POST /mcp/tools/<name>      → invoke a tool with a JSON body
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from django.http import HttpRequest, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from pydantic import ValidationError

from .schemas import CATALOG_SCHEMA, MCP_TOOL_CALL_SCHEMA
from .services import (
    TOOL_REGISTRY,
    ToolContext,
    ToolDenied,
    ToolError,
    tool_check_price_freshness,
    tool_create_quote_request,
    tool_find_flights_live,
    tool_find_hotels_local,
    tool_get_destination_details,
    tool_handoff_to_human_agent,
    tool_refine_search,
    tool_resolve_destination,
    tool_search_destination_live,
    tool_search_flights,
    tool_search_hotels,
    tool_shortlist_with_prices,
)

_TOOL_FNS = {
    "search_hotels": tool_search_hotels,
    "search_flights": tool_search_flights,
    "get_destination_details": tool_get_destination_details,
    "check_price_freshness": tool_check_price_freshness,
    "create_quote_request": tool_create_quote_request,
    "handoff_to_human_agent": tool_handoff_to_human_agent,
    "find_hotels_local": tool_find_hotels_local,
    "shortlist_with_prices": tool_shortlist_with_prices,
    "search_destination_live": tool_search_destination_live,
    "refine_search": tool_refine_search,
    # Real IRIX flights search — used by the demo flow's
    # ``find_flights_node`` instead of the synthetic stub.
    "find_flights_live": tool_find_flights_live,
    # Free-text destination → city natural_key + IATA. Replaces the
    # hardcoded resolution tables that used to silently default to
    # Istanbul / fake IATA codes for any city outside a handful.
    "resolve_destination": tool_resolve_destination,
}


@require_GET
def list_tools(_request: HttpRequest) -> JsonResponse:
    body = {
        "service": "travel-catalog",
        "mcp_tool_call_schema": MCP_TOOL_CALL_SCHEMA,
        "catalog_schema": CATALOG_SCHEMA,
        "tools": [
            {
                "name": f"catalog.{name}",
                "version": "v1",
                "args_schema_ref": meta["args_schema_ref"],
                "result_schema_ref": meta["result_schema_ref"],
            }
            for name, meta in TOOL_REGISTRY.items()
        ],
    }
    return JsonResponse(body)


@csrf_exempt
@require_POST
def invoke_tool(request: HttpRequest, tool_name: str) -> JsonResponse:
    # The discovery endpoint advertises tools as "catalog.<name>" (the full
    # MCP name); the dispatch registry is keyed by short name. Accept both
    # so clients can call by the name they discovered.
    if tool_name.startswith("catalog."):
        tool_name = tool_name[len("catalog.") :]
    if tool_name not in _TOOL_FNS:
        return JsonResponse(
            {
                "status": "failed",
                "error": {"code": "UNKNOWN_TOOL", "message": tool_name},
            },
            status=404,
        )

    try:
        body: dict[str, Any] = json.loads(request.body or b"{}")
    except json.JSONDecodeError as exc:
        return JsonResponse(
            {
                "status": "failed",
                "error": {"code": "BAD_JSON", "message": str(exc)},
            },
            status=400,
        )

    ctx = ToolContext.from_envelope(body)
    args = body.get("args", {})
    request_id = body.get("request_id") or f"req_{uuid.uuid4().hex}"

    fn = _TOOL_FNS[tool_name]
    try:
        # `search_hotels` and `search_flights` carry request_id through.
        if tool_name in {"search_hotels", "search_flights"}:
            out = fn(ctx, args, request_id=request_id)
        else:
            out = fn(ctx, args)
    except ToolDenied as denied:
        return JsonResponse(
            {
                "status": "denied",
                "audit_id": ctx.audit_id,
                "tool_call_id": ctx.tool_call_id,
                "error": {
                    "code": denied.decision.error_code or "AUTH_DENIED",
                    "message": denied.decision.reason,
                    "retriable": False,
                },
            },
            status=403,
        )
    except ToolError as err:
        return JsonResponse(
            {
                "status": "failed",
                "audit_id": ctx.audit_id,
                "tool_call_id": ctx.tool_call_id,
                "error": {
                    "code": err.code,
                    "message": err.message,
                    "retriable": err.retriable,
                },
            },
            status=400 if err.code == "NOT_FOUND" else 500,
        )
    except ValidationError as ve:
        # ``include_url=False`` keeps URLs out; ``include_context=False``
        # drops the raw ``ctx`` blobs (which can be non-JSON-serializable
        # exception objects), keeping the response JSON-safe.
        return JsonResponse(
            {
                "status": "failed",
                "audit_id": ctx.audit_id,
                "tool_call_id": ctx.tool_call_id,
                "error": {
                    "code": "VALIDATION",
                    "message": ve.errors(
                        include_url=False,
                        include_context=False,
                        include_input=False,
                    ),
                    "retriable": False,
                },
            },
            status=422,
        )

    payload = {
        "status": "succeeded",
        "audit_id": ctx.audit_id,
        "tool_call_id": ctx.tool_call_id,
        "result_schema_ref": TOOL_REGISTRY[tool_name]["result_schema_ref"],
        "result": out.model_dump(mode="json"),
    }
    return JsonResponse(payload)
