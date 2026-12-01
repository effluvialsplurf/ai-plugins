# Spec: claude-stream-and-isolation (SLICE-4 of `swarmctl-v2`)

Files: `plugins/swarmctl/scripts/swarmctl/adapters.py`, `plugins/swarmctl/scripts/tests/test_adapters.py` ONLY.
Size budget: <=3 commits, <=520 LOC across slice.
Traceability: `BR-2`, `BR-6`, `RISK-1`, `RISK-6`, `RISK-9`, `RISK-11`, `INV-2`..`INV-4`, `CUJ-2`, `CUJ-6`, `EDGE-2`, `EDGE-7`.

## 1. Scope / Out of Scope
| In | Out |
|---|---|
| `StreamParser`: incremental JSONL parser (`feed_chunk()`, `finish()`), partial line buffering across ticks, error recovery | `supervisor.py` loop integration (`SLICE-6`) |
| `write_empty_mcp_config(swarm_dir)`: writes `{"mcpServers":{}}` at `<swarm_dir>/mcp/empty.json` (`0600`) | MCP server stdio serving (`SLICE-8`) |
| `ClaudeAdapter`: `stream-json` (`SWARMCTL_OUTPUT_FORMAT=json` escape hatch), `--strict-mcp-config --mcp-config`, probe for `--setting-sources`/`--settings` | CLI flag parsing (`SLICE-7`) |
| `readonly` guardrails: `--permission-mode dontAsk`, `--tools Read,Grep,Glob,Bash` (+`Write` only if `allow_write`), strict `--allowedTools` | `worktree.py` branch creation (`SLICE-3`) |
| `edit` guardrails: `--permission-mode acceptEdits`, `--tools Read,Edit,Write,Grep,Glob,Bash` (+`Agent` only if `allow_subagents=True`), unrestricted `Bash` | Store schema / migrations (`SLICE-2`) |
| `TurnRequest` optional kwargs: `allow_write=()`, `allow_subagents=False`, `swarm_dir=""` | Config layer loading (`SLICE-1`) |
| `format_prompt_delta()`: enforce foreground-only execution, coordinator-owned `done`/`finish` | Skill markdown rewrites (`SLICE-9`) |

## 2. Findings from Codebase Inspection (Goldfish Verification)
| # | Fact | Consequence / Design Choice |
|---|---|---|
| F1 | `TurnRequest` constructed at `cli.py:339`, `mcp_server.py:357`, `supervisor.py:257`, `test_adapters.py:25`, `test_supervisor.py:20`. | All new fields (`allow_write: tuple[str, ...] = ()`, `allow_subagents: bool = False`, `swarm_dir: str = ""`) MUST be optional with backwards-compatible defaults. |
| F2 | `ClaudeAdapter.build_env()` sets `SWARMCTL_*` env vars. | Prepend `plugins/swarmctl/scripts/bin` to `PATH` so `swarmctl` binary is found directly by Claude bash calls (`BR-6`, `INV-3`). |
| F3 | `ClaudeAdapter` in v1 used `--permission-mode plan` for `readonly`. | `plan` mode blocks `Bash(swarmctl post/read)` and tool output (`RISK-1`). Must switch to `dontAsk` with explicit `--tools` and `--allowedTools` (`BR-2`, `INV-2`). |
| F4 | In `readonly`, `--allow-write` paths must be validated. | Absolute paths and path traversal (`..`) MUST raise `ValueError` immediately (`EDGE-2`). Relative paths normalized and appended to tools and allowed rules. |
| F5 | `ClaudeAdapter` probes `claude --help` for isolation flags. | Newer Claude CLI versions support `--setting-sources ""` or `--settings ""`. Probe once and cache; allow injecting probe helper for deterministic test isolation. |
| F6 | Existing `test_adapters.py` has 10 tests expecting v1 `ClaudeAdapter.build_command()` outputs. | Update tests to assert new flags (`stream-json`, `--strict-mcp-config`, `dontAsk`, etc.) while ensuring `SWARMCTL_OUTPUT_FORMAT=json` escape hatch works. |

## 3. Contract Specifications

### 3.1 `StreamParser`
```python
@dataclass
class StreamEvent:
    event_type: str  # "init", "tool_use", "text", "result", "rate_limit", "error", "raw"
    payload: dict[str, Any]
    session_id: str | None = None
    activity: str | None = None
    last_text: str | None = None
    usage: dict[str, int] | None = None
    cost_usd: float | None = None
    duration_ms: float | None = None
    is_error: bool = False
    rate_limited: bool = False
    rate_limit_reset: float | None = None

class StreamParser:
    def __init__(self) -> None: ...
    def feed_chunk(self, chunk: str) -> list[StreamEvent]: ...
    def finish(self) -> list[StreamEvent]: ...
```

### 3.2 `write_empty_mcp_config`
```python
def write_empty_mcp_config(swarm_dir: str | Path) -> Path:
    # Creates <swarm_dir>/mcp/empty.json with {"mcpServers": {}}, mode 0600
    ...
```

### 3.3 `ClaudeAdapter`
```python
class ClaudeAdapter(BaseAdapter):
    def __init__(self, binary: str = "claude", *, help_probe: Callable[[str], str] | None = None) -> None: ...
    def build_command(self, req: TurnRequest) -> list[str]: ...
    def build_env(self, req: TurnRequest) -> dict[str, str]: ...
```

## 4. Behaviour & Traceability Matrix
| ID | Input / Scenario | Expected Behavior | Covers |
|---|---|---|---|
| B1 | `readonly` TurnRequest without `allow_write` | `--permission-mode dontAsk --tools Read,Grep,Glob,Bash --allowedTools Read,Grep,Glob,Bash(swarmctl post *),Bash(swarmctl read *)` | `BR-2`, `RISK-1`, `INV-2` |
| B2 | `readonly` with `allow_write=("docs/specs/a.md",)` | Adds `Write` to `--tools` and `Write(docs/specs/a.md)` to `--allowedTools` | `BR-2`, `CUJ-2`, `INV-2` |
| B3 | `readonly` with `allow_write=("../escape.md",)` | Raises `ValueError` (`..` detected) | `EDGE-2`, `INV-2` |
| B4 | `readonly` with `allow_write=("/etc/hosts",)` | Raises `ValueError` (absolute path detected) | `EDGE-2`, `INV-2` |
| B5 | `edit` TurnRequest without subagents | `--permission-mode acceptEdits --tools Read,Edit,Write,Grep,Glob,Bash`, unrestricted `Bash` | `BR-2`, `RISK-9`, `INV-2` |
| B6 | `edit` TurnRequest with `allow_subagents=True` | Adds `Agent` to `--tools` | `RISK-9`, `INV-2` |
| B7 | `SWARMCTL_OUTPUT_FORMAT=json` set | Falls back to `--output-format json` | Rollback escape hatch |
| B8 | `StreamParser.feed_chunk()` split lines | Incomplete line buffered, parsed upon receiving newline | `RISK-6`, `INV-4` |
| B9 | `StreamParser.feed_chunk()` with corrupt line | Corrupt JSON line ignored without crashing | `INV-4` |
| B10 | `StreamParser` 429 event | Emits event with `rate_limited=True` and reset timestamp | `BR-3`, `RISK-6`, `INV-4` |
| B11 | `write_empty_mcp_config` | Creates `empty.json` with permissions `0600` | `BR-6`, `RISK-11`, `INV-3` |
| B12 | `ClaudeAdapter.build_env` | Sets `PATH` prepending `plugins/swarmctl/scripts/bin`, strips `CLAUDECODE` | `BR-6`, `INV-3` |
