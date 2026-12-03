# Spec: Hive Rename Core (`plugins/swarmctl` → `plugins/hive`, `hivectl`)

- **Slug:** `hive-rename-core`
- **Date:** `2026-12-03`
- **Status:** Draft
- **Slice Scope:** ≤3 commits, ≤600 LOC (net new/modified logic ~120 L; `git mv` + mechanical `s/swarmctl/hivectl/` identifier edits excluded from logic LOC)
- **Parent Feature / Roadmap:** `Slice 1 of 11` (epic `swarmctl-v3`, Wave 1): `hive-rename-core` -> `hive-rename-compat` / `hive-repo-tools-docs` / `hive-schema-v3` (Wave 2)
- **Design Suite:** `docs/designs/swarmctl-v3/{design,tech-plan,spec}.md` — covers `BR-6`, `RISK-3`, `ADR-5`, `INV-8`, `CUJ-1` (gate leg only), `EDGE-6` (deferred, see D8)

## 1. Objective & Boundaries
- **Goal:** Mechanically rename the plugin to **Hive** (`plugins/hive/` v0.4.0, `scripts/bin/hivectl`, `scripts/hivectl/`) and make `tools/gate.sh` exit 0 immediately after this slice merges (`RISK-3`, `INV-8`). No behavior change beyond names/paths/prefixes.
- **Out of Scope (do NOT touch):**
  - `config.py` / `"swarmctl"` config key, per-layer merge, `ROLES += manager`, `SWARMCTL_*`/`HIVE_*` env, `CONFIG_HINT` text → `SLICE-2`.
  - `scripts/bin/swarmctl` shim, fail-closed legacy `.swarm/` guard (`EDGE-6`), `install.sh` edits/stale-link hint → `SLICE-2`.
  - Sibling plugin text (`lean-runbook`, `build-loop`, `deep-review`, `codex-review.sh`), `README.md`, `docs/`, `SKILL.md` body → `SLICE-3` / `SLICE-11`.
  - Store schema / managers / review capture (`SLICE-4`+).

## 2. Decisions & Invariants

| ID | Rule / Decision | Source / Rationale |
|---|---|---|
| D1 | `git mv plugins/swarmctl plugins/hive`; `scripts/swarmctl/`→`scripts/hivectl/`; `scripts/bin/swarmctl`→`scripts/bin/hivectl`; `skills/swarmctl/`→`skills/hive/`. Move first (commit 1) so history follows (`git log --follow`). | `ADR-5`; `git mv` lines are not logic bloat. |
| D2 | Layout must keep `install.sh` hardcoded-name-free: bin name == package dir (`scripts/bin/hivectl` ↔ `scripts/hivectl/config.py`), required by `resolve_config_bin`. `install.sh` is NOT edited. | `INV-8`, `ADR-5` |
| D3 | Manifests: `plugin.json` `name`=`hive`, `version`=`0.4.0`, `mcpServers` key `hive`, command `${CLAUDE_PLUGIN_ROOT}/scripts/bin/hivectl`; `marketplace.json` entry `name`=`hive`, `version`=`0.4.0`, `source`=`./plugins/hive`, same desc. Versions must match (gate parity check). | `BR-6`; `gate.sh` layout leg |
| D4 | Python identifiers: all `from swarmctl…`/`import swarmctl`/`-m swarmctl[.supervisor]`/`patch("swarmctl.…")` → `hivectl`; `argparse prog="hivectl"` (so `--version` prints `hivectl 0.4.0`); MCP `serverInfo.name`=`hive`; `__main__`/`__init__` docstrings; `Bash(hivectl post *)`/`Bash(hivectl read *)` read-only allowlist + worker prompt text (`hivectl post`, `hivectl read`); user hints `swarmctl init/resume`→`hivectl …` in `cli.py`/`supervisor.py`/`ui.py`/`ui_spa.py` (brand + hints). | `ADR-5`; workers must call a binary that exists in this slice (no shim yet). |
| D5 | Storage/branch prefixes (`worktree.py`, `cli.py`, `mcp_server.py`, `ui.py`, `ui_spa.py` labels): state dir `.swarm`→`.hive`; worker branch `swarm/<sid>/<w>`→`hive/<sid>/<w>`; rescue ref `refs/swarm-rescue/`→`refs/hive-rescue/`; adapter tempdir `swarmctl-<uid>`→`hivectl-<uid>`; `ensure_repo_hygiene` writes `/.hive/` to `info/exclude` + `.gdignore`. | `ADR-5`, tech-plan Worktree row; `.hive/<id>/reviews/` design target |
| D6 | **Unchanged on purpose in `SLICE-1`:** config key `"swarmctl"` (`config.py`, `cli.py:103,424,497`, `mcp_server.py:229,470,550`), `SWARMCTL_*` env vars, `CONFIG_HINT` ("run `swarmctl config`"), `localStorage` keys. `SLICE-2` owns them. | Disjoint wave files; keeps `test_install` line 416 + `test_config.py` valid unmodified. |
| D7 | `tools/gate.sh` suite path `plugins/swarmctl/scripts/tests`→`plugins/hive/scripts/tests`. `tools/check_agnostic.py`: `ALLOWED_COMMAND_V` and default set accept **both** `swarmctl` and `hivectl` (siblings still say `command -v swarmctl` until `SLICE-3`/`SLICE-11`). | `INV-8`, `RISK-3` |
| D8 | `tools/bump_version.py::check_changed_plugins_bumped` must skip a changed plugin whose `plugins/<name>/` dir no longer exists (renamed/removed) instead of failing "no valid version"; brand-new `hive` already skips (`base_ver is None`). Net: rename + 0.4.0 is gate-green with `--check-changed`. | `RISK-3` (named in design: "rename-safe `bump_version.py`") |
| D9 | Legacy `.swarm/` is **ignored** (not yet fail-closed) between `SLICE-1` and `SLICE-2`; acceptable because `epic/swarmctl-v3` is unreleased until Wave 2 merges. `EDGE-6` assertion lands in `SLICE-2`. | `T2`; wave ordering |
| D10 | Tests that move with the plugin keep their count/behavior (`MIN_TESTS=230` unchanged); only identifiers/paths change. +1 new test (D8). | `gate.sh` `MIN_TESTS` |

## 3. Rejected Alternatives

| Alternative | Why Rejected |
|---|---|
| Ship `swarmctl` shim in `SLICE-1` | Spec assigns it to `SLICE-2`; extra scope/LOC; shim needs env/config compat to be meaningful. |
| Keep `.swarm/` + `swarm/` branch prefix until `SLICE-2` | `SLICE-1` spec names `hive/` & `refs/hive-rescue/`; split-brain risk later (`ADR-5`); tests co-move anyway. |
| Defer `tools/test_*.py` edits to `SLICE-3` | Breaks `gate.sh` right after `SLICE-1` (see §5 table); violates "gate green every slice" (`INV-8`). |
| Rename `"swarmctl"` config key now | Needs per-layer merge + legacy read; belongs to `SLICE-2` (`CUJ-1`). |
| Edit `install.sh` to auto-clean stale `swarmctl` bin links | `SLICE-2` (stale-link/MCP hint); name-agnostic as-is. |

## 4. Public Interfaces & Data Shapes
- `plugins/hive/.claude-plugin/plugin.json` (Modify after move): `name:"hive"`, `version:"0.4.0"`, `mcpServers.hive.{command:"${CLAUDE_PLUGIN_ROOT}/scripts/bin/hivectl",args:["mcp"]}`, description updated to "Hive".
- `.claude-plugin/marketplace.json` (Modify): entry `hive` v`0.4.0`, `source:"./plugins/hive"`.
- `plugins/hive/scripts/bin/hivectl` (Move+Modify): launcher imports `hivectl.cli.main`; keep exec bit & symlink-safe `resolve()`.
- `plugins/hive/scripts/hivectl/*.py` (Move+Modify): package `hivectl`; `__version__` still read from `parents[2]/.claude-plugin/plugin.json` (path unchanged relative to package); `build_parser()` `prog="hivectl"`.
- `plugins/hive/scripts/hivectl/worktree.py` (Modify): branch regex/format `hive/<swarm_id>/<worker>`; canonical wt path `<repo>/.hive/<id>/worktrees/<name>`; rescue ref `refs/hive-rescue/<name>-<stamp>-<sha8>`; `create_v2` 3-tuple unchanged.
- `tools/bump_version.py` (Modify): in `check_changed_plugins_bumped`, `if not (root / "plugins" / plugin).is_dir(): continue`.
- `tools/check_agnostic.py` (Modify): `ALLOWED_COMMAND_V` values and `.get(pname, …)` default include `"hivectl"` alongside `"swarmctl"`.
- `tools/gate.sh` (Modify): suite list uses `plugins/hive/scripts/tests`.

## 5. Gate Coupling Matrix (exact minimal set; verified against `tools/gate.sh` suites)

| File | Breaks on rename? | `SLICE-1` edit (required) | Deferred |
|---|---|---|---|
| `tools/gate.sh` | Yes (`missing suite` fail) | line 62 suite path | — |
| `tools/test_gate.py` | Yes (fixture `SUITES` creates old dir → patched real gate says `missing suite`) | `SUITES[0]` path (1 L) | — |
| `tools/test_layout.py` | Yes (`PLUGINS` set, `plugins/swarmctl/…` paths) | `PLUGINS`; `test_swarmctl_has_no_antigravity_root_manifest`; `test_packaging_test…` path (≈3 L) | — |
| `tools/test_bump_version.py` | Yes (`bin/swarmctl`, `"swarmctl {ver}"`) | path + expected `hivectl {ver}` (≈3 L); **+ new rename-safe test** (≈20 L) | — |
| `tools/test_agnostic_skills.py` | Yes (line 146 reads `plugins/swarmctl/skills/swarmctl/SKILL.md`) | path→`plugins/hive/skills/hive/SKILL.md` (1 L); token asserts still pass (body unchanged) | `command -v swarmctl` probes & `swarmctl config` stderr asserts (siblings unchanged) → `SLICE-3`/`11` |
| `tools/test_install.py` | Yes (bin names list ×4 [63,69,173,477]; `--only swarmctl` [178,232,271]; legacy link target [270,273]) | `swarmctl`→`hivectl` in those lines; legacy link `claude/hive/scripts/bin/hivectl`→`plugins/hive/scripts/bin/hivectl` (≈10 L). Line 416 (`"swarmctl"` config key) **untouched** (D6) | shim/stale-link assertions → `SLICE-2` |
| `tools/test_check_agnostic.py` | **No** (tmp-dir fixture, name-independent) | none | rename for coherence → `SLICE-3` |
| `plugins/hive/scripts/tests/*.py` (8 files) | Yes (imports, `bin/swarmctl`, `.swarm`, `swarm/` branch strings) | mechanical identifier/path edits; `test_mcp_packaging.py` `REPO_ROOT…parents[4]` literal kept (layout test asserts it) | — |
| `install.sh`, `check_agnostic.py` logic | `install.sh` **No** (dynamic catalog); `check_agnostic.py` **Yes** only if hive skill probes `command -v hivectl` (none yet) but D7 added for forward-compat | D7 | — |

## 6. Critical User Journeys & Edge Cases

| ID | Given | When | Then (Observable Outcome) |
|---|---|---|---|
| CUJ-1 (gate leg) | Repo after `SLICE-1` | `tools/gate.sh` | `gate: PASS (N tests)`, `N ≥ 231` (230 + 1 new); layout/manifests/version-parity/agnostic/bump-changed all green. |
| CUJ-1b | Installed plugin | `plugins/hive/scripts/bin/hivectl --version` | prints `hivectl 0.4.0` (matches manifest). |
| CUJ-1c | Fresh repo | `hivectl init` + `add` worker with worktree | state under `.hive/<id>/`; branch `hive/<id>/<name>`; `.hive/` in `info/exclude`. |
| EDGE-RN-1 | `plugins/swarmctl/` gone vs `origin/main`, `hive` new | `bump_version.py --check --check-changed` | exit 0 (no "no valid version" for removed `swarmctl`). |
| EDGE-RN-2 | `plugins/hive` changed vs base *and* base has it at same version | `--check-changed` | still fails "without bumping" (rename-safety must not weaken the bump rule). |
| EDGE-RN-3 | `force`-removed dirty worktree | `WorkspaceManager.remove(force=True)` | rescue ref written under `refs/hive-rescue/`. |
| EDGE-6 (deferred) | Unmigrated `.swarm/<id>/board.db` | `hivectl status` | `SLICE-2` asserts fail-closed; **not** asserted here (D9). |

## 7. Verification Gate
- **Quiet gate command:** `tools/gate.sh` (`--fast` for TDD loop; full run before handoff).
- **New/updated tests required:**
  - `tools/test_bump_version.py::test_removed_plugin_dir_is_skipped_by_check_changed`: temp git repo; base has `plugins/old@1.0.0`; working tree removes it and adds `plugins/new@1.1.0` → `[]`. Mutation: delete the `is_dir()` guard → test fails. Companion: unchanged-version change on surviving plugin still errors (EDGE-RN-2).
  - `plugins/hive/scripts/tests/test_worktree.py`: assert `hive/<sid>/<w>` branch, `.hive/<id>/worktrees/<w>` path, `refs/hive-rescue/` ref, `/.hive/` exclude line (updated, not new).
  - `tools/test_gate.py`, `test_layout.py`, `test_install.py`, `test_agnostic_skills.py`: updated per §5; `test_layout` asserts `{"build-loop","deep-review","lean-runbook","hive"}`.
  - Grep guard (manual in review): `grep -rnE 'swarmctl' plugins/hive/scripts --include=*.py` leaves only D6 items (config key, `SWARMCTL_*`, `CONFIG_HINT`, localStorage keys).

## 8. Planned Commits (≤3)

| # | Commit | Content | Est. LOC (excl. `git mv`) |
|---|---|---|---|
| C1 | `refactor(hive): git mv plugins/swarmctl -> plugins/hive (hivectl layout)` | pure moves/renames of dirs, bin, package, skill dir, tests (similarity ≥90% kept); no content edits → gate red, intermediate | ~0 (≈100 renames) |
| C2 | `refactor(hive): rename identifiers, manifests, prefixes to hive/hivectl v0.4.0` | D3, D4, D5 + moved tests' identifier edits + marketplace | ~230 net-changed lines (mechanical) |
| C3 | `chore(tools): rename-safe gate wiring and tool tests for hive` | D7, D8, gate.sh, `test_{gate,layout,bump_version,agnostic_skills,install}.py`, +1 test; `tools/gate.sh` green | ~80 (≈60 logic+test, 20 mechanical) |

Total ≈ 310 changed lines (< ~450 budget).

## 9. Risks / Discoveries

| ID | Item | Disposition |
|---|---|---|
| DISC-1 | `SLICE-3` lists `tools/test_{layout,agnostic_skills,bump_version,gate}.py` but they **break the gate at `SLICE-1`**; `test_install.py` (`SLICE-2` file) also breaks. | Minimal edits pulled into `SLICE-1` (§5); `SLICE-2`/`SLICE-3` only extend (waves differ, no merge conflict if they rebase). |
| DISC-2 | `bump_version.py --check-changed` vs removed `plugins/swarmctl/` errors "no valid version". | D8 fix. |
| DISC-3 | Hosts with enabled MCP `swarmctl@ai-plugins`/stale `~/.local/bin/swarmctl` links break after rename. | `SLICE-2` (stale-link/MCP hint) — not here. |
| DISC-4 | `SKILL.md` frontmatter `name: swarmctl` and body still say `swarmctl`. | Only dir moved here; builder may set `name: hive` if `test_agnostic_skills` stays green; body → `SLICE-3`/`11`. |
| DISC-5 | `origin/main` existence unverified in this worktree (`--check-changed` silently no-ops if absent). | Builder runs gate with base present; EDGE-RN tests use temp git repos. |
