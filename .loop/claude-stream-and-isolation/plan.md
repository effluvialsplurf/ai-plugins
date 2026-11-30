# Plan: claude-stream-and-isolation (SLICE-4)

Files: `plugins/swarmctl/scripts/swarmctl/adapters.py`, `plugins/swarmctl/scripts/tests/test_adapters.py` (+ spec/loop docs).
Budget: 2 commits (1 headroom for Stage 5), code+test <=520 LOC, py3.9+ stdlib. TDD: tests first each commit.

## Commit 1: StreamParser + write_empty_mcp_config
Signatures:
- `@dataclass StreamEvent(event_type, payload, session_id=None, activity=None, last_text=None, usage=None, cost_usd=None, duration_ms=None, is_error=False, rate_limited=False, rate_limit_reset=None)`
- `StreamParser.feed_chunk(chunk: str|bytes) -> list[StreamEvent]`; `StreamParser.finish() -> list[StreamEvent]`
- `write_empty_mcp_config(swarm_dir: str|Path) -> Path`
Invariants:
- Partial trailing line buffered across feeds; bytes decoded with incremental UTF-8 decoder (split multibyte safe).
- Corrupt/non-dict JSON lines skipped; buffer unaffected; `finish()` flushes unterminated final line.
- `usage` normalized to `input_tokens, output_tokens, cache_read_tokens, cache_write_tokens` (int).
- 429 detection: `rate_limit_event` w/ status rejected, or result `is_error` with `api_error_status==429`/"429"/"usage limit" text; reset from `resetsAt|resets_at|reset_at` (epoch s or ms, ISO str) or `|<epoch>` text suffix.
- MCP file: `<swarm_dir>/mcp/empty.json` == `{"mcpServers": {}}`, mode 0600 (dir 0700), atomic (tmp+`os.replace`), errors propagate (fail-closed).
Test assertions: split-chunk init -> session_id; split multibyte bytes; corrupt line skipped & later lines parsed; tool_use activity; text last_text; result usage/cost/duration/is_error; 429 event + reset (epoch/ms/ISO/pipe text); finish flushes; empty.json content+mode 0600; idempotent overwrite.

## Commit 2: ClaudeAdapter isolation + TurnRequest + prompt
Signatures:
- `TurnRequest(..., timeout_sec=900.0, allow_write: tuple[str,...]=(), allow_subagents: bool=False, swarm_dir: str="")`
- `ClaudeAdapter(binary="claude", *, help_probe: Callable[[str], str]|None=None)`; `.warnings: list[str]`
- `_validate_write_path(p) -> str` (ValueError); `_default_help_probe(binary)` (`claude --help`, 5s, stdin DEVNULL, "" on failure); help text cached per adapter.
Invariants (argv order): `-p --output-format {stream-json --verbose | json} [--resume..|--fork-session] [--model m] --strict-mcp-config --mcp-config <p> [--setting-sources user] <mode flags>`.
- `SWARMCTL_OUTPUT_FORMAT=json` -> `--output-format json`, no `--verbose`.
- mcp path = `<swarm_dir>/mcp/empty.json`; swarm_dir empty -> `<tempdir>/swarmctl-<uid>/mcp/empty.json` (documented in docstring).
- `--setting-sources user` only if help mentions it; else warning recorded once, no flag (graceful).
- readonly: `--permission-mode dontAsk --tools Read,Grep,Glob,Bash[,Write] --allowedTools Read,Grep,Glob,Bash(swarmctl post *),Bash(swarmctl read *)[,Write(<rel>)...]`; never plan/acceptEdits.
- write path rejects: empty, absolute, `..`, NUL/control, `* ? [ ] { } ( ) ,` , leading `~`, backslash; normalized (`./a//b` -> `a/b`).
- edit: `--permission-mode acceptEdits --tools Read,Edit,Write,Grep,Glob,Bash[,Agent] --allowedTools <same>`.
- unsafe: `--dangerously-skip-permissions` (plus isolation flags).
- `build_env`: `PATH = <adapters.py dir>/../bin : $PATH`; strips CLAUDECODE.
- `format_prompt_delta` adds one-line foreground-only + coordinator-owned `lean-runbook done`/`finish`.
- `_parse_output` handles stream-json (last result line) and single-line json.
Test assertions: update 3-mode argv test; B1..B7,B12; hostile settings (probe with/without flag); write-path rejects; stream-json/json `_parse_output`; env PATH; prompt text; v1 TurnRequest construction unchanged.
