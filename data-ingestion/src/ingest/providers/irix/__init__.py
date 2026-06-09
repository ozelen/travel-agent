"""IRIX provider adapter (TA-014).

IRIX-shaped types live ONLY in this package. The adapter surface is
:class:`IrixAdapter`, registered on import as ``"irix"``.
"""

from __future__ import annotations

from ingest.providers import register_provider
from ingest.providers.irix.adapter import IrixAdapter

_adapter = IrixAdapter()
register_provider(_adapter)

__all__ = ["IrixAdapter"]
