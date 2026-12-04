"""Layered runner/review config + zero-network preflight (`BR-1`, `RISK-2`, `INV-1`, `ADR-1`).

Precedence: CLI > <repo>/.ai-plugins.json > ~/.config/ai-plugins/config.json > Claude-only default.
"""
from __future__ import annotations

import copy
import json
import math
import os
import shlex
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, TextIO

KNOWN_RUNNERS = ("claude", "codex", "gemini", "opencode", "custom")
REVIEW_POLICIES = ("cross-vendor-if-available", "same-family-ok", "strict-cross-vendor")
ORCHESTRATION_TOOLS = ("auto", "native_swarm", "hivectl", "subagents", "fresh")
PRESETS = ("single-vendor", "claude-only")
ROLES = ("orchestrator", "manager", "planner", "builder", "reviewer", "explorer")
CONFIG_HINT = "run `hivectl config` to enable and configure runners"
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
        "orchestration_tool": "auto",
        "runners": {"claude": {"enabled": True, "default_model": "sonnet"}},
        "roles": {
            "orchestrator": role("opus", 1800), "manager": role("sonnet", 1800),
            "planner": role("sonnet", 1800), "builder": role("sonnet", 2400),
            "reviewer": role("sonnet", 1800), "explorer": role("haiku", 600),
        },
        "hive": {
            "default_timeout_sec": 1800, "stall_timeout_sec": 180,
            "wait_timeout_sec": {"claude": 300, "codex": 45, "default": 300}, "worktree_root": "",
            "role_max_turns": {"manager": 100},
            "capacity": {"ram_per_worker_gib": 1.5, "disk_per_worker_gib": 1.5, "override": None},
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


def _pos_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val) and val > 0


def _pos_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool) and val >= 1


def validate_config(cfg: Any) -> dict[str, Any]:
    if not isinstance(cfg, dict):
        raise ConfigError("config must be a JSON object")
    version = cfg.get("version")
    if isinstance(version, bool) or version != 1:
        raise ConfigError(f"unsupported config version: {version!r}")
    if cfg.get("review_policy") not in REVIEW_POLICIES:
        raise ConfigError(f"review_policy must be one of {', '.join(REVIEW_POLICIES)}")
    if cfg.get("orchestration_tool", "auto") not in ORCHESTRATION_TOOLS:
        raise ConfigError(f"orchestration_tool must be one of {', '.join(ORCHESTRATION_TOOLS)}")
    if cfg.get("default_runner") not in KNOWN_RUNNERS:
        raise ConfigError(f"default_runner must be one of {', '.join(KNOWN_RUNNERS)}")
    for key in ("runners", "roles", "hive"):
        if not isinstance(cfg.get(key), dict):
            raise ConfigError(f"{key} must be an object")
    for name, spec in cfg["runners"].items():
        if not isinstance(spec, dict):
            raise ConfigError(f"runners.{name} must be an object")
        if "enabled" in spec and not isinstance(spec["enabled"], bool):
            raise ConfigError(f"runners.{name}.enabled must be true or false")
    for name, spec in cfg["roles"].items():
        if not isinstance(spec, dict):
            raise ConfigError(f"roles.{name} must be an object")
        if "runner" in spec and spec["runner"] not in KNOWN_RUNNERS:
            raise ConfigError(f"roles.{name}.runner must be one of {', '.join(KNOWN_RUNNERS)}")
        if "timeout_sec" in spec and not _pos_number(spec["timeout_sec"]):
            raise ConfigError(f"roles.{name}.timeout_sec must be a positive number")
    sw = cfg["hive"]
    for key in ("default_timeout_sec", "stall_timeout_sec"):
        if key in sw and not _pos_number(sw[key]):
            raise ConfigError(f"hive.{key} must be a positive number")
    waits = sw.get("wait_timeout_sec", {})
    if not isinstance(waits, dict) or not all(_pos_number(v) for v in waits.values()):
        raise ConfigError("hive.wait_timeout_sec must map names to positive numbers")
    if "role_max_turns" in sw:
        rmt = sw["role_max_turns"]
        if not isinstance(rmt, dict):
            raise ConfigError("hive.role_max_turns must be an object")
        for rname, turns in rmt.items():
            if rname not in ROLES:
                raise ConfigError(f"hive.role_max_turns.{rname} must be one of {', '.join(ROLES)}")
            if not _pos_int(turns):
                raise ConfigError(f"hive.role_max_turns.{rname} must be a positive integer")
    if "capacity" in sw:
        cap = sw["capacity"]
        if not isinstance(cap, dict):
            raise ConfigError("hive.capacity must be an object")
        unknown = set(cap) - {"ram_per_worker_gib", "disk_per_worker_gib", "override"}
        if unknown:
            raise ConfigError(f"hive.capacity has unknown keys: {', '.join(sorted(unknown))}")
        for k in ("ram_per_worker_gib", "disk_per_worker_gib"):
            if k in cap and not _pos_number(cap[k]):
                raise ConfigError(f"hive.capacity.{k} must be a finite positive number")
        if "override" in cap and cap["override"] is not None and not _pos_int(cap["override"]):
            raise ConfigError("hive.capacity.override must be null or a positive integer")
    return cfg


def apply_preset(cfg: Mapping[str, Any], preset: str) -> dict[str, Any]:
    """Apply a named config preset without mutating `cfg` (`BR-8`, `INV-9`)."""
    if preset not in PRESETS:
        raise ConfigError(f"unknown preset {preset!r} (known: {', '.join(PRESETS)})")
    out = copy.deepcopy(dict(cfg))
    validate_config(out)
    out["review_policy"] = "same-family-ok"
    if preset == "claude-only":
        out["default_runner"] = "claude"
        if "claude" not in out["runners"]:
            out["runners"]["claude"] = copy.deepcopy(default_config()["runners"]["claude"])
    default_runner = out["default_runner"]
    runners = out["runners"]
    runners.setdefault(default_runner, {})["enabled"] = True
    for name, spec in runners.items():
        if name != default_runner:
            spec["enabled"] = False
    return validate_config(out)


def _normalize_layer(data: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize legacy `"swarmctl"` section to `"hive"` per layer before merging."""
    out = copy.deepcopy(dict(data))
    if "swarmctl" not in out:
        return out
    legacy = out.pop("swarmctl")
    if not isinstance(legacy, Mapping):
        raise ConfigError("swarmctl must be an object")
    if "hive" in out:
        if not isinstance(out["hive"], Mapping):
            raise ConfigError("hive must be an object")
        merged = copy.deepcopy(dict(legacy))
        _deep_merge(merged, out["hive"])
        out["hive"] = merged
    else:
        out["hive"] = dict(legacy)
    return out


def _env_first(*names: str, default: str = "") -> str:
    for name in names:
        val = os.environ.get(name)
        if val:
            return val
    return default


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
    layers = [(str(user_config_path(home)), _read_layer(user_config_path(home))),
              (str(Path(repo) / ".ai-plugins.json"), _read_layer(Path(repo) / ".ai-plugins.json"))]
    if cli:
        layers.append(("<cli>", dict(cli)))
    for label, raw_data in layers:
        try:
            data = _normalize_layer(raw_data)
            _deep_merge(cfg, data)
            validate_config(cfg)
        except ConfigError as exc:
            raise ConfigError(f"{label}: {exc}") from exc
    return cfg


def save_user_config(cfg: Mapping[str, Any], *, home: Optional[Any] = None) -> Path:
    cfg = dict(cfg)
    validate_config(cfg)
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
        parts = shlex.split(_env_first("HIVE_CUSTOM_CMD", "SWARMCTL_CUSTOM_CMD"))
        return parts[0] if parts else ""
    return _RUNNER_BINARY[runner]


def preflight_runner(
    runner: str, cfg: Mapping[str, Any], *, which: Callable[[str], Optional[str]] = shutil.which,
    home: Optional[Any] = None, clock: Callable[[], float] = time.monotonic,
) -> None:
    """Local-only check (no subprocess, no network); raises PreflightError with a `hivectl config` hint."""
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


@dataclass(frozen=True)
class ReviewSeat:
    runner: str
    model: str
    same_family_fallback: bool


def _model_for(cfg: Mapping[str, Any], role: str, runner: str) -> str:
    spec = (cfg.get("roles") or {}).get(role) or {}
    if spec.get("runner") == runner and spec.get("model"):
        return str(spec["model"])
    return str((cfg.get("runners", {}).get(runner) or {}).get("default_model") or "")


def resolve_review_seat(
    cfg: Mapping[str, Any], role: str, builder_runner: str, *,
    which: Callable[[str], Optional[str]] = shutil.which, home: Optional[Any] = None,
) -> ReviewSeat:
    policy = cfg.get("review_policy")
    if policy not in REVIEW_POLICIES:
        raise ConfigError(f"review_policy must be one of {', '.join(REVIEW_POLICIES)}")
    if builder_runner not in KNOWN_RUNNERS:
        raise ConfigError(f"unknown builder_runner {builder_runner!r} (known: {', '.join(KNOWN_RUNNERS)})")
    if role not in ROLES:
        raise ConfigError(f"unknown role {role!r} (known: {', '.join(ROLES)})")
    if policy == "same-family-ok":
        runner = ((cfg.get("roles") or {}).get(role) or {}).get("runner") or builder_runner
        preflight_runner(runner, cfg, which=which, home=home)
        return ReviewSeat(runner, _model_for(cfg, role, runner), False)
    for runner in KNOWN_RUNNERS:
        if runner == builder_runner:
            continue
        try:
            preflight_runner(runner, cfg, which=which, home=home)
        except PreflightError:
            continue
        return ReviewSeat(runner, _model_for(cfg, role, runner), False)
    if policy == "strict-cross-vendor":
        raise RuntimeError(f"strict-cross-vendor: no enabled runner other than {builder_runner!r} passed preflight; {CONFIG_HINT}")
    preflight_runner(builder_runner, cfg, which=which, home=home)
    return ReviewSeat(builder_runner, _model_for(cfg, role, builder_runner), True)


def _ask(stdin: TextIO, stdout: TextIO, prompt: str, default: str) -> str:
    stdout.write(f"{prompt} [{default}]: ")
    stdout.flush()
    line = stdin.readline()
    return line.strip() or default


def run_interactive_setup(
    stdin: TextIO, stdout: TextIO, *, which: Callable[[str], Optional[str]] = shutil.which,
    home: Optional[Any] = None,
) -> dict[str, Any]:
    """Prompt for extra runners and review policy; non-destructive (existing user config is the base)."""
    cfg = default_config()
    existing = user_config_path(home)
    if existing.exists():
        try:
            cfg = validate_config(_deep_merge(cfg, _normalize_layer(_read_layer(existing))))
        except ConfigError as exc:
            cfg = default_config()
            stdout.write(f"warning: ignoring invalid existing config ({exc})\n")
    stdout.write("hivectl config: Claude is always enabled.\n")
    for runner in KNOWN_RUNNERS[1:]:
        was = bool((cfg["runners"].get(runner) or {}).get("enabled"))
        answer = _ask(stdin, stdout, f"Enable {runner}? (y/n)", "y" if was else "n").lower()
        cfg["runners"].setdefault(runner, {})["enabled"] = answer.startswith("y")
        if answer.startswith("y"):
            try:
                preflight_runner(runner, cfg, which=which, home=home)
            except PreflightError as exc:
                stdout.write(f"warning: {exc}\n")
        elif not was:
            cfg["runners"].pop(runner)
    policy = _ask(stdin, stdout, f"Review policy ({'|'.join(REVIEW_POLICIES)})", cfg["review_policy"])
    if policy not in REVIEW_POLICIES:
        stdout.write(f"warning: unknown policy {policy!r}; using {cfg['review_policy']}\n")
    else:
        cfg["review_policy"] = policy
    path = save_user_config(cfg, home=home)
    stdout.write(f"saved {path}\n")
    return cfg
