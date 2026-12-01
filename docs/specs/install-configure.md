# Spec: Installer `--configure` & Gate Floor (`install-configure`)

- **Slug:** `install-configure`
- **Date:** `2026-11-30`
- **Status:** Goldfish-Reviewed
- **Slice Scope:** ≤2 commits (leaving C3 free for review fixes), ≤320 LOC (strictly ≤600 LOC)
- **Parent Feature / Roadmap:** Epic `swarmctl-v2` — Slice 10 of 10 (`SLICE-10`, Final Slice; covers `BR-1`, `BR-7`, `INV-10`, `CUJ-7`, `EDGE-8`, Discovery `D5`)

## 1. Objective & Boundaries
- **Goal:** Add `--configure` and `--non-interactive` flags plus config status output (`--status`) to `install.sh` (without hardcoding literal plugin/skill names in `install.sh` per `INV-6`/`TestInstallStatic`), add sandbox tests in `tools/test_install.py` for non-interactive configuration and status reporting, and bump `MIN_TESTS` in `tools/gate.sh` (and `tools/test_gate.py` floor patch helper).
- **Out of Scope:**
  - `plugins/swarmctl/scripts/swarmctl/*.py` and `plugins/swarmctl/scripts/tests/*` (`SLICE-1`..`SLICE-8`)
  - `plugins/*/skills/**/*.md`, `codex-review.sh`, and `tools/test_agnostic_skills.py` (`SLICE-9`)

## 2. Decisions & Invariants

| ID | Rule / Decision | Source / Rationale |
|---|---|---|
| D1 | **Preserve `TestInstallStatic` (`tools/test_install.py:123`):** `test_install_sh_has_no_literal_plugin_or_skill_names` asserts that no plugin or skill name from `.claude-plugin/marketplace.json` (including `swarmctl`, `build-loop`, `lean-runbook`, `lean-design`, `deep-review`) appears as a literal word in `install.sh`. Therefore, `install.sh` MUST resolve the config CLI dynamically from `BIN_CATALOG` (finding the shim in `BIN_CATALOG` whose script supports `config`, or matching via `BIN_CATALOG` / `.claude-plugin/marketplace.json`) and phrase `usage()` / `--help` / `--status` without literal plugin/skill tokens! | `TestInstallStatic` (`INV-6`, `EDGE-11`) fails immediately if the literal string `swarmctl` or `build-loop` appears anywhere in `install.sh`. |
| D2 | **Standalone vs Combined `--configure` (`install.sh`):** Add `CONFIGURE=0` (`--configure`) and `NON_INTERACTIVE=0` (`--non-interactive`). When `--configure` is passed without any explicit target (`TARGET_EXPLICIT == 0 && BIN_EXPLICIT == 0 && -z "$ONLY_FILTER"` and `ACTION == "install"`), run **standalone configuration only** (`CONFIGURE_ONLY=1`: invoke the config CLI and exit without installing Antigravity/Claude/shims). When `--configure` is combined with an explicit target (`--antigravity`, `--claude`, `--all`, `--skills`, `--bin-dir`, etc.), run the requested install first and then run configuration if `rc == 0`. Reject `--configure` when combined with `--status` or `--uninstall` (exit 1). | Supports clean standalone `./install.sh --configure --non-interactive` in CI/sandboxes (`CUJ-7`) and combined `./install.sh --all --configure` during first-time setup. |
| D3 | **Config invocation & Discovery `D5` note:** `run_configure()` locates the config-capable CLI shim from `BIN_CATALOG` (or `${REPO_DIR}/plugins/*/scripts/bin/*`), invokes `"${cfg_bin}" config` (appending `--non-interactive` when `NON_INTERACTIVE=1`), and prints a 1-line Discovery `D5` reminder (without literal plugin names) that optional external runners such as Codex are disabled by default (`INV-1`) and must be explicitly enabled via `--configure`. If `~/.config/ai-plugins/config.json` is corrupt, `--configure --non-interactive` fails closed (non-zero exit from `cli.py:341`). | `BR-1`, `CUJ-7`, Discovery `D5`. |
| D4 | **`--status` shared config summary (`install.sh`):** Add `status_config()` called at the end of `ACTION == "status"` (when `BIN_ONLY == 0`). Inspect `${HOME}/.config/ai-plugins/config.json`: if present and valid v1 JSON, print `Shared config (${cfg_file}):\n  [configured] default_runner=<r> review_policy=<p> enabled_runners=<csv>`; if present but invalid JSON/schema, print `  [invalid]    ${cfg_file} (corrupt or unsupported config)`; if absent, print `  [default]    not configured (defaults to Claude-only)`. | `BR-1`, `CUJ-7`: concise operator visibility into `~/.config/ai-plugins/config.json` state. |
| D5 | **Bump `MIN_TESTS` in `tools/gate.sh` & `tools/test_gate.py`:** `tools/gate.sh --fast` currently runs `232` tests (skipping `Sandbox` subclasses in `tools/test_install.py`) and full `tools/gate.sh` runs `260` tests (+new `test_install.py` tests -> `~265`). Set `MIN_TESTS=230` in `tools/gate.sh` so both `--fast` (`232 >= 230`) and full (`265 >= 230`) pass with a tight floor, and update `MIN_TESTS=86` references in `tools/test_gate.py` (`patch_floor` and `test_environment_cannot_lower_the_86_floor`) to `230`. | `spec.md §4 SLICE-10`, `CUJ-7`: `MIN_TESTS` applies to both `--fast` and full runs in `tools/gate.sh:55`. |

## 3. Rejected Alternatives (1 Line Each)

| Alternative | Why Rejected |
|---|---|
| Hardcode the literal word `swarmctl` or `build-loop` in `install.sh` | Fails `TestInstallStatic.test_install_sh_has_no_literal_plugin_or_skill_names` (`tools/test_install.py:123`), which runs in both `--fast` and full gates. |
| Make `./install.sh --configure --non-interactive` also run default `--all` plugin + shim install | Mutates `~/.gemini/config/plugins`, `~/.local/bin`, and invokes `claude plugin install` when the user or test only asked to configure `~/.config/ai-plugins/config.json`. |
| Set `MIN_TESTS` above `232` (e.g., `250`) in `tools/gate.sh` | `tools/gate.sh --fast` skips `Sandbox` tests in `tools/test_install.py` and runs `232` tests, so any `MIN_TESTS > 232` breaks `tools/gate.sh --fast`. |

## 4. Public Interfaces & Data Shapes

- `install.sh` (Modify):
  - Flags: `--configure` (`CONFIGURE=1`), `--non-interactive` (`NON_INTERACTIVE=1`).
  - `usage()`: document `--configure` and `--non-interactive` under Mode & Action Options, plus Discovery `D5` note that optional secondary runners (e.g. Codex) default to disabled and require `--configure` (no literal plugin/skill names).
  - `run_configure()`: resolves the config shim from `BIN_CATALOG` (`plugins/*/scripts/bin/*` where `grep -q 'sub, "config"'` or `cli.py` exists), runs `"${shim}" config [--non-interactive]`, and prints the D5 note.
  - `status_config()`: prints `Shared config (${HOME}/.config/ai-plugins/config.json):` and 1 status line (`[configured] ...`, `[default] not configured (defaults to Claude-only)`, or `[invalid] ...`).
- `tools/test_install.py` (Modify):
  - `TestInstallConfigure(Sandbox)`: tests standalone `--configure --non-interactive` (creates `~/.config/ai-plugins/config.json` with `version`, `default_runner`, `review_policy`, `runners`, `roles`, front-door `swarmctl` section), non-destructive re-run preserving user edits (`runners.codex.enabled=True`, `review_policy="same-family-ok"`), fail-closed on corrupt existing JSON, combined `--antigravity --configure --non-interactive`, and `--status` output before/after configure and on corrupt config.
- `tools/gate.sh` & `tools/test_gate.py` (Modify):
  - `tools/gate.sh`: `MIN_TESTS=230`.
  - `tools/test_gate.py`: update `MIN_TESTS=230` in `patch_floor` and floor test assertion.

## 5. Critical User Journeys & Edge Cases

| ID | Given | When | Then (Observable Outcome) |
|---|---|---|---|
| `CUJ-7a` | Clean sandbox `HOME` | `./install.sh --configure --non-interactive` | Exits `0`, writes `~/.config/ai-plugins/config.json` (`0600`) with v1 keys (`version`, `default_runner`, `review_policy`, `runners`, `roles`, `swarmctl`), leaves plugins/shims untouched. |
| `CUJ-7b` | Existing valid `config.json` with custom runner/policy | `./install.sh --configure --non-interactive` re-runs | Preserves existing enabled runners and `review_policy` non-destructively; exits `0`. |
| `CUJ-7c` | Sandbox before and after `--configure` | `./install.sh --status` | Prints `not configured (defaults to Claude-only)` when absent, and `[configured] default_runner=claude review_policy=...` when present. |
| `EDGE-8a` | Corrupt `~/.config/ai-plugins/config.json` (`{bad`) | `./install.sh --configure --non-interactive` | Fails closed (exit `!= 0`) without overwriting the corrupt file. |
| `EDGE-8b` | Modified `install.sh` | `TestInstallStatic` + `check_agnostic.py` + `bash -n install.sh` | Zero literal plugin/skill names in `install.sh`; valid bash syntax; both `tools/gate.sh --fast` and `tools/gate.sh` pass `>= 230` tests. |

## 6. Verification Gate
- **Quiet gate commands:** `tools/gate.sh --fast`, `tools/gate.sh`, and `bash -n install.sh`
- **New/updated tests required:**
  - `tools/test_install.py`: `TestInstallConfigure` covering standalone/combined `--configure --non-interactive`, idempotency, corrupt config fail-closed, `--configure` with `--status`/`--uninstall` rejection, and `--status` config reporting.
  - `tools/test_gate.py`: updated floor constant `230`.
