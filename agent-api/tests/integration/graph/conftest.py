"""Graph-only integration tests — no Postgres / Redis dependency.

Overrides the parent ``_skip_when_no_infra`` autouse fixture from
``tests/integration/conftest.py`` so this subtree can run in CI without
standing up infra.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _skip_when_no_infra() -> None:
    """Re-bind the parent autouse fixture to a no-op for this subtree."""
    return
