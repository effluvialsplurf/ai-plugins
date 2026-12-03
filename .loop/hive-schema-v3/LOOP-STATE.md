# Loop State: hive-schema-v3

Read this file first after a compaction or fresh session. Keep entries to 1 line.

- **Stage:** review
- **Gate:** OPEN
- **Branch:** `slice/hive-schema-v3`
- **Spec:** `docs/specs/hive-schema-v3.md`
- **Plan:** `.loop/hive-schema-v3/plan.md`
- **Quiet Gate:** `tools/gate.sh`

## Rulings (Binding)
- R1: `PRAGMA user_version = 3`; NO `workers.team_id`, NO `review_flags.status` (`tech-plan.md` §2).
- R2: `add_worker` forbids reusing ANY existing worker name including `killed` (`T4`), rejects `killing`/`killed` parent (`INV-3`), keeps new kwargs optional/backward-compatible.

## Progress Log
- `2026-12-03` initialized `hive-schema-v3` (`SLICE-4`), wrote `docs/specs/hive-schema-v3.md` & `LOOP-STATE.md`.
- `2026-12-03` Spec Gate OPEN; wrote `.loop/hive-schema-v3/plan.md` and started Stage 4 build.
- `2026-12-03` C1 (`store.py` v3) + C2 (`test_store.py` 12/12 PASS); running full `tools/gate.sh`.
