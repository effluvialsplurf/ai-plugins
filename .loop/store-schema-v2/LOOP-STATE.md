# Loop State: store-schema-v2

Read this file first after a compaction or fresh session. Keep entries to 1 line.

- **Stage:** review
- **Gate:** OPEN
- **Branch:** `slice/store-schema-v2`
- **Spec:** `docs/specs/store-schema-v2.md`
- **Plan:** `.loop/store-schema-v2/plan.md`
- **Quiet Gate:** `tools/gate.sh --fast`

## Rulings (Binding)
- `R1`: Additive `user_version=2` migration inside `BEGIN IMMEDIATE` preserving v1 `CHECK` constraints (`ADR-5`, `INV-9`).
- `R2`: 48-char `WORKER_NAME_RE`/`MENTION_RE` (`{0,47}`); `_public_worker()` strips `worker_token` & `transcript_seed`; `get_worker_internal()` & `get_worker()` keep full row for v1 compatibility (`INV-7`, `EDGE-7`).
- `R3`: `worker_usage_totals` SQL view aggregates `turn_usage`; `set_rate_limit()` pauses `claim_runnable_workers()` until `clear_rate_limit()` (`BR-3`, `BR-6`).

## Progress Log
- `2026-11-30` initialized `store-schema-v2` on `slice/store-schema-v2` and drafted `docs/specs/store-schema-v2.md`
- `2026-11-30` completed `done spec` and Stage 2 Goldfish audit (`.loop/store-schema-v2/goldfish-report.md`); approved by `@coordinator` (`done goldfish`)
- `2026-11-30` drafted `.loop/store-schema-v2/plan.md` (`done plan`) and implemented C1 + C2 (`done build`) with `tools/gate.sh --fast` PASS
