"""Minimal CLI entrypoint for jaios-core (M0.1)."""

from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint placeholder (implemented in workflow/CLI step)."""
    _ = argv
    return 0


if __name__ == "__main__":
    sys.exit(main())
