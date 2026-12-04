#!/usr/bin/env python3
"""lean-runbook: 5-stage workflow tracker & dual-protocol (Claude Code / Antigravity) hook gate.

Stages:
  1. spec      Compact EGM Spec (docs/specs/<slug>.md, <=300 lines)
  2. goldfish  2-Pass Parallel Goldfish Gate + human resolution [GATE OPENS HERE]
  3. plan      Single Compact Contract Plan (.loop/<slug>/plan.md, <=300 lines, <=3 commits)
  4. build     Python-orchestrated TDD build loop + 1-line quiet gate
  5. review    Fresh Adversarial Whole-Branch Diff Review + PR & finish

CLI subcommands:
  start <slug> [--epic <epic-slug>] [--force] [--cwd <repo>]
  status [--all | --epic <epic-slug>] [--cwd <repo>]
  done <stage> [--reason "..."] [--cwd <repo>]
  skip gate --reason "..." [--cwd <repo>]
  finish [--cwd <repo>]

Hook modes (payload JSON on stdin, decision JSON on stdout; unparseable input fails open):
  hook <session-start|pre-tool-use> [--harness auto|claude|antigravity]
  pre-commit   (exit 1 when staged code files meet a closed gate; fails closed)
"""
from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
import shlex
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, NamedTuple

STAGES = ("spec", "goldfish", "plan", "build", "review")
GATE_STAGES = {"spec", "goldfish"}
LINE_BUDGET = 300
LINE_GRACE = 20  # warn / force_ask above 320 lines

CODE_EXTENSIONS = {
    ".gd", ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs",
    ".rs", ".go", ".c", ".cc", ".cpp", ".cxx", ".h", ".hpp",
    ".cs", ".java", ".kt", ".swift", ".rb", ".php", ".lua",
    ".sh", ".bash", ".zsh", ".ps1", ".sql", ".zig", ".nim",
    ".tscn", ".tres", ".gdshader", ".glsl", ".wgsl", ".tf", ".hcl", ".ipynb",
}
CODE_BASENAMES = {"Makefile", "Dockerfile", "Jenkinsfile", "CMakeLists.txt"}


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def data_root() -> Path:
    env = os.environ.get("LEAN_RUNBOOK_DATA")
    if env:
        return Path(env)
    return Path.home() / ".cache" / "lean-runbook"


def repo_root_for(cwd: str | None) -> Path:
    base = Path(cwd or os.getcwd()).resolve()
    try:
        out = subprocess.check_output(
            ["git", "-C", str(base), "rev-parse", "--show-toplevel"],
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        if out:
            return Path(out).resolve()
    except Exception:
        pass
    return base


VALID_ORCHESTRATION_TOOLS = frozenset({"auto", "native_swarm", "hivectl", "subagents", "fresh"})
VALID_REVIEW_POLICIES = frozenset({"cross-vendor-if-available", "same-family-ok", "strict-cross-vendor"})


def repo_hash(repo: Path) -> str:
    return hashlib.sha256(str(repo).encode("utf-8")).hexdigest()[:16]


def active_gates_dir() -> Path:
    return data_root() / "active-gates"


def active_index_marker() -> Path:
    return data_root() / ".active-index-v1"


def state_path_for(repo: Path) -> Path:
    return data_root() / "repos" / repo_hash(repo) / "state.json"


def _unlink_ignore_missing(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def sync_active_gate(repo: Path, state: dict[str, Any] | None) -> None:
    gates_dir = active_gates_dir()
    gates_dir.mkdir(parents=True, exist_ok=True)
    sentinel = gates_dir / repo_hash(repo)
    if isinstance(state, dict) and bool(state.get("active", True)):
        sentinel.write_text("", encoding="utf-8")
    else:
        _unlink_ignore_missing(sentinel)


def ensure_active_index() -> None:
    marker = active_index_marker()
    if marker.is_file():
        return
    root = data_root()
    gates_dir = active_gates_dir()
    gates_dir.mkdir(parents=True, exist_ok=True)
    repos_dir = root / "repos"
    if repos_dir.is_dir():
        for state_file in repos_dir.glob("*/state.json"):
            try:
                st = json.loads(state_file.read_text(encoding="utf-8"))
            except Exception:
                continue
            if isinstance(st, dict) and bool(st.get("active", True)):
                (gates_dir / state_file.parent.name).write_text("", encoding="utf-8")
    fd, tmp = tempfile.mkstemp(dir=str(root), prefix=".active-index-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write("1\n")
        os.replace(tmp, marker)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def load_state(repo: Path) -> dict[str, Any] | None:
    p = state_path_for(repo)
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def save_state(repo: Path, state: dict[str, Any]) -> None:
    p = state_path_for(repo)
    p.parent.mkdir(parents=True, exist_ok=True)
    is_active = bool(state.get("active", True))
    if is_active:
        try:
            ensure_active_index()
            sync_active_gate(repo, state)
        except OSError:
            try:
                _unlink_ignore_missing(active_index_marker())
            except OSError:
                pass
            raise
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".state-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
            f.write("\n")
        os.replace(tmp, p)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    if not is_active:
        ensure_active_index()
        sync_active_gate(repo, state)


def current_stage(state: dict[str, Any]) -> tuple[int, str]:
    done = set(state.get("done", []))
    for idx, st in enumerate(STAGES, 1):
        if st not in done:
            return idx, st
    return len(STAGES), "done"


def gate_is_closed(state: dict[str, Any]) -> bool:
    if not state.get("active", True):
        return False
    if state.get("gate_open"):
        return False
    done = set(state.get("done", []))
    return "goldfish" not in done


def next_guidance(state: dict[str, Any]) -> str:
    _, st = current_stage(state)
    slug = state.get("slug", "<slug>")
    return {
        "spec": f"Write compact EGM spec at docs/specs/{slug}.md (<=300 lines), then mark spec done.",
        "goldfish": f"Run 2-pass parallel Goldfish review (fast `reviewer` + strong `reviewer`) on docs/specs/{slug}.md, resolve findings with user, then run `done goldfish` to open the code gate.",
        "plan": f"Draft single <=300-line contract plan at .loop/{slug}/plan.md (<=3 commits, read-only `planner`, no scratch dry-runs).",
        "build": f"Implement via a `builder` (see SKILL.md dispatch ladder) with a quiet test gate.",
        "review": f"Run fresh cross-family adversarial whole-branch diff review via a `reviewer` (different model family from the builder) + fix pass, then run `finish`.",
        "done": f"Feature {slug} is complete. Run `finish` to clear active state.",
    }.get(st, "")


def format_status(state: dict[str, Any]) -> str:
    idx, st = current_stage(state)
    gate = "CLOSED (no code edits)" if gate_is_closed(state) else "OPEN"
    epic_tag = f" [epic: {state['epic']}]" if state.get("epic") else ""
    lines = [
        f"lean-runbook: {state['slug']}{epic_tag} | Stage {idx}/{len(STAGES)} ({st}) | Gate: {gate}",
        f"Spec: docs/specs/{state['slug']}.md | Plan: .loop/{state['slug']}/plan.md",
        f"Done: {', '.join(state.get('done', [])) or 'none'}",
        f"Next: {next_guidance(state)}",
    ]
    if state.get("overrides"):
        lines.append(f"Overrides: {len(state['overrides'])} recorded")
    return "\n".join(lines)


def sanitize_slug(raw: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", raw.strip()).strip("-").lower()


def iter_active_states(epic_filter: str | None = None) -> list[dict[str, Any]]:
    repos_dir = data_root() / "repos"
    if not repos_dir.is_dir():
        return []
    found: list[dict[str, Any]] = []
    for p in sorted(repos_dir.glob("*/state.json")):
        try:
            st = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not st or not st.get("active"):
            continue
        if epic_filter and st.get("epic") != epic_filter:
            continue
        found.append(st)
    found.sort(key=lambda s: (s.get("epic") or "", s.get("slug") or "", s.get("repo") or ""))
    return found


# ---------------- CLI Commands ----------------

def cmd_start(args: list[str], cwd: str | None) -> int:
    force = False
    epic = ""
    pos: list[str] = []
    i = 0
    while i < len(args):
        if args[i] == "--force":
            force = True
            i += 1
        elif args[i] == "--epic" and i + 1 < len(args):
            epic = sanitize_slug(args[i + 1])
            i += 2
        elif args[i].startswith("--epic="):
            epic = sanitize_slug(args[i].split("=", 1)[1])
            i += 1
        elif args[i].startswith("--"):
            i += 1
        else:
            pos.append(args[i])
            i += 1
    if not pos:
        print("Usage: runbook.py start <slug> [--epic <epic-slug>] [--force]", file=sys.stderr)
        return 2
    slug = sanitize_slug(pos[0])
    repo = repo_root_for(cwd)
    existing = load_state(repo)
    if existing and existing.get("active") and not force:
        print(
            f"Feature '{existing['slug']}' is already active for {repo}. "
            f"Use `finish` first or pass `--force` to reset.",
            file=sys.stderr,
        )
        return 1
    overrides = existing.get("overrides", []) if existing else []
    state: dict[str, Any] = {
        "slug": slug,
        "repo": str(repo),
        "active": True,
        "gate_open": False,
        "done": [],
        "overrides": overrides,
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    if epic:
        state["epic"] = epic
    save_state(repo, state)
    print(format_status(state))
    return 0


def cmd_status(args: list[str], cwd: str | None) -> int:
    show_all = False
    epic_filter = ""
    i = 0
    while i < len(args):
        if args[i] == "--all":
            show_all = True
            i += 1
        elif args[i] == "--epic" and i + 1 < len(args):
            epic_filter = sanitize_slug(args[i + 1])
            show_all = True
            i += 2
        elif args[i].startswith("--epic="):
            epic_filter = sanitize_slug(args[i].split("=", 1)[1])
            show_all = True
            i += 1
        else:
            i += 1

    if show_all:
        states = iter_active_states(epic_filter or None)
        if not states:
            label = f" for epic '{epic_filter}'" if epic_filter else ""
            print(f"lean-runbook: no active slices{label}.")
            return 0
        header = f"lean-runbook active slices ({len(states)})"
        if epic_filter:
            header += f" [epic: {epic_filter}]"
        lines = [header]
        for st in states:
            idx, stage = current_stage(st)
            gate = "CLOSED" if gate_is_closed(st) else "OPEN"
            ep = f" [epic: {st['epic']}]" if st.get("epic") else ""
            lines.append(
                f"- {st['slug']}{ep} | Stage {idx}/{len(STAGES)} ({stage}) | Gate: {gate} | {st.get('repo', '?')}"
            )
        print("\n".join(lines))
        return 0

    repo = repo_root_for(cwd)
    state = load_state(repo)
    if not state or not state.get("active"):
        print("lean-runbook: no active feature in this repo.")
        return 0
    # Auto-detect spec file existence for Stage 1 convenience
    spec_file = repo / "docs" / "specs" / f"{state['slug']}.md"
    if spec_file.is_file() and "spec" not in state.get("done", []):
        state.setdefault("done", []).append("spec")
        state["updated_at"] = now_iso()
        save_state(repo, state)
    print(format_status(state))
    return 0


def cmd_done(args: list[str], cwd: str | None) -> int:
    reason = ""
    pos: list[str] = []
    i = 0
    while i < len(args):
        if args[i] == "--reason" and i + 1 < len(args):
            reason = args[i + 1]
            i += 2
        elif args[i].startswith("--reason="):
            reason = args[i].split("=", 1)[1]
            i += 1
        elif args[i].startswith("--"):
            i += 1
        else:
            pos.append(args[i])
            i += 1
    if not pos:
        print(f"Usage: runbook.py done <{'|'.join(STAGES)}> [--reason '...']", file=sys.stderr)
        return 2
    stage = pos[0].lower()
    if stage.isdigit() and 1 <= int(stage) <= len(STAGES):
        stage = STAGES[int(stage) - 1]
    if stage not in STAGES:
        print(f"Unknown stage '{stage}'. Choose from: {', '.join(STAGES)}", file=sys.stderr)
        return 2

    repo = repo_root_for(cwd)
    state = load_state(repo)
    if not state or not state.get("active"):
        print("No active feature. Run `runbook.py start <slug>` first.", file=sys.stderr)
        return 1

    done = state.setdefault("done", [])
    if stage not in done:
        done.append(stage)
    if stage == "goldfish":
        state["gate_open"] = True
        if "spec" not in done:
            done.insert(0, "spec")
    if reason:
        state.setdefault("overrides", []).append(
            {"action": f"done {stage}", "reason": reason, "at": now_iso()}
        )
    state["updated_at"] = now_iso()
    save_state(repo, state)
    print(format_status(state))
    return 0


def cmd_skip(args: list[str], cwd: str | None) -> int:
    reason = ""
    pos: list[str] = []
    i = 0
    while i < len(args):
        if args[i] == "--reason" and i + 1 < len(args):
            reason = args[i + 1]
            i += 2
        elif args[i].startswith("--reason="):
            reason = args[i].split("=", 1)[1]
            i += 1
        elif args[i].startswith("--"):
            i += 1
        else:
            pos.append(args[i])
            i += 1
    if not pos or pos[0].lower() != "gate":
        print("Usage: runbook.py skip gate --reason '...'", file=sys.stderr)
        return 2
    if not reason.strip():
        print("`skip gate` requires `--reason \"...\"`.", file=sys.stderr)
        return 2
    repo = repo_root_for(cwd)
    state = load_state(repo)
    if not state or not state.get("active"):
        print("No active feature.", file=sys.stderr)
        return 1
    state["gate_open"] = True
    state.setdefault("overrides", []).append(
        {"action": "skip gate", "reason": reason.strip(), "at": now_iso()}
    )
    state["updated_at"] = now_iso()
    save_state(repo, state)
    print(format_status(state))
    return 0


def cmd_finish(cwd: str | None) -> int:
    repo = repo_root_for(cwd)
    state = load_state(repo)
    if not state or not state.get("active"):
        print("lean-runbook: no active feature to finish.")
        return 0
    state["active"] = False
    state["finished_at"] = now_iso()
    state["updated_at"] = now_iso()
    save_state(repo, state)
    print(f"lean-runbook: finished '{state['slug']}'. Gate cleared.")
    return 0


# ---------------- Hook Handlers (pure decisions + protocol adapters) ----------------

def read_hook_stdin() -> dict[str, Any]:
    raw = sys.stdin.read().strip()
    if not raw:
        return {}
    return json.loads(raw)


def hook_repo_from_payload(payload: dict[str, Any]) -> Path:
    cwd = payload.get("cwd")
    if not cwd:
        ws = payload.get("workspacePaths") or []
        cwd = ws[0] if ws else os.getcwd()
    return repo_root_for(cwd)


def is_under(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except Exception:
        return False


def is_code_rel_path(rel: Path) -> bool:
    """Lexical check for repo-relative path (does not follow worktree symlinks)."""
    parts = rel.parts
    if not parts or parts[0] in {"docs", ".loop", ".agents", ".agent"}:
        return False
    if rel.name in CODE_BASENAMES:
        return True
    return rel.suffix.lower() in CODE_EXTENSIONS


def is_code_file(path: Path, repo: Path) -> bool:
    resolved = path.resolve()
    if not is_under(resolved, repo):
        return False
    rel = resolved.relative_to(repo.resolve())
    return is_code_rel_path(rel)


def is_budgeted_doc(path: Path, repo: Path) -> tuple[bool, str]:
    if not is_under(path, repo):
        return False, ""
    rel = str(path.resolve().relative_to(repo.resolve())).replace("\\", "/")
    if rel.startswith("docs/specs/") and rel.endswith(".md"):
        return True, "Compact EGM Spec"
    if rel.startswith(".loop/") and rel.endswith("/plan.md"):
        return True, "Contract Plan"
    return False, ""


class Decision(NamedTuple):
    kind: str  # allow | ask | deny
    reason: str = ""


ALLOW = Decision("allow")


def decide_write(state: dict[str, Any], path: Any, content: Any, is_edit: bool) -> Decision:
    repo = Path(state.get("repo", "."))
    target = repo / path  # an absolute path replaces repo
    if is_under(target, data_root()):
        return Decision("deny", "lean-runbook state directory is protected. Use the lean-runbook CLI.")
    if gate_is_closed(state) and is_code_file(target, repo):
        return Decision("deny", f"lean-runbook Spec Gate is CLOSED for '{state['slug']}': finish the Goldfish review, then `done goldfish` (or `skip gate --reason \"...\"`), before editing {target.name}.")
    budgeted, kind = is_budgeted_doc(target, repo)
    if not state.get("active") or not budgeted or not content:
        return ALLOW
    if is_edit:  # simulate the edits in order; an unreadable file raises and the hook fails open
        text = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""
        for old, new, every in content:
            if old is None:  # append mode (Antigravity write_file Append=True)
                text = text + str(new)
            else:
                text = text.replace(old, new, -1 if every else 1) if old else text or new
        count = len(text.splitlines())
    else:
        count = len(str(content).splitlines())
    if count > LINE_BUDGET + LINE_GRACE:
        return Decision("ask", f"lean-runbook Token Guardrail: {kind} ({target.name}) is {count} lines (budget is <= {LINE_BUDGET}). Trim prose into tables, split the slice, or approve override.")
    return ALLOW


STATE_DIR = ".cache/lean-runbook"
STATE_GLOB_RE = re.compile(r"\.cache/[^\s;|&]*lean-runboo[k*?\[\]]")
STATE_CD_RE = re.compile(r"\bcd\b[^\n;|&]*\.cache\b[^\n]*\blean-runboo[k*?\[\]]")
EVASION_RE = re.compile(r"[\"'\\{}]")  # defeats quote/brace evasion such as lean-"runbook"
_HEREDOC_RE = re.compile(r"(?<!<)<<(-?)[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_.-]*)\2")
_SHELL_HEREDOC_RE = re.compile(r"(?:^|[;&|(\s])(?:[^\s;&|(]*/)?(?:sh|bash|zsh|dash|ksh|eval)\b")
_REDIR_RE = re.compile(r"^\d*(?:>>?|<<?|&>|<>)(.*)$")
_RUNBOOK_CMD_RE = re.compile(r"(?:.*/)?(?:lean-runbook|runbook\.py)$")
_INTERP_CMD_RE = re.compile(r"(?:.*/)?(?:python3?|sh|bash)$")
_SHELL_CMD_RE = re.compile(r"(?:.*/)?(?:sh|bash|zsh|dash|ksh)$")
_VALUE_FLAGS = frozenset({"--cwd", "--reason", "--epic"})


def _normalize_cmd_paths(plain: str) -> str:
    """Collapse //, /./, and seg/.. in path-like tokens so path tricks cannot evade state-dir checks."""
    def norm_tok(m: re.Match[str]) -> str:
        tok = m.group(0)
        return posixpath.normpath(tok) if "/" in tok else tok
    return re.sub(r"[^\s;|&()<>#]+", norm_tok, plain)


def _strip_data_heredocs(script: str) -> str:
    """Drop heredoc bodies for non-shell commands (e.g. cat/python3 writing specs) so doc text isn't parsed as CLI args."""
    out: list[str] = []
    lines = script.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        m = _HEREDOC_RE.search(line)
        if m and not _SHELL_HEREDOC_RE.search(line[: m.start()]):
            strip_tabs, delim = bool(m.group(1)), m.group(3)
            while i < len(lines):
                cand = lines[i].lstrip("\t") if strip_tabs else lines[i]
                i += 1
                if cand == delim:
                    break
    return "\n".join(out)


def _split_shell_segments(script: str) -> list[str]:
    """Split a shell script into simple command segments, also extracting `$(...)` and backtick substitutions."""
    segs: list[str] = []
    buf: list[str] = []
    n, i = len(script), 0
    in_sq = in_dq = False

    def flush() -> None:
        s = "".join(buf).strip()
        buf.clear()
        if s:
            segs.append(s)

    while i < n:
        ch = script[i]
        if in_sq:
            buf.append(ch)
            if ch == "'":
                in_sq = False
            i += 1
        elif in_dq:
            if ch == "\\" and i + 1 < n:
                buf.append(ch)
                buf.append(script[i + 1])
                i += 2
            elif ch == '"':
                buf.append(ch)
                in_dq = False
                i += 1
            elif ch == "$" and i + 1 < n and script[i + 1] == "(":
                depth, j = 1, i + 2
                while j < n and depth > 0:
                    if script[j] == "(":
                        depth += 1
                    elif script[j] == ")":
                        depth -= 1
                    j += 1
                inner = script[i + 2 : j - 1] if depth == 0 else script[i + 2 :]
                segs.extend(_split_shell_segments(inner))
                buf.append(script[i:j])
                i = j
            elif ch == "`":
                j = script.find("`", i + 1)
                inner = script[i + 1 : j] if j != -1 else script[i + 1 :]
                segs.extend(_split_shell_segments(inner))
                end = j + 1 if j != -1 else n
                buf.append(script[i:end])
                i = end
            else:
                buf.append(ch)
                i += 1
        else:
            if ch == "\\" and i + 1 < n:
                buf.append(ch)
                buf.append(script[i + 1])
                i += 2
            elif ch == "'":
                in_sq = True
                buf.append(ch)
                i += 1
            elif ch == '"':
                in_dq = True
                buf.append(ch)
                i += 1
            elif ch == "#" and (not buf or buf[-1].isspace()):
                flush()
                nl = script.find("\n", i)
                i = n if nl == -1 else nl + 1
            elif ch in ";|&\n()":
                flush()
                i += 1
            elif ch == "$" and i + 1 < n and script[i + 1] == "(":
                flush()
                i += 2
            elif ch == "`":
                flush()
                i += 1
            else:
                buf.append(ch)
                i += 1
    flush()
    return segs


def _strip_redirections(words: list[str]) -> list[str]:
    cleaned: list[str] = []
    i = 0
    while i < len(words):
        m = _REDIR_RE.match(words[i])
        if m:
            if not m.group(1) and i + 1 < len(words):
                i += 2
            else:
                i += 1
            continue
        cleaned.append(words[i])
        i += 1
    return cleaned


def _extract_runbook_invocations(script: str, depth: int = 0) -> list[list[str]]:
    """Return the argument list for every actual `lean-runbook` / `runbook.py` / `python -m runbook` invocation."""
    if depth > 4:
        return []
    joined = script.replace("\\\n", "")
    stripped = _strip_data_heredocs(joined)
    invocations: list[list[str]] = []
    for seg in _split_shell_segments(stripped):
        try:
            words = shlex.split(seg, comments=True)
        except ValueError:
            words = EVASION_RE.sub("", seg).split()
        words = _strip_redirections(words)
        while words and re.fullmatch(r"\w+=.*", words[0]):
            words.pop(0)
        # Peel common shell wrappers (`command`, `exec`, `env`, `nohup`, `time`, `timeout N`)
        while words:
            head = words[0].replace("{", "").replace("}", "")
            if head in ("command", "exec", "nohup", "time", "env"):
                words.pop(0)
                while words and (words[0].startswith("-") or re.fullmatch(r"\w+=.*", words[0])):
                    words.pop(0)
            elif head == "timeout" and len(words) >= 2:
                words.pop(0)
                while words and words[0].startswith("-"):
                    if words[0] in ("-k", "-s", "--kill-after", "--signal") and len(words) >= 2:
                        words.pop(0)
                    words.pop(0)
                if words:
                    words.pop(0)  # duration
            else:
                break
        if not words:
            continue
        cmd0 = words[0].replace("{", "").replace("}", "")
        if cmd0 == "eval" and len(words) > 1:
            invocations.extend(_extract_runbook_invocations(" ".join(words[1:]), depth + 1))
            continue
        if _SHELL_CMD_RE.fullmatch(cmd0):
            # Inspect `sh -c "..."` / `bash -lc "..."`
            for idx in range(1, len(words) - 1):
                if re.fullmatch(r"-[a-zA-Z]*c[a-zA-Z]*", words[idx]):
                    invocations.extend(_extract_runbook_invocations(words[idx + 1], depth + 1))
                    break
        if _RUNBOOK_CMD_RE.fullmatch(cmd0):
            invocations.append(words[1:])
        elif _INTERP_CMD_RE.fullmatch(cmd0) and len(words) >= 2:
            if len(words) >= 3 and words[1] == "-m" and words[2].replace("{", "").replace("}", "") == "runbook":
                invocations.append(words[3:])
            elif _RUNBOOK_CMD_RE.fullmatch(words[1].replace("{", "").replace("}", "")):
                invocations.append(words[2:])
    return invocations


def _extract_args_cwd(args: list[str]) -> str | None:
    for idx, tok in enumerate(args):
        if tok == "--cwd" and idx + 1 < len(args):
            return args[idx + 1]
        if tok.startswith("--cwd="):
            return tok.split("=", 1)[1]
    return None


def _is_override_invocation(args: list[str], gate_closed: bool) -> bool:
    pos: list[str] = []
    flags: set[str] = set()
    i = 0
    while i < len(args):
        tok = args[i]
        if tok in _VALUE_FLAGS:
            i += 2
            continue
        if any(tok.startswith(f + "=") for f in _VALUE_FLAGS):
            i += 1
            continue
        if tok.startswith("--"):
            flags.add(tok.lower())
            i += 1
            continue
        pos.append(tok)
        i += 1
    if not pos:
        return False
    sub = pos[0].lower()
    rest = [p.lower() for p in pos[1:]]
    if sub == "done" and any(p == "goldfish" or re.fullmatch(r"0*2", p) for p in rest):
        return True
    if sub == "skip" and "gate" in rest:
        return True
    if sub == "start" and "--force" in flags:
        return True
    if sub == "finish" and gate_closed:
        return True
    return False


def _state_for_path(target_path: Path, fallback: dict[str, Any]) -> dict[str, Any]:
    """Resolve the git repo owning target_path so cross-repo writes respect that repo's gate."""
    anc = target_path if target_path.is_dir() else target_path.parent
    while not anc.exists() and anc.parent != anc:
        anc = anc.parent
    if not anc.exists():
        return fallback
    target_repo = repo_root_for(str(anc))
    if str(target_repo) == str(fallback.get("repo", "")):
        return fallback
    st = load_state(target_repo)
    if isinstance(st, dict) and st.get("active"):
        return st
    return fallback


def is_cli_call(cmd: str) -> bool:
    """True when the whole command is one plain runbook CLI call: no separator, redirect, substitution, escape or comment."""
    if re.search(r"[;&|\n`()<>#\\]", cmd):
        return False
    try:
        words = shlex.split(cmd)
    except ValueError:
        return False
    while words and re.fullmatch(r"\w+=.*", words[0]):
        words.pop(0)  # leading env assignments
    if words and re.fullmatch(r"(.*/)?(python3?|sh|bash)", words[0]):
        words.pop(0)
        if len(words) >= 2 and words[0] == "-m" and words[1] == "runbook":
            return True
    return bool(words and re.fullmatch(r"(.*/)?(lean-runbook|runbook\.py)", words[0]))


def decide_cmd(state: dict[str, Any], cmd: str) -> Decision:
    plain = EVASION_RE.sub("", cmd.replace("\\\n", ""))  # join line continuations, as the shell does
    normed = _normalize_cmd_paths(plain)
    dr = str(data_root())
    hits_state = (
        any(m in plain or m in normed for m in (dr, STATE_DIR, "$LEAN_RUNBOOK_DATA"))
        or bool(STATE_GLOB_RE.search(normed) or STATE_CD_RE.search(normed))
    )
    if hits_state and not is_cli_call(cmd):
        return Decision("deny", "Direct access to the lean-runbook state directory is blocked. Use the lean-runbook CLI.")
    for inv_args in _extract_runbook_invocations(cmd):
        active_state = state if state.get("active") else None
        cmd_cwd = _extract_args_cwd(inv_args)
        if cmd_cwd:
            target_st = load_state(repo_root_for(cmd_cwd))
            if isinstance(target_st, dict) and target_st.get("active"):
                active_state = target_st
        if active_state and _is_override_invocation(inv_args, gate_is_closed(active_state)):
            return Decision("ask", f"lean-runbook: opening, bypassing, resetting or abandoning the spec gate for '{active_state['slug']}' needs explicit user approval.")
    return ALLOW


def load_ai_plugins_prefs(repo: Path) -> dict[str, str]:
    allow = {
        "orchestration_tool": VALID_ORCHESTRATION_TOOLS,
        "review_policy": VALID_REVIEW_POLICIES,
    }
    prefs: dict[str, str] = {}
    for cfg_path in (Path.home() / ".config" / "ai-plugins" / "config.json", repo / ".ai-plugins.json"):
        if not cfg_path.is_file():
            continue
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(data, dict):
            for key, valid_values in allow.items():
                val = data.get(key)
                if isinstance(val, str) and val.strip() in valid_values:
                    prefs[key] = val.strip()
    return prefs


def format_session_start(
    state: dict[str, Any],
    script_paths: dict[str, str],
    prefs: dict[str, str] | None = None,
) -> str:
    scripts = " ".join(f"{k}={v}" for k, v in script_paths.items())
    pref_parts = [f"{k}={prefs[k]}" for k in ("orchestration_tool", "review_policy") if prefs and prefs.get(k)]
    pref_suffix = f" | Prefs: {' '.join(pref_parts)}" if pref_parts else ""
    if not state.get("active"):
        return f"lean-runbook scripts (fallback if shims not on PATH): {scripts}{pref_suffix}"
    idx, st = current_stage(state)
    epic_tag = f" [epic: {state['epic']}]" if state.get("epic") else ""
    return (f"lean-runbook active: {state['slug']}{epic_tag} | Stage {idx}/{len(STAGES)} ({st}) | Gate: {'CLOSED' if gate_is_closed(state) else 'OPEN'} "
            f"| Next: {next_guidance(state)} | Scripts: {scripts}{pref_suffix}")


def tool_action(harness: str, payload: dict[str, Any]) -> tuple[str, Any, Any, bool]:
    if harness == "claude":
        name, a = payload.get("tool_name"), payload.get("tool_input") or {}
        if name == "Bash":
            return "cmd", str(a.get("command") or ""), None, False
        path = a.get("file_path") or a.get("notebook_path") or ""
        if name in ("Edit", "MultiEdit"):
            return "write", path, [(e.get("old_string", ""), e.get("new_string", ""), e.get("replace_all")) for e in a.get("edits") or [a]], True
        return "write", path, a.get("content"), False
    tc = payload.get("toolCall") or {}
    a = tc.get("args") or {}
    if tc.get("name") == "run_command":
        return "cmd", str(a.get("CommandLine") or a.get("command") or ""), None, False
    path = a.get("Path") or a.get("TargetFile") or a.get("path") or a.get("file_path") or ""
    if "Target" in a or "Replacement" in a:
        # Antigravity 2.0 edit_file replaces EVERY occurrence of Target in the file
        return "write", path, [(a.get("Target", ""), a.get("Replacement", ""), True)], True
    if "TargetContent" in a or "ReplacementChunks" in a:
        return "write", path, [(c.get("TargetContent", ""), c.get("ReplacementContent", ""), c.get("AllowMultiple")) for c in a.get("ReplacementChunks") or [a]], True
    body = a.get("Content") or a.get("CodeContent")
    if a.get("Append") and body is not None:
        return "write", path, [(None, str(body), False)], True
    return "write", path, body, False


def hook_main(event: str, harness: str) -> int:
    try:
        if event != "session-start" or (data_root() / "repos").is_dir():
            try:
                ensure_active_index()
            except OSError:
                pass
        payload = read_hook_stdin()
        if harness == "auto":  # protocol is chosen by payload keys
            harness = "claude" if {"tool_input", "hook_event_name"} & payload.keys() else "antigravity" if {"toolCall", "workspacePaths"} & payload.keys() else "unknown"
        repo = hook_repo_from_payload(payload)
        state = load_state(repo)
        if not isinstance(state, dict) or not state.get("active"):
            state = {"active": False, "repo": str(repo)}  # inactive: only the state-dir protection applies
        prefs = load_ai_plugins_prefs(repo) if event == "session-start" else {}
        if harness == "unknown" or (event == "session-start" and not state["active"] and harness != "claude" and not prefs):
            print(json.dumps({"decision": "allow"} if harness == "antigravity" and event == "pre-tool-use" else {}))
        elif event == "session-start":
            here = Path(__file__).resolve()
            msg = format_session_start(state, {"runbook.py": str(here), "design_check.py": str(here.parents[2] / "lean-design/scripts/design_check.py")}, prefs=prefs)
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": msg}} if harness == "claude"
                             else {"injectSteps": [{"systemMessage": {"systemMessage": msg}}]}))
        else:
            kind, target, content, is_edit = tool_action(harness, payload)
            if kind == "cmd":
                d = decide_cmd(state, target)
            elif target:
                tpath = Path(state["repo"]) / target
                eff_state = _state_for_path(tpath, state)
                d = decide_write(eff_state, target, content, is_edit)
            else:
                d = ALLOW
            print(json.dumps(({} if d.kind == "allow" else {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": d.kind, "permissionDecisionReason": d.reason}})
                             if harness == "claude" else {"decision": "force_ask" if d.kind == "ask" else d.kind, **({"reason": d.reason} if d.reason else {})}))
    except Exception:
        print(json.dumps({"decision": "allow"} if harness == "antigravity" and event == "pre-tool-use" else {}))
    return 0


def cmd_pre_commit(cwd: str | None) -> int:
    """Fail closed: block when staged code meets a closed gate, or when staged files cannot be read."""
    try:
        repo = repo_root_for(cwd)
        raw = subprocess.check_output(["git", "-C", str(repo), "diff", "--cached", "--name-only", "-z"], stderr=subprocess.DEVNULL)
        try:
            state = json.loads(state_path_for(repo).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return 0  # truly no state; anything else (corrupt, unreadable) falls through to block
        if not isinstance(state, dict):
            raise ValueError("state must be a JSON object")
        names = [b.decode("utf-8", errors="surrogateescape") for b in raw.split(b"\0") if b]
        code = [f for f in names if is_code_rel_path(Path(f))]
        if not code or not state.get("active") or not gate_is_closed(state):
            return 0
        print(f"lean-runbook: Spec Gate is CLOSED for '{state['slug']}'; staged code files: {', '.join(code)}", file=sys.stderr)
    except Exception as e:
        print(f"lean-runbook: pre-commit could not verify staged files ({e}); blocking.", file=sys.stderr)
    return 1


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 0
    # Extract optional --cwd <path>
    cwd = None
    cleaned: list[str] = []
    i = 0
    while i < len(argv):
        if argv[i] == "--cwd" and i + 1 < len(argv):
            cwd = argv[i + 1]
            i += 2
        elif argv[i].startswith("--cwd="):
            cwd = argv[i].split("=", 1)[1]
            i += 1
        else:
            cleaned.append(argv[i])
            i += 1

    if not cleaned:
        print(__doc__)
        return 0
    cmd = cleaned[0]
    rest = cleaned[1:]
    if cmd == "start":
        return cmd_start(rest, cwd)
    if cmd == "status":
        return cmd_status(rest, cwd)
    if cmd == "done":
        return cmd_done(rest, cwd)
    if cmd == "skip":
        return cmd_skip(rest, cwd)
    if cmd == "finish":
        return cmd_finish(cwd)
    if cmd == "pre-commit":
        return cmd_pre_commit(cwd)
    if cmd == "hook" and rest and rest[0] in ("session-start", "pre-tool-use"):
        flag = None
        for idx, tok in enumerate(rest[1:], 1):
            if tok == "--harness" and idx + 1 < len(rest):
                flag = rest[idx + 1]
            elif tok.startswith("--harness="):
                flag = tok.split("=", 1)[1]
        return hook_main(rest[0], flag if flag in ("claude", "antigravity") else "auto")
    print(f"Unknown subcommand: {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
