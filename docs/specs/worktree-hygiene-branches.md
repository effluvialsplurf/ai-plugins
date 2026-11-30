# Spec: worktree-hygiene-branches (SLICE-3 of `swarmctl-v2`)

Files: `plugins/swarmctl/scripts/swarmctl/worktree.py`, `plugins/swarmctl/scripts/tests/test_worktree.py` ONLY. Size: 2 commits / ~400 LOC.
Covers `BR-4`, `RISK-4`, `RISK-5`, `INV-6`, `CUJ-4`, `EDGE-5` (`docs/designs/swarmctl-v2/{design,tech-plan,spec}.md`).

## 1. Scope / Out of Scope
| In | Out |
|---|---|
| `ensure_repo_hygiene()`, `create(branch, detach, worktree_root)`, `remove(branch_owned, ...)`, rewritten validators, `git worktree list` precheck, detach rescue ref | `cli.py`/`mcp_server.py`/`supervisor.py` wiring (`SLICE-6`/`SLICE-7`), `store.py` columns (`SLICE-2`), `--branch` CLI flags |

## 2. Findings from code inspection
| # | Fact | Consequence |
|---|---|---|
| F1 | `worktree.py` imports `validate_ident`, `VALID_WORKSPACE_MODES` from `store.py` | Violates "MUST NOT import store.py" and `SLICE-2` widens names to 48 chars. Localize: private `_IDENT_RE` (`[a-z0-9][a-z0-9_-]{0,47}`; swarm id keeps 32), `_MODES={"inherit","share"}`. |
| F2 | v1 callers unpack 2-tuple: `cli.py:344`, `mcp_server.py:362` (`wt_path, branch = wm.create(...)`) | 3-tuple return breaks them before `SLICE-7`. See §4. |
| F3 | v1 `remove(repo, path, branch, "share", force=)` called at `cli.py:189,206,235,353`, `mcp_server.py:244,261,289,369`, `supervisor.py:211` | New params MUST be keyword-with-default (`branch_owned=True`, `worktree_root=None`). |
| F4 | `_validate_share_wt_path` hard-requires `.swarm/<sid>/worktrees/<name>` | Must also accept `<worktree_root>/<sid>/<name>`-style external path (`RISK-4`). |
| F5 | `_validate_swarm_branch` only accepts `swarm/<sid>/<w>` | `remove` of user branch must not delete it: `branch_owned=False` skips `git branch -d/-D` entirely (`RISK-5`). |
| F6 | `remove(force=True)` runs `branch -D` and `worktree remove --force` | Detached unreferenced commits are lost silently (`EDGE-5`) -> rescue guard. |
| F7 | `rg` shows only `test_worktree.py` unit tests construct `WorkspaceManager` directly; `test_cli`/`test_supervisor` use it via callers | Existing 5 tests in `test_worktree.py` must stay green unmodified. |

## 3. Contract (published to `EPIC.md` §2)
```python
class WorkspaceManager:
    def ensure_repo_hygiene(self, repo_root, worktree_root=None) -> None   # idempotent
    def create(self, repo_root, swarm_dir, name, mode, swarm_id=None, *,
               branch=None, detach=False, worktree_root=None) -> tuple[Path, str, bool]  # (path, branch, branch_owned)
    def remove(self, repo_root, path, branch, mode, force=False, *,
               branch_owned=True, worktree_root=None) -> None
```
## 4. Backward-compat strategy (needs coordinator ruling)
| Option | Behaviour | Verdict |
|---|---|---|
| A (recommended) | `create()` returns **2-tuple when called with no new kwargs** (v1 shape), **3-tuple when any of `branch`/`detach`/`worktree_root` is passed** (even `None` values given explicitly, detected via sentinel `_UNSET`) | v1 callers + tests untouched; `SLICE-7` passes new kwargs and unpacks 3. Slightly magic; documented in docstring. |
| B | Always 3-tuple; coordinator edits the 2 caller lines + any test | Touches files outside slice; breaks Wave-1 isolation. |
| C | New method `create_v2`, `create` stays 2 | Deviates from published contract name. |

## 5. Behaviour table
| ID | Input | Expected | Covers |
|---|---|---|---|
| H1 | `ensure_repo_hygiene(repo)` | Appends `/.swarm/` to path from `git rev-parse --git-path info/exclude` (works in linked wt; once, no dup); writes `.swarm/.gdignore` (empty) | `RISK-4`, `CUJ-4` |
| H2 | `worktree_root=/ext` | Worktree at `/ext/<sid>/<name>`; must be absolute, no symlink/`..`, not inside repo `.git`, not equal repo; `.gdignore` written there too | `RISK-4` |
| B1 | `branch="slice/demo"` exists, not checked out | Worktree attaches to it (`git worktree add <path> <branch>`), `branch_owned=False` | `CUJ-4`, `RISK-5` |
| B2 | `branch="slice/new"` absent | Created with `-b` from HEAD; **`branch_owned=False`** (ruled: user-named branches are never owned; only synthesized `swarm/<sid>/<w>` are) | `RISK-5` |
| B3 | `branch` checked out in any worktree (`git worktree list --porcelain`) | `RuntimeError` "already checked out at <path>" (split-brain); never `--force` | `EDGE-5`, `INV-6` |
| B4 | invalid branch (`-x`, `..`, `@{`, spaces, `.lock`, via `git check-ref-format --branch`) | `ValueError` | `RISK-5` |
| B5 | `branch` + `detach` | `ValueError` (mutually exclusive) | `RISK-5` |
| D1 | `detach=True` | `git worktree add --detach <path> HEAD`; returns `(path, "", False)` | `RISK-5` |
| N1 | name 48 chars | Valid; 49 -> `ValueError` | `BR-4` |
| R1 | `remove(branch_owned=False)`, any force | Worktree removed, branch **never** deleted (`slice/demo` survives) | `EDGE-5` |
| R2 | `remove(branch_owned=True)` v1 args | Identical to v1 (`-d`, `-D` on force) | v1 compat |
| R3 | detached worktree, `force=True`, `HEAD` not reachable from any `refs/heads`, `refs/tags`, `refs/remotes`, `refs/swarm-rescue` | Writes `refs/swarm-rescue/<name>-<UTC ts>` at HEAD before removal; message returned via exception-free path (ref listed in `git for-each-ref`) | `EDGE-5` |
| R4 | detached, `force=False`, unreachable HEAD | `RuntimeError` refusing, hint `--force` rescues | `EDGE-5` |
| R5 | detached, HEAD reachable | Removes plainly | `EDGE-5` |
| R6 | path outside `.swarm/<sid>/worktrees` & `worktree_root` | `ValueError` (v1 guard kept) | `INV-6` |

## 6. Invariants
| ID | Invariant |
|---|---|
| I1 | No `import store`; stdlib + `git` only; py3.9 (`from __future__ import annotations`). |
| I2 | Never pass `--force` to `git worktree add`; never delete a branch when `branch_owned` is False. |
| I3 | `ensure_repo_hygiene` idempotent; writes exclude via `--git-path`, never via `.git/info/exclude` literal path. |
| I4 | All git calls via `_run_git` with args list (no shell). |
| I5 | `remove` of branches only if matching `swarm/<sid>/<w>` AND `branch_owned`. |

## 7. Test plan (`test_worktree.py`, +~9 tests, real temp git repos, fast)
`test_hygiene_exclude_idempotent_and_gdignore`, `..._from_linked_worktree`, `test_external_worktree_root_create_remove`, `test_branch_attach_existing_not_owned`, `test_branch_checked_out_refused`, `test_branch_invalid_and_detach_exclusive`, `test_name_48_chars`, `test_remove_branch_owned_false_preserves_branch`, `test_detach_force_rescues_unreachable_head`, `test_detach_nonforce_unreachable_refused`, `test_create_v1_shape_two_tuple_and_new_kwargs_three_tuple`.

## 8. Open questions
1. Compat option A/B/C (§4). 2. Should `create` call `ensure_repo_hygiene` itself (proposed: yes, for share mode). 3. Rescue ref is written on `force` only; non-force refuses.
