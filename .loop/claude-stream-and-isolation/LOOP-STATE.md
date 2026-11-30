# Loop State: claude-stream-and-isolation

Read this file first after a compaction or fresh session. Keep entries to 1 line.

- **Stage:** build (implemented; awaiting coordinator `done build`)
- **Gate:** OPEN
- **Branch:** `slice/claude-stream-and-isolation`
- **Spec:** `docs/specs/claude-stream-and-isolation.md`
- **Plan:** `.loop/claude-stream-and-isolation/plan.md`
- **Quiet Gate:** `tools/gate.sh --fast`

## Rulings (Binding)
- `R1`: `TurnRequest` optional fields with default values maintain full backwards compatibility for v1 callers in `cli.py`, `mcp_server.py`, `supervisor.py`.
- `R2`: `readonly` replaces `--permission-mode plan` with `dontAsk` + scoped `--tools` + `--allowedTools` (`BR-2`, `INV-2`).
- `R3`: `StreamParser` parses incremental `stream-json` chunks, buffers incomplete trailing lines, extracts session_id, tool_use activities, usage, and handles 429 rate-limits (`INV-4`).
- `R4`: `write_empty_mcp_config` writes `{"mcpServers":{}}` with `0600` permissions (`INV-3`).

## Progress Log
- `2026-11-30` branched `slice/claude-stream-and-isolation` from `epic/swarmctl-v2` and started runbook.
- `2026-11-30` drafted spec `docs/specs/claude-stream-and-isolation.md` and performed goldfish codebase audit.
- `2026-11-30` built StreamParser/write_empty_mcp_config (d117c5b) and ClaudeAdapter isolation (commit 2); gate PASS.
