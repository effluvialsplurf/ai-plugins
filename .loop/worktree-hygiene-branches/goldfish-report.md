# Goldfish Report: worktree-hygiene-branches (direct verification; run_workflow denied by permission prompt, 60s timeout)
Verified against real code (worktree.py, test_worktree.py, cli.py, mcp_server.py, supervisor.py, store.py):
| ID | Sev | Finding | Resolution in spec |
|---|---|---|---|
| G1 | blocker | worktree.py imports `validate_ident`,`VALID_WORKSPACE_MODES` from store.py (forbidden; store widens names to 48) | F1: local `_IDENT_RE`, `_MODES` |
| G2 | blocker | 3-tuple `create()` breaks `cli.py:344`, `mcp_server.py:362`, and 6 `test_worktree.py` unpacks (lines 41,48,73,95..) | §4 option A (needs ruling) |
| G3 | important | `remove()` has no `worktree_root`; external-root path would fail validation | added kw `worktree_root=None` |
| G4 | important | v1 `remove` callers pass `force=` kw only; new params kw-only with defaults -> safe | F3 |
| G5 | minor | detach rescue only meaningful when worktree exists & HEAD readable; missing wt -> skip guard | R3-R5 |
