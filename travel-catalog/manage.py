#!/usr/bin/env python
"""Django management entrypoint."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def main() -> None:
    # Ensure the src/ layout is importable when invoked outside the venv.
    base_dir = Path(__file__).resolve().parent
    src_dir = base_dir / "src"
    if str(src_dir) not in sys.path:
        sys.path.insert(0, str(src_dir))

    os.environ.setdefault(
        "DJANGO_SETTINGS_MODULE", "travel_catalog.settings.dev"
    )
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are dependencies installed (`uv sync`)?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
