# Goldfish Gate Report: claude-stream-and-isolation
- **Spec:** `docs/specs/claude-stream-and-isolation.md`
- **Scope Verification:** PASS — <=300 lines (spec is ~95 lines), tables over prose, cites all required invariants and requirements.
- **Symbol / Caller Audit:** PASS — Verified against all callers in `cli.py`, `mcp_server.py`, `supervisor.py`, `test_adapters.py`, and `test_supervisor.py`.

## Direct Symbol / Caller Audit Findings
1. **`TurnRequest` Callers:**
   - `plugins/swarmctl/scripts/swarmctl/cli.py:339`: Positional & keyword instantiation with v1 arguments.
   - `plugins/swarmctl/scripts/swarmctl/mcp_server.py:357`: Positional & keyword instantiation with v1 arguments.
   - `plugins/swarmctl/scripts/swarmctl/supervisor.py:257`: Keyword instantiation with v1 arguments.
   - `plugins/swarmctl/scripts/tests/test_adapters.py:25`: Keyword instantiation in `_make_req`.
   - `plugins/swarmctl/scripts/tests/test_supervisor.py:20`: Imports `TurnRequest`.
   - *Ruling:* Adding `allow_write: tuple[str, ...] = ()`, `allow_subagents: bool = False`, and `swarm_dir: str = ""` as defaulted optional attributes retains complete zero-breakage backwards compatibility.

2. **`format_prompt_delta` Callers:**
   - `supervisor.py:265`: `format_prompt_delta(w, msgs)`.
   - `test_adapters.py`: Tests prompt delta formatting.
   - *Ruling:* Injected guidance reinforces that sub-workers must execute in foreground and coordinate through the coordinator; `lean-runbook done` and `finish` are coordinator-owned.

3. **`ClaudeAdapter.build_command` Callers:**
   - `cli.py:339`, `mcp_server.py:357`, `supervisor.py`: Calls `build_command(req)`.
   - `test_adapters.py`: Unit tests asserting specific CLI flags.
   - *Ruling:* `build_command` now emits `--output-format stream-json --verbose` by default, but respects `SWARMCTL_OUTPUT_FORMAT=json` if set in environment. Switches `readonly` from `plan` to `dontAsk`, and adds empty MCP config flag `--strict-mcp-config --mcp-config <path>`.

4. **`StreamParser` Integration:**
   - New utility class to be consumed by `supervisor.py` in `SLICE-6`.
   - Must handle arbitrary streaming chunk boundaries, buffering trailing partial lines, and extracting `init` (session_id), `tool_use` (activity), `text` (summary), `result` (token usage, duration, cost), and rate limit notifications.

5. **`write_empty_mcp_config`:**
   - Writes `{"mcpServers":{}}` to `<swarm_dir>/mcp/empty.json` with `0600` permissions.
