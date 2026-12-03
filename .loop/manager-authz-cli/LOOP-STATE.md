# Loop State: manager-authz-cli

Read this file first after a compaction or fresh session. Keep entries to 1 line.

- **Stage:** review
- **Gate:** OPEN
- **Branch:** `slice/manager-authz-cli`
- **Spec:** `docs/specs/manager-authz-cli.md`
- **Plan:** `.loop/manager-authz-cli/plan.md`
- **Quiet Gate:** `tools/gate.sh`

## Rulings (Binding)
- `R1: DB-backed AuthZ only — never trust HIVE_ROLE env; verify token via store.verify_worker_token() and read workers.role.`
- `R2: TurnRequest.role defaults to "builder" — keeps supervisor.py (SLICE-7) and mcp_server.py (SLICE-6) compatible until wired.`

## Progress Log
- `2026-12-03` initialized `manager-authz-cli` on `slice/manager-authz-cli` (Stage 1-2 spec & Goldfish alignment complete).
- `2026-12-03` Spec Gate OPEN; Stage 3 contract plan written to `.loop/manager-authz-cli/plan.md`; starting Stage 4 TDD build.
