# Plan: worktree-hygiene-branches (rulings #21: Option C)
## Signatures (worktree.py)
- `_IDENT worker RE [a-z0-9][a-z0-9_-]{0,47}` minus {all,coordinator,system}; swarm `{0,31}`; `_MODES={"inherit","share"}`; `validate_ident` local, no store import.
- `_validate_share_wt_path(repo_path, raw_path, worktree_root=None) -> Path` : default `.swarm/<sid>/worktrees/<w>`; with root: `<root>/<sid>/<w>`.
- `_resolve_worktree_root(repo_path, root) -> Path`: absolute, no symlink/`..`, not inside repo.
- `_validate_user_branch(repo, branch)`: no leading `-`, `git check-ref-format --branch`.
- `_branch_checkout_path(repo, branch) -> str|None` via `worktree list --porcelain`.
- `WorkspaceManager.ensure_repo_hygiene(repo_root, worktree_root=None)`; `create_v2(...)->(Path,str,bool)`; `create(...)->(Path,str)` delegates; `remove(..., *, branch_owned=True, worktree_root=None)`.
## Invariants
No `--force` on worktree add; branch deleted only if `branch_owned` and `swarm/<sid>/<w>`; user-named `--branch` is never owned (deviation from spec B2, safer); detached unreachable HEAD: force -> `refs/swarm-rescue/<w>-<ts>`, non-force -> RuntimeError.
## Test assertions (test_worktree.py)
hygiene exclude idempotent + .gdignore + linked-wt; external root create/remove; attach existing branch owned False, survives remove(force); checked-out refused; invalid/ detach+branch ValueError; 48-char ok / 49 ValueError; detach force rescues ref, non-force refuses, reachable removes; v1 `create` 2-tuple.
## Commits: 1) impl + localize; 2) tests (or TDD interleaved).
