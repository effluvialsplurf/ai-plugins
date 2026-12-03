# Loop State: hive-rename-core

Read this file first after a compaction or fresh session. Keep entries to 1 line.

- **Epic:** `swarmctl-v3` (Wave 1, Slice #1)
- **Stage:** review (C1, C2, C3 complete; full `tools/gate.sh` PASS)
- **Gate:** OPEN (`done goldfish` approved)
- **Branch:** `slice/hive-rename-core` (from `epic/swarmctl-v3` @ `0f9d255`)
- **Spec:** `docs/specs/hive-rename-core.md`
- **Plan:** `.loop/hive-rename-core/plan.md`
- **Quiet Gate:** `tools/gate.sh --fast` (full `tools/gate.sh` before handoff)

## Rulings (Binding)
- `R1`: `git mv` first (C1), then mechanical rename (C2), then tools/gate wiring (C3); `install.sh` untouched (`ADR-5`, `INV-8`).
- `R2`: `.swarm`→`.hive`, `swarm/`→`hive/`, `refs/swarm-rescue`→`refs/hive-rescue`; config key `"swarmctl"`, `SWARMCTL_*`, `CONFIG_HINT` untouched (SLICE-2).
- `R3`: minimal `tools/test_{gate,layout,bump_version,agnostic_skills,install}.py` edits required in SLICE-1; `test_check_agnostic.py` deferred (SLICE-3).
- `R4`: `bump_version.py` skips plugins whose dir was removed (`RISK-3`); `check_agnostic.py` allows both `swarmctl` and `hivectl` probes.

## Progress Log
- `2026-12-03` branched `slice/hive-rename-core`, ran `runbook.py start`, drafted `docs/specs/hive-rename-core.md` (Stage 1-2, no code edits)
- `2026-12-03` C1 (`2e14bff`): `git mv plugins/swarmctl plugins/hive` (`hivectl` layout)
- `2026-12-03` C2 (`eeb6c88`): rename identifiers, manifest `v0.4.0`, `.hive`, `hive/` & `refs/hive-rescue/` (163 Hive tests pass)
- `2026-12-03` C3: updated `.claude-plugin/marketplace.json`, `tools/{gate.sh,bump_version.py,check_agnostic.py}`, and `tools/test_{gate,layout,bump_version,agnostic_skills,install}.py`; full `tools/gate.sh` -> `gate: PASS (279 tests)`
