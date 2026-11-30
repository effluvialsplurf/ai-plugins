"""Layered runner/review config + zero-network preflight (`BR-1`, `RISK-2`, `INV-1`, `ADR-1`).

Precedence: CLI > <repo>/.ai-plugins.json > ~/.config/ai-plugins/config.json > Claude-only default.
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Mapping, Optional

KNOWN_RUNNERS = ("claude", "codex", "gemini", "opencode", "custom")
REVIEW_POLICIES = ("cross-vendor-if-available", "same-family-ok", "strict-cross-vendor")
ROLES = ("orchestrator", "planner", "builder", "reviewer", "explorer")
CONFIG_HINT = "run `swarmctl config` to enable and configure runners"
PREFLIGHT_BUDGET_SEC = 2.0
_RUNNER_BINARY = {"claude": "claude", "codex": "codex", "gemini": "gemini", "opencode": "opencode"}
_RUNNER_AUTH = {"codex": (".codex", "auth.json")}


class ConfigError(ValueError):
    """Malformed or invalid config file/value."""


class PreflightError(RuntimeError):
    def __init__(self, runner: str, reason: str, hint: str = CONFIG_HINT) -> None:
        self.runner, self.reason, self.hint = runner, reason, hint
        super().__init__(f"runner {runner!r} unavailable: {reason}; {hint}")


def default_config() -> dict[str, Any]:
    def role(model: str, timeout: int) -> dict[str, Any]:
        return {"runner": "claude", "model": model, "timeout_sec": timeout}

    return {
        "version": 1, "default_runner": "claude", "review_policy": "cross-vendor-if-available",
        "runners": {"claude": {"enabled": True, "default_model": "sonnet"}},
        "roles": {
            "orchestrator": role("opus", 1800), "planner": role("sonnet", 1800),
            "builder": role("sonnet", 2400), "reviewer": role("sonnet", 1800),
            "explorer": role("haiku", 600),
        },
        "swarmctl": {
            "default_timeout_sec": 1800, "stall_timeout_sec": 180,
            "wait_timeout_sec": {"claude": 300, "codex": 45, "default": 300}, "worktree_root": "",
        },
    }


def _home(home: Optional[Any]) -> Path:
    return Path(home) if home is not None else Path.home()


def user_config_path(home: Optional[Any] = None) -> Path:
    return _home(home) / ".config" / "ai-plugins" / "config.json"


def _deep_merge(base: dict[str, Any], over: Mapping[str, Any]) -> dict[str, Any]:
    for key, val in over.items():
        if isinstance(val, Mapping) and isinstance(base.get(key), dict):
            _deep_merge(base[key], val)
        else:
            base[key] = copy.deepcopy(val)
    return base


def validate_config(cfg: Any) -> dict[str, Any]:
    if not isinstance(cfg, dict):
        raise ConfigError("config must be a JSON object")
    if cfg.get("version") != 1:
        raise ConfigError(f"unsupported config version: {cfg.get('version')!r}")
    if cfg.get("review_policy") not in REVIEW_POLICIES:
        raise ConfigError(f"review_policy must be one of {', '.join(REVIEW_POLICIES)}")
    for key in ("runners", "roles", "swarmctl"):
        if not isinstance(cfg.get(key), dict):
            raise ConfigError(f"{key} must be an object")
    return cfg


def _read_layer(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise ConfigError(f"{path}: invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: config must be a JSON object")
    return data


def load_config(repo: Any, cli: Optional[Mapping[str, Any]] = None, *, home: Optional[Any] = None) -> dict[str, Any]:
    cfg = default_config()
    _deep_merge(cfg, _read_layer(user_config_path(home)))
    _deep_merge(cfg, _read_layer(Path(repo) / ".ai-plugins.json"))
    if cli:
        _deep_merge(cfg, cli)
    return validate_config(cfg)


def save_user_config(cfg: Mapping[str, Any], *, home: Optional[Any] = None) -> Path:
    validate_config(dict(cfg))
    path = user_config_path(home)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".config-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, indent=2, sort_keys=True)
            fh.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return path


def _binary(runner: str) -> str:
    if runner == "custom":
        parts = os.environ.get("SWARMCTL_CUSTOM_CMD", "").split()
        return parts[0] if parts else ""
    return _RUNNER_BINARY[runner]


def preflight_runner(
    runner: str, cfg: Mapping[str, Any], *, which: Callable[[str], Optional[str]] = shutil.which,
    home: Optional[Any] = None, clock: Callable[[], float] = time.monotonic,
) -> None:
    """Local-only check (no subprocess, no network); raises PreflightError with a `swarmctl config` hint."""
    start = clock()
    if runner not in KNOWN_RUNNERS:
        raise PreflightError(runner, f"unknown runner (known: {', '.join(KNOWN_RUNNERS)})")
    if not (cfg.get("runners", {}).get(runner) or {}).get("enabled"):
        raise PreflightError(runner, "not enabled in config")
    binary = _binary(runner)
    if not binary or not which(binary):
        raise PreflightError(runner, f"{binary or 'command'!r} not found on PATH")
    auth = _RUNNER_AUTH.get(runner)
    if auth and not _home(home).joinpath(*auth).is_file():
        raise PreflightError(runner, f"not authenticated (missing ~/{'/'.join(auth)})", f"log in to {runner}, or {CONFIG_HINT}")
    if clock() - start > PREFLIGHT_BUDGET_SEC:
        raise PreflightError(runner, f"preflight exceeded {PREFLIGHT_BUDGET_SEC}s")
