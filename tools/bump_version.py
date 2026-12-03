#!/usr/bin/env python3
"""Bump and verify semantic versions across plugin manifests and marketplace.json."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

SEMVER_RE = re.compile(r"\A(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\Z")


def parse_semver(raw: Any) -> tuple[int, int, int]:
    if not isinstance(raw, str):
        raise ValueError(f"version must be a string, got {type(raw).__name__}")
    m = SEMVER_RE.fullmatch(raw.strip())
    if not m:
        raise ValueError(f"invalid semver (expected X.Y.Z): {raw!r}")
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def compute_next_version(current: str, spec: str) -> str:
    maj, min_, pat = parse_semver(current)
    if spec == "patch":
        return f"{maj}.{min_}.{pat + 1}"
    if spec == "minor":
        return f"{maj}.{min_ + 1}.0"
    if spec == "major":
        return f"{maj + 1}.0.0"
    parse_semver(spec)
    return spec


def plugin_manifest_paths(root: Path, plugin: str) -> list[Path]:
    pdir = root / "plugins" / plugin
    out: list[Path] = []
    for rel in (".claude-plugin/plugin.json", "plugin.json"):
        cand = pdir / rel
        if cand.is_file():
            out.append(cand)
    return out


def _read_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} must be a JSON object")
    return data


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _insert_version_after_source(entry: dict[str, Any], new_version: str) -> dict[str, Any]:
    if "version" in entry:
        entry["version"] = new_version
        return entry
    rebuilt: dict[str, Any] = {}
    placed = False
    for k, v in entry.items():
        rebuilt[k] = v
        if k == "name":
            rebuilt["version"] = new_version
            placed = True
    if not placed:
        rebuilt["version"] = new_version
    return rebuilt


def bump_plugin(root: Path, plugin: str, spec: str) -> tuple[str, str, list[Path]]:
    manifests = plugin_manifest_paths(root, plugin)
    if not manifests:
        raise FileNotFoundError(f"No plugin.json manifests found for plugin {plugin!r} under {root / 'plugins' / plugin}")
    versions = set()
    parsed_manifests: list[tuple[Path, dict[str, Any]]] = []
    for mp in manifests:
        d = _read_json(mp)
        if "version" in d:
            parse_semver(d["version"])
            versions.add(str(d["version"]))
        parsed_manifests.append((mp, d))
    if not versions:
        raise ValueError(f"Plugin {plugin!r} has no existing 'version' field in {[str(p) for p in manifests]}")
    if len(versions) > 1:
        raise ValueError(f"Plugin {plugin!r} has mismatched manifest versions: {sorted(versions)}")
    current = next(iter(versions))
    new_ver = compute_next_version(current, spec)

    updated: list[Path] = []
    for mp, d in parsed_manifests:
        d["version"] = new_ver
        _write_json(mp, d)
        updated.append(mp)

    mkt_path = root / ".claude-plugin" / "marketplace.json"
    if mkt_path.is_file():
        mkt = _read_json(mkt_path)
        plugins_list = mkt.get("plugins")
        if isinstance(plugins_list, list):
            changed_mkt = False
            for idx, entry in enumerate(plugins_list):
                if isinstance(entry, dict) and entry.get("name") == plugin:
                    plugins_list[idx] = _insert_version_after_source(entry, new_ver)
                    changed_mkt = True
            if changed_mkt:
                _write_json(mkt_path, mkt)
                updated.append(mkt_path)
    return (current, new_ver, updated)


def check_manifest_parity(root: Path) -> list[str]:
    errors: list[str] = []
    mkt_path = root / ".claude-plugin" / "marketplace.json"
    if not mkt_path.is_file():
        return [f"missing marketplace manifest: {mkt_path}"]
    try:
        mkt = _read_json(mkt_path)
    except (OSError, ValueError) as exc:
        return [f"invalid {mkt_path}: {exc}"]

    for entry in mkt.get("plugins") or ():
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "")
        manifests = plugin_manifest_paths(root, name)
        seen: dict[str, str] = {}
        if "version" in entry:
            try:
                parse_semver(entry["version"])
                seen[".claude-plugin/marketplace.json"] = str(entry["version"])
            except ValueError as exc:
                errors.append(f"marketplace entry {name!r}: {exc}")
        for mp in manifests:
            rel = str(mp.relative_to(root))
            try:
                d = _read_json(mp)
            except (OSError, ValueError) as exc:
                errors.append(f"invalid {rel}: {exc}")
                continue
            if "version" in d:
                try:
                    parse_semver(d["version"])
                    seen[rel] = str(d["version"])
                except ValueError as exc:
                    errors.append(f"{rel}: {exc}")
            elif seen:
                errors.append(f"{rel}: missing 'version' (expected {next(iter(seen.values()))!r})")
        if seen and "version" not in entry:
            errors.append(f".claude-plugin/marketplace.json entry {name!r}: missing 'version' (expected {next(iter(seen.values()))!r})")
        if len(set(seen.values())) > 1:
            detail = ", ".join(f"{k}={v}" for k, v in sorted(seen.items()))
            errors.append(f"version mismatch for plugin {name!r}: {detail}")
    return errors


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True)


def _base_plugin_version(root: Path, base: str, plugin: str) -> str | None:
    for rel in (f"plugins/{plugin}/.claude-plugin/plugin.json", f"plugins/{plugin}/plugin.json"):
        res = _git(root, "show", f"{base}:{rel}")
        if res.returncode == 0:
            try:
                data = json.loads(res.stdout)
                if isinstance(data, dict) and isinstance(data.get("version"), str):
                    parse_semver(data["version"])
                    return str(data["version"])
            except ValueError:
                return None
    return None


def _current_plugin_version(root: Path, plugin: str) -> str | None:
    for mp in plugin_manifest_paths(root, plugin):
        try:
            data = _read_json(mp)
            if isinstance(data.get("version"), str):
                parse_semver(data["version"])
                return str(data["version"])
        except (OSError, ValueError):
            continue
    return None


def check_changed_plugins_bumped(root: Path, base: str = "origin/main") -> list[str]:
    if _git(root, "rev-parse", "--verify", "--quiet", base).returncode != 0:
        return []
    changed_paths: set[str] = set()
    for diff_args in (
        ("diff", "--name-only", base, "--", "plugins/"),
        ("ls-files", "--others", "--exclude-standard", "--", "plugins/"),
    ):
        res = _git(root, *diff_args)
        if res.returncode == 0:
            changed_paths.update(ln.strip() for ln in res.stdout.splitlines() if ln.strip())

    changed_plugins = sorted({
        Path(p).parts[1]
        for p in changed_paths
        if len(Path(p).parts) >= 3 and Path(p).parts[0] == "plugins"
    })
    errors: list[str] = []
    for plugin in changed_plugins:
        if not (root / "plugins" / plugin).is_dir():
            continue  # plugin removed or renamed on disk
        base_ver = _base_plugin_version(root, base, plugin)
        if base_ver is None:
            continue  # brand-new plugin not present on base
        cur_ver = _current_plugin_version(root, plugin)
        if cur_ver is None:
            errors.append(f"plugin {plugin!r} changed vs {base} and has no valid version")
            continue
        if parse_semver(cur_ver) <= parse_semver(base_ver):
            errors.append(
                f"plugin {plugin!r} changed vs {base} without bumping version (still {cur_ver}); "
                f"run: python3 tools/bump_version.py {plugin} patch"
            )
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bump or verify plugin semantic versions.")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parents[1]), help="Repository root")
    parser.add_argument("--check", action="store_true", help="Verify manifest version parity")
    parser.add_argument("--check-changed", action="store_true", help="Verify changed plugins bumped version vs --base")
    parser.add_argument("--base", default="origin/main", help="Git ref for --check-changed (default: origin/main)")
    parser.add_argument("plugin", nargs="?", help="Plugin name under plugins/<name>")
    parser.add_argument("bump", nargs="?", choices=None, help="patch | minor | major | X.Y.Z")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()

    if args.check or args.check_changed:
        errs: list[str] = []
        if args.check:
            errs.extend(check_manifest_parity(root))
        if args.check_changed:
            errs.extend(check_changed_plugins_bumped(root, base=args.base))
        if errs:
            print("\n".join(errs), file=sys.stderr)
            return 1
        return 0

    if not args.plugin or not args.bump:
        parser.error("provide <plugin> <patch|minor|major|X.Y.Z>, or use --check / --check-changed")
    try:
        old_v, new_v, updated = bump_plugin(root, args.plugin, args.bump)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    rels = ", ".join(str(p.relative_to(root)) for p in updated)
    print(f"{args.plugin}: {old_v} -> {new_v} ({rels})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
