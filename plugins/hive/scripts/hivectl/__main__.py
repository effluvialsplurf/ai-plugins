"""Module entrypoint (`python3 -m hivectl`)."""
from __future__ import annotations

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
