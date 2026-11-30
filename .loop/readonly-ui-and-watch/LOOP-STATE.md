# Loop State: readonly-ui-and-watch

Read this file first after a compaction or fresh session. Keep entries to 1 line.

- **Stage:** review
- **Gate:** OPEN
- **Branch:** `slice/readonly-ui-and-watch`
- **Spec:** `docs/specs/readonly-ui-and-watch.md`
- **Plan:** `.loop/readonly-ui-and-watch/plan.md`
- **Quiet Gate:** `tools/gate.sh --fast`

## Rulings (Binding)
- `R1`: Open `board.db` strictly via `sqlite3.connect(f"file:{quote(db_path)}?mode=ro", uri=True)` (`PRAGMA query_only=ON`, never `SwarmStore`) and check `PRAGMA user_version >= 2` (`503` JSON in `ui.py`, `SchemaVersionError` in `watch.py` on v1 DBs) (`EPIC.md D2`, `INV-8`).
- `R2`: `ui.py` enforces loopback-only bind (`127.0.0.1`/`::1`/`localhost`), `GET`/`HEAD` only (`405` otherwise), strict `Host` header (`<loopback>:<bound_port>` -> `403`), constant-time token check (`?token=` or `X-Swarm-Token` -> `403`), zero CORS headers, CSP + `Referrer-Policy: no-referrer`, and strips `worker_token` & `transcript_seed` (`ADR-4`, `BR-5`, `INV-8`, `EDGE-6`).
- `R3`: `/api/snapshot` supports per-worker `log_offsets` (`{turn, offset}` turn-rollover reset), >64 KB line skip (`truncated` event), 200-message cap on `since=0`, and per-worker log error isolation; `watch.py::run_watch` uses `tail=True` (`BR-5`, `CUJ-5`).

## Progress Log
- `2026-11-30` initialized `readonly-ui-and-watch` on `slice/readonly-ui-and-watch` and drafted `docs/specs/readonly-ui-and-watch.md`
- `2026-11-30` completed `done spec` and Stage 2 Goldfish audit (`.loop/readonly-ui-and-watch/goldfish-report.md`); approved by `@coordinator` (`done goldfish`)
- `2026-11-30` drafted `.loop/readonly-ui-and-watch/plan.md` (`done plan`) and implemented C1 (`ui.py`) + C2 (`watch.py`) with `tools/gate.sh --fast` PASS
- `2026-11-30` resolved Stage 5 cross-family critic findings (H1–H4, M5–M9) in C3 with `tools/gate.sh --fast` PASS
