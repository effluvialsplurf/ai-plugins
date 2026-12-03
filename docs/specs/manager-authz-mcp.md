# Spec: Manager AuthZ & Review Flagging for MCP (`manager-authz-mcp`)

- **Slug:** `manager-authz-mcp`
- **Date:** `2026-12-03`
- **Status:** Implemented
- **Slice Scope:** 2 commits, ~340 LOC (≤3 commits, ≤600 LOC)
- **Parent Feature / Roadmap:** `Slice 6 of 11 (swarmctl-v3): SLICE-4 -> SLICE-6 -> SLICE-10`

## 1. Objective & Boundaries
- **Goal (1–2 sentences):** Bring `mcp_server.py` to exact AuthZ and feature parity with `SLICE-5` (`cli.py`): DB-backed `workers.role` enforcement, `manager` team-scoped `swarm` actions (`add`, `status`, `inspect`, `kill`), `kill` with `cascade: bool` (`INV-3`), `base_sha`/`role` persistence in `add`, and the non-blocking `flag_review` MCP tool (`BR-4`, `INV-6`).
- **Out of Scope:**
  - `cli.py`, `adapters.py`, `ui.py`, `ui_spa.py`, `store.py`, `supervisor.py`, `install.sh`, `EPIC.md` (owned by other slices).
  - Non-supervisor pre-`kill` review capture hook and `TurnRequest.role` wiring (deferred to `SLICE-10`).

## 2. Decisions & Invariants
| ID | Rule / Decision | Source / Rationale |
|---|---|---|
| D1 | **DB-backed role AuthZ:** When `HIVE_WORKER_TOKEN`/`SWARMCTL_WORKER_TOKEN` is set, verify token via `SwarmStore.verify_worker_token()` and read `workers.role` from SQLite on every `tools/call` and `tools/list`. Never trust `HIVE_ROLE`/`SWARMCTL_ROLE` env. | `INV-2`, `RISK-1`, `BR-1` |
| D2 | **Depth=1 & leaf-only manager `add`:** `coordinator` may add any role in `VALID_ROLES` (`manager|planner|builder|reviewer|explorer`), fails fast on `existing is not None` (incl. `killed`) before `wm.create_v2()`, and passes `role` + `base_sha` (read inside cleanup `try:`) to `store.add_worker()`. `manager` may only add leaf roles (`planner|builder|reviewer|explorer`), sets `parent_worker=ctx.agent`, and is denied `fork`, `unsafe`, `allow_subagents`. | `INV-1`, `INV-2`, `T4`, `CUJ-2`, `EDGE-1` |
| D3 | **Manager team isolation:** `manager` `swarm` allows `add`, `status` (own team `parent_worker == ctx.agent` + self), `inspect` & `kill` (`target.parent_worker == ctx.agent` only). `read_board(status=True)` is scoped to self + own team for `manager` and denied for leaf workers. `swarm_wait`, `resume`, `model`, `title`, `list`, `models` are denied (`PermissionError` / `-32600`). | `INV-2`, `T1`, `CUJ-2`, `EDGE-1` |
| D4 | **Cascade `kill` (`INV-3`, `EDGE-2`):** `kill` without `cascade=True` fails closed (`RuntimeError` -> `isError: True`) when `store.list_live_children(name)` is non-empty. `kill` with `cascade=True` calls `store.mark_killing(name)` FIRST *before* listing live children (looping until `list_live_children(name)` is empty), kills children, then kills `name` (returning cleanly if `name` already reached `killed` under a live supervisor). | `INV-3`, `EDGE-2` |
| D5 | **Non-blocking `flag_review` (`BR-4`, `INV-6`):** Persists via `store.add_review_flag()` with 0 LLM spawns or wakes. Allowed for: `coordinator` (any worker), `manager` (`target.parent_worker == ctx.agent`), `reviewer` (`target.parent_worker == caller.parent_worker and target.name != ctx.agent`). Denied for `builder|planner|explorer` and cross-team callers. | `BR-4`, `INV-6`, `CUJ-5`, `EDGE-4` |
| D6 | **No `cli` import:** `mcp_server.py` imports only stdlib and `{store, worktree, adapters, supervisor, config}`. | `test_no_cli_import_in_mcp_server` |

## 3. Rejected Alternatives (1 Line Each)
| Alternative | Why Rejected |
|---|---|
| Trust `HIVE_ROLE` / `SWARMCTL_ROLE` env var for manager/reviewer AuthZ | Spoofable by worker environment; violates `INV-2` / `RISK-1`. |
| Allow `manager` to call `swarm_wait` or spawn sub-managers | Violates `T1` (async CLI-only managers) and `INV-1` (depth=1). |
| Kill children before marking parent `killing` | Leaves race window for concurrent `add_worker` to attach orphan child (`INV-3`). |

## 4. Public Interfaces & Data Shapes
- `plugins/hive/scripts/hivectl/mcp_server.py` (Modify):
  - `_Ctx`: add `worker_role: str = ""` (empty for coordinator, DB `workers.role` for workers).
  - `_tools_for(role: str, worker_role: str = "") -> list[dict[str, Any]]`:
    - `coordinator`: `["swarm", "post_message", "read_board", "swarm_wait", "flag_review"]`
    - `manager`: `["swarm", "post_message", "read_board", "flag_review"]`
    - `reviewer`: `["post_message", "read_board", "flag_review"]`
    - `builder|planner|explorer`: `["post_message", "read_board"]`
  - `_TOOLS["swarm"]`: add `"cascade": _B` to `inputSchema`.
  - `_TOOLS["flag_review"]`: `_obj({"worker": _S, "severity": {"type": "string", "enum": ["blocker", "note", "warn"]}, "summary": _S, "file": _S, "line_start": _I0, "line_end": _I0, "turn": _I0, "swarm": _S, "repo": _S}, ["worker", "severity", "summary"])`.
  - `_kill_worker(ctx: _Ctx, store: SwarmStore, name: str, force: bool, timeout: float, cascade: bool = False) -> dict[str, Any]`
  - `_t_flag_review(ctx: _Ctx, a: dict[str, Any]) -> dict[str, Any]`
- `plugins/hive/scripts/tests/test_mcp_packaging.py` (Modify):
  - Add unit/integration tests covering `manager`, `reviewer`, `builder` AuthZ, `cascade` kill, `base_sha` capture on `share` add, and `flag_review` scoping.

## 5. Critical User Journeys & Edge Cases
| ID | Given | When | Then (Observable Outcome) |
|---|---|---|---|
| `CUJ-2` | Coordinator adds `mgr-a` (`role="manager"`) | `mgr-a` calls `swarm(add bld-1, share)`, `status`, `inspect`, `kill` | `bld-1.parent_worker == "mgr-a"`, `base_sha` set; `status` shows own team + self only; `tools/list` omits `swarm_wait`. |
| `CUJ-5` | `reviewer` on `mgr-a` team | `flag_review(worker="bld-1", severity="blocker", summary="...", file="a.py", line_start=5, line_end=9)` | Row saved in `review_flags`; `wake_mock` not called; `isError: False`. |
| `EDGE-1` | `mgr-a` (even with forged `HIVE_ROLE=coordinator`) | Calls `add(role="manager")`, `add(fork=...)`, `add(unsafe=True)`, `add(allow_subagents=True)`, `swarm_wait`, `resume`, `model`, `title`, `list`, `models`, or `kill`/`inspect` on `other-team` worker | Fails closed with JSON-RPC `-32600` (`PermissionError`). |
| `EDGE-2` | `mgr-a` has live child `bld-1` | `kill(name="mgr-a")` without then with `cascade=True` | Without `cascade`: `isError: True` (`RuntimeError`). With `cascade=True`: `mgr-a` marked `killing` first, `bld-1` killed, then `mgr-a` killed. |
| `EDGE-4` | `builder` or cross-team `reviewer` | Calls `flag_review` on `bld-1` (or self-flag) | Fails closed with JSON-RPC `-32600` (`PermissionError`). |

## 6. Verification Gate
- **Quiet gate command:** `tools/gate.sh` (and `python3 -m unittest discover -s plugins/hive/scripts/tests -p "test_mcp_packaging.py"`)
- **New/updated tests required:**
  - `test_mcp_packaging.py`: `TestMcpManagerAuthz` covering `CUJ-2`, `CUJ-5`, `EDGE-1`, `EDGE-2`, `EDGE-4`, `base_sha` population, and forged env role rejection.
