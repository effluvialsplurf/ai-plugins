# Loop State: install-configure

Read this file first after a compaction or fresh session. Keep entries to 1 line.

- **Stage:** build
- **Gate:** OPEN
- **Branch:** `slice/install-configure`
- **Spec:** `docs/specs/install-configure.md`
- **Plan:** `.loop/install-configure/plan.md`
- **Quiet Gate:** `tools/gate.sh`

## Rulings (Binding)
- `R1`: Preserve `TestInstallStatic` (`tools/test_install.py:123`) — never write literal plugin/skill names (`swarmctl`, `build-loop`, `lean-runbook`, `lean-design`, `deep-review`) in `install.sh`; resolve the config shim from `BIN_CATALOG`.
- `R2`: Standalone `./install.sh --configure [--non-interactive]` (no target flags) configures `~/.config/ai-plugins/config.json` without installing plugins/shims; combined `./install.sh <target> --configure` installs then configures.
- `R3`: Bump `MIN_TESTS=230` in `tools/gate.sh` (and `tools/test_gate.py:41-42,112`) so both `tools/gate.sh --fast` (232 tests) and full `tools/gate.sh` (265+ tests) pass.

## Progress Log
- `2026-11-30` initialized `install-configure` (`epic/swarmctl-v2`) and drafted `docs/specs/install-configure.md` + `.loop/install-configure/goldfish-report.md`
- `2026-11-30` C1: added `--configure`, `--non-interactive`, and shared config status to `install.sh` + sandbox tests in `tools/test_install.py`
- `2026-11-30` C2: bumped `MIN_TESTS=230` in `tools/gate.sh` and `tools/test_gate.py`
- `2026-11-30` C3: resolved Stage 5 review findings (`--non-interactive` guard, `validate_config` + ANSI scrub in `status_config`, `SWARMCTL_*` env isolation, `--bin-dir` & fail short-circuit tests)
