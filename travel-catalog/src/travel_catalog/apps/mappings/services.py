"""Mappings services — internal-only lookups.

These services are NEVER reached directly by MCP tools. Tools call the
hotel/destination services, which in turn use mappings to resolve provider
ids if needed.
"""

from __future__ import annotations

from .models import ProviderMapping


def find_catalog_ref(
    provider: str, provider_entity_id: str, target_kind: str
) -> str | None:
    row = ProviderMapping.objects.filter(
        provider=provider,
        provider_entity_id=provider_entity_id,
        target_kind=target_kind,
        is_active=True,
    ).first()
    return row.target_catalog_ref if row else None
