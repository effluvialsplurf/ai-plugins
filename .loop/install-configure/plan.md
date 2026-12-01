# Contract Plan: `install-configure` (`SLICE-10`)

- **Spec:** `docs/specs/install-configure.md`
- **Budget:** ≤120 lines total · 2 commits (leaving C3 free for Stage 5 review fixes) · **Signatures, invariants & test assertions only**
- **Quiet Gate:** `tools/gate.sh --fast` and `tools/gate.sh` + `bash -n install.sh`

## Shared Invariants & Touched Symbols
- Verified existing symbols:
  - `install.sh::{usage, BIN_CATALOG, status_antigravity, status_claude, status_skills, status_bin}` — CLI flags, shim catalog (`name|group|rel_path`), and target/bin installation dispatch.
  - `plugins/swarmctl/scripts/swarmctl/cli.py::_handle_config` — `config [--non-interactive]` writes `~/.config/ai-plugins/config.json`, preserves existing valid config non-destructively, and fails closed on corrupt config.
  - `tools/test_install.py::{Sandbox, TestInstallStatic}` — `TestInstallStatic.test_install_sh_has_no_literal_plugin_or_skill_names` enforces zero literal plugin/skill names from `.claude-plugin/marketplace.json` inside `install.sh`.
  - `tools/gate.sh::MIN_TESTS` & `tools/test_gate.py::GateFixture.patch_floor` — executed-test floor check across all 4 test suites.
- Rigor rules (must never regress):
  1. `G1` (`INV-6` / `TestInstallStatic`): Zero literal plugin or skill names (`swarmctl`, `build-loop`, `lean-runbook`, `lean-design`, `deep-review`) anywhere in `install.sh`; resolve the config shim dynamically from `BIN_CATALOG`.
  2. `G2` (`CUJ-7`): Standalone `./install.sh --configure [--non-interactive]` (with no explicit target/bin/`--only` flags) runs configuration only without installing plugins or shims; combined `./install.sh <target> --configure` installs first and then runs configuration when `rc == 0`; `--configure` with `--status` or `--uninstall` exits `1`.
  3. `G5`: `MIN_TESTS=230` in `tools/gate.sh` and `tools/test_gate.py` passes both `tools/gate.sh --fast` (232 tests) and full `tools/gate.sh` (265+ tests).

## Commits (Sequential Pipeline)

### Commit 1: `C1` — `feat(install): add --configure, --non-interactive, and shared config status`
- **Files (exact):** `install.sh`, `tools/test_install.py`, `docs/specs/install-configure.md`, `.loop/install-configure/LOOP-STATE.md`, `.loop/install-configure/goldfish-report.md`, `.loop/install-configure/plan.md`
- **Interface & Behavior Contract:**
  - `install.sh`:
    - State vars: `CONFIGURE=0`, `NON_INTERACTIVE=0`.
    - CLI options: `--configure` (`CONFIGURE=1`), `--non-interactive` (`NON_INTERACTIVE=1`).
    - `usage()`: document `--configure` and `--non-interactive` under Mode & Action Options, including Discovery `D5` note that optional external runners (such as Codex) are disabled by default and must be explicitly enabled via `./install.sh --configure` (using zero literal plugin/skill names).
    - `resolve_config_bin()` / `run_configure()`: iterates `BIN_CATALOG` (`name|group|rel`), locates the shim whose sibling package directory (`$(dirname "$(dirname "${REPO_DIR}/${rel}")")/${name}/config.py`) exists, executes `"${REPO_DIR}/${rel}" config` (passing `--non-interactive` when `NON_INTERACTIVE=1`), and prints a 1-line Discovery `D5` reminder about enabling optional runners like Codex.
    - `status_config()`: inspects `${HOME}/.config/ai-plugins/config.json` via `python3 -I` (validating `version == 1`, `default_runner`, `review_policy`, `runners`, `roles`), printing:
      - `Shared config (${cfg_file}):`
      - `  [configured] default_runner=<r> review_policy=<p> enabled_runners=<csv>` (when valid),
      - `  [default]    not configured (defaults to Claude-only)` (when absent), or
      - `  [invalid]    ${cfg_file} (<reason>)` (when corrupt/invalid).
    - Action dispatch:
      - If `CONFIGURE == 1 && ACTION != "install"`, print error to `stderr` and `exit 1`.
      - If `ACTION == "status"` and `BIN_ONLY == 0`, call `status_config` after target/bin status.
      - If `ACTION == "install"`: when `CONFIGURE == 1 && TARGET_EXPLICIT == 0 && BIN_EXPLICIT == 0 && -z "${ONLY_FILTER}"`, run `run_configure` standalone and exit with its return code; otherwise run `run_configure` after target and shim install when `CONFIGURE == 1 && rc == 0`.
- **Test-First Assertions (`tools/test_install.py::TestInstallConfigure`):**
  - `test_configure_non_interactive_standalone_writes_v1_schema_without_installing_targets`: verifies `./install.sh --configure --non-interactive` exits 0, writes `~/.config/ai-plugins/config.json` with keys `version`, `default_runner`, `review_policy`, `runners`, `roles`, `swarmctl`, outputs Discovery `D5` Codex note, and leaves `.gemini/config/plugins` and `.local/bin` empty.
  - `test_configure_non_interactive_is_non_destructive_on_rerun`: customizes `runners.codex.enabled = True` and `review_policy = "same-family-ok"`, re-runs `./install.sh --configure --non-interactive`, and asserts custom settings are preserved.
  - `test_configure_non_interactive_fails_closed_on_corrupt_config`: writes `{corrupt` to `~/.config/ai-plugins/config.json`, asserts `./install.sh --configure --non-interactive` exits non-zero and leaves `{corrupt` untouched.
  - `test_configure_combined_with_target_and_status_output`: runs `./install.sh --status` (asserts `not configured (defaults to Claude-only)`), runs `./install.sh --antigravity --configure --non-interactive` (asserts both Antigravity plugin linked and `config.json` created), runs `./install.sh --status` (asserts `[configured] default_runner=claude review_policy=cross-vendor-if-available enabled_runners=claude`), and verifies corrupt config shows `[invalid]` in `--status` and `--configure --status` / `--configure --uninstall` exit non-zero.
- **Gate:** `bash -n install.sh && tools/gate.sh --fast && tools/gate.sh`

### Commit 2: `C2` — `test(gate): bump MIN_TESTS floor to 230 for swarmctl-v2`
- **Files (exact):** `tools/gate.sh`, `tools/test_gate.py`, `.loop/install-configure/LOOP-STATE.md`
- **Interface & Behavior Contract:**
  - `tools/gate.sh`: update `MIN_TESTS=86` -> `MIN_TESTS=230`.
  - `tools/test_gate.py`: update `GateFixture.patch_floor` (`MIN_TESTS=230\n`) and `TestGate.test_environment_cannot_lower_the_86_floor` (`"4 tests < 230"`).
- **Test-First Assertions (`tools/test_gate.py`):**
  - All 13 self-tests in `tools/test_gate.py` pass, proving `MIN_TESTS=230` cannot be lowered via environment variables and both `tools/gate.sh --fast` (232 tests) and full `tools/gate.sh` (268 tests) pass.
- **Gate:** `bash -n install.sh && tools/gate.sh --fast && tools/gate.sh`
