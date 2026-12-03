# Spec: Manager AuthZ, Cascade Kill, Flag CLI & Adapter Hardening

- **Slug:** `manager-authz-cli`
- **Date:** `2026-12-03`
- **Status:** Approved
- **Slice Scope:** 3 commits, ~460 LOC (<=3 commits, <=600 LOC)
- **Parent Feature / Roadmap:** `Slice 5 of 11 (Wave 3) in epic/swarmctl-v3`

## 1. Objective & Boundaries
- **Goal (1–2 sentences):** Enforce DB-backed role AuthZ (`coordinator`, `manager`, `reviewer`, leaf) in `cli.py`, add `kill --cascade`, `hivectl flag`, and `share` `base_sha` capture on `add`, and harden `adapters.py` (`ClaudeAdapter` allowlists per role + `_validate_write_path` `.hive/`/`.git/` guard).
- **Out of Scope:**
  - `store.py` (merged in `SLICE-4`), `mcp_server.py` (`SLICE-6`), `review_capture.py` / `supervisor.py` (`SLICE-7`), `ui.py` / `ui_spa.py` (`SLICE-8`/`9`).
  - Non-supervisor pre-kill capture hook (`SLICE-10`), `install.sh`, `EPIC.md`.

## 2. Decisions & Invariants
| ID | Rule / Decision | Source / Rationale |
|---|---|---|
| D1 | **DB-backed AuthZ (`INV-1`, `INV-2`, `RISK-1`):** Verify `HIVE_WORKER_TOKEN`/`SWARMCTL_WORKER_TOKEN` via `store.verify_worker_token()` and read `workers.role` from SQLite (`store.get_worker_internal(caller)`). Never trust `HIVE_ROLE`/`SWARMCTL_ROLE` env. | Prevents forged env role escalation. |
| D2 | **Role matrix (`BR-1`, `INV-1`, `INV-2`, `T1`):** Coordinator (no token) has full access. `manager` can `add` leaf roles only (`parent_worker=caller`, deny `--fork`/`--unsafe`/`--allow-subagents`), `status` own team + self, `inspect`/`kill`/`flag` own children (`parent_worker == caller`), `post`/`read`/`models`/`tail`/`mcp`; deny `wait`/`resume`/`model`/`title`/`init`/`config`/`ui`/`watch`/`supervise`/`list`. | Enforces strict depth=1 async CLI-only managers. |
| D3 | **Flag AuthZ (`BR-4`, `INV-6`, `EDGE-4`):** `reviewer` can `post`/`read`/`models`/`tail`/`mcp` and `flag` own-team siblings (`target.parent_worker == caller.parent_worker` and `target.name != caller`). Other leaves (`builder|planner|explorer`) can `post`/`read`/`models`/`tail`/`mcp` only (deny `flag`). | Prevents cross-team tampering and non-reviewer flagging. |
| D4 | **Cascade kill (`INV-3`, `EDGE-2`):** `kill <name>` without `--cascade` fails closed (`RuntimeError`) if `store.list_live_children(name)` is non-empty (`state != 'killed'`). With `--cascade`, call `store.mark_killing(name)` first (blocks concurrent `add_worker`), kill all live children, then kill `<name>`. | Race-free teardown of manager teams. |
| D5 | **Share `base_sha` on `add` (`SLICE-5`):** Right after `wm.create_v2(...)` when `workspace == 'share'`, read `git -C <wt_path> rev-parse HEAD` and pass `base_sha` to `store.add_worker(...)` (for both coordinator and manager `add`). | Anchors review diff capture without changing `create_v2` 3-tuple. |
| D6 | **Adapter hardening (`T1`, `RISK-1`, `EDGE-1`):** Add `role: str = "builder"` to `TurnRequest`; emit `HIVE_ROLE=req.role` (informational); keep `--strict-mcp-config empty.json` for all roles incl. `manager`; update `ClaudeAdapter` `Bash(hivectl ...)` allowlist per role (incl. `hivectl --* <cmd> *` for pre-subcommand `--swarm`/`--repo`/`--json`); block `.hive`/`.git` in `_validate_write_path`. | Preserves MCP-free async managers and protects `.hive/`/`.git/`. |

## 3. Rejected Alternatives (1 Line Each)
| Alternative | Why Rejected |
|---|---|
| Reading caller role from `HIVE_ROLE` env var | Easily forged by worker shell; violates `INV-2` / `RISK-1`. |
| Changing `WorkspaceManager.create_v2` return tuple | Breaks `SLICE-7` / existing callers; `cli.py` reads `HEAD` directly. |
| Requiring `role` without default on `TurnRequest` | Would break `supervisor.py` (`SLICE-7`) and `mcp_server.py` (`SLICE-6`) before they wire `role`. |

## 4. Public Interfaces & Data Shapes
- `plugins/hive/scripts/hivectl/cli.py` (Modify):
  - `build_parser()`: add `--cascade` (`store_true`) to `kill`; add `flag` subcommand: `hivectl flag <worker> --severity <blocker|warn|note> --summary <text> [--file <path>] [--line-start N] [--line-end M] [--turn T]`.
  - `_is_worker_mode(env)`: return `True` if `WORKER_TOKEN` is set or `ROLE` is `"worker"` or in `ROLES`.
  - `_resolve_caller(store, env)` -> `(caller_name: str | None, caller_row: dict | None)`: verifies token via `store.verify_worker_token`, fetches `store.get_worker_internal(owner)`.
  - `_handle_kill(store, swarm_dir, name, force, timeout, cascade=False)`: checks `store.list_live_children(name)`, enforces `--cascade`, marks parent `killing` first, kills children then parent.
  - `_dispatch(args)`: enforces role AuthZ matrix, `parent_worker`/`role`/`base_sha` in `add`, scoped `status`/`inspect`/`kill`/`flag`.
- `plugins/hive/scripts/hivectl/adapters.py` (Modify):
  - `TurnRequest`: add `role: str = "builder"`.
  - `BaseAdapter.build_env(req)`: set `HIVE_ROLE` and `SWARMCTL_ROLE` to `req.role`.
  - `_validate_write_path(raw)`: reject `parts[0] in (".hive", ".git")`.
  - `ClaudeAdapter.build_command(req)`: role-scoped `Bash(hivectl ...)` allowlist in `readonly` mode (`manager`: `add|kill|status|inspect|post|read|flag`, `reviewer`: `post|read|flag`, other leaves: `post|read`, each with `Bash(hivectl <cmd> *)` and `Bash(hivectl --* <cmd> *)`).

## 5. Critical User Journeys & Edge Cases
| ID | Given | When | Then (Observable Outcome) |
|---|---|---|---|
| CUJ-2 | Coordinator adds `mgr-a` (`--role manager`) | `mgr-a` runs `add bld-1`, `status`, `inspect`, `kill` | `bld-1.parent_worker == 'mgr-a'`, `base_sha` set on `share`; `status` shows own team + self only. |
| CUJ-5 | Active `reviewer` on `mgr-a`'s team | `hivectl flag bld-1 --severity blocker --file a.py --line-start 5 --line-end 9 --summary "..."` | Persisted via `store.add_review_flag(...)`; non-blocking. |
| EDGE-1 | `mgr-a` tries `add --role manager`, `wait`, `resume`, sibling `kill`, `--fork`, `--unsafe`, `--allow-subagents`, `--allow-write .hive/x` | CLI invocation (even with forged `HIVE_ROLE=coordinator`) | Fails closed (`PermissionError`/`ValueError`); `parent_worker` immutable. |
| EDGE-2 | `mgr-a` has live child `bld-1` | `kill mgr-a` without then with `--cascade` | Without `--cascade` raises `RuntimeError`; with `--cascade` marks `mgr-a` `killing` first, kills `bld-1`, then `mgr-a`. |
| EDGE-4 | Leaf `builder` or cross-team `reviewer` calls `flag` | `hivectl flag <target> ...` | Fails closed (`PermissionError`). |

## 6. Verification Gate
- **Quiet gate command:** `tools/gate.sh` (fast: `tools/gate.sh --fast`)
- **New/updated tests required:**
  - `plugins/hive/scripts/tests/test_cli.py`: scrub `HIVE_*` in fixtures; test DB-backed AuthZ for `manager`, `reviewer`, `builder`, forged `HIVE_ROLE`, `add` `base_sha`, `kill --cascade` + fail-closed without flag, `hivectl flag` positive & negative (`EDGE-1`, `EDGE-2`, `EDGE-4`, `CUJ-2`, `CUJ-5`).
  - `plugins/hive/scripts/tests/test_adapters.py`: scrub `HIVE_*` in fixtures; test `TurnRequest.role`, `HIVE_ROLE` env, `ClaudeAdapter` role allowlists incl. `--swarm`/`--repo`/`--json` prefixing, `_validate_write_path` rejecting `.hive/` and `.git/` (`T1`, `RISK-1`, `EDGE-1`).
