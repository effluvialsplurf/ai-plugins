"""Portable minimalist swarm orchestration core (`swarmctl`)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .adapters import (
    ClaudeAdapter,
    TemplateAdapter,
    TurnRequest,
    TurnResult,
    format_prompt_delta,
    get_adapter,
)
from .store import SwarmStore, parse_mentions, validate_ident
from .worktree import WorkspaceManager


def _read_plugin_version(default: str = "0.3.0") -> str:
    manifest = Path(__file__).resolve().parents[2] / ".claude-plugin" / "plugin.json"
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("version"), str) and data["version"].strip():
            return data["version"].strip()
    except (OSError, ValueError):
        pass
    return default


__version__ = _read_plugin_version()
__all__ = [
    "__version__",
    "ClaudeAdapter",
    "SwarmStore",
    "TemplateAdapter",
    "TurnRequest",
    "TurnResult",
    "WorkspaceManager",
    "ensure_supervisor",
    "format_prompt_delta",
    "get_adapter",
    "parse_mentions",
    "run_supervisor_loop",
    "validate_ident",
]


def __getattr__(name: str) -> Any:
    if name in ("ensure_supervisor", "run_supervisor_loop"):
        from . import supervisor

        return getattr(supervisor, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
