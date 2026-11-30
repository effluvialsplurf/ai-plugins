# Loop State: supervisor-stream-alerts

Read this file first after a compaction or fresh session. Keep entries to 1 line.

- **Stage:** spec
- **Gate:** CLOSED
- **Branch:** `slice/supervisor-stream-alerts`
- **Spec:** `docs/specs/supervisor-stream-alerts.md`
- **Plan:** `.loop/supervisor-stream-alerts/plan.md` (pending)
- **Quiet Gate:** `tools/gate.sh --fast`

## Rulings (Binding)
- `R1`: `adapters.py` is untouched; supervisor keeps `start_turn`/`collect_turn` and mirrors stdout via `os.pread` on `proc._swarm_temp_files[0]` into `logs/<w>/turn-<turn_count+1>.jsonl` (`wb`, never renamed, keep newest 20) (`INV-4`).
- `R2`: `turn_timeout_sec` kwarg stays accepted-and-ignored (cli.py still passes it until `SLICE-7`); only `workers.timeout_sec`/`stall_timeout_sec` are enforced (`EDGE-9`, `RISK-3`).
- `R3`: 429 = `store.set_rate_limit(..., worker_name=)` only (no `turn_count++`, SID kept); every terminal path posts `system` message ending `@coordinator` (`BR-3`, `INV-5`).
- `R4`: v2 loop writes `"<pid> v2"` to `supervisor.lock` + stamps `meta.supervisor_version=2`; stale v1 daemon restarted only when no worker is `working`/`killing` (`INV-9`).

## Progress Log
- `2026-11-30` drafted `docs/specs/supervisor-stream-alerts.md` and Goldfish audit `.loop/supervisor-stream-alerts/goldfish-report.md`; awaiting Coordinator `done spec`/`done goldfish`
