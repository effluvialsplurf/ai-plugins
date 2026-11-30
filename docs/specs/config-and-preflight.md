# Spec: config-and-preflight (SLICE-1 of `swarmctl-v2`)

Source: `docs/designs/swarmctl-v2/{design,tech-plan,spec}.md`. Files: `plugins/swarmctl/scripts/swarmctl/config.py`, `plugins/swarmctl/scripts/tests/test_config.py` only. Size: 2 commits / ~360 LOC. Python 3.9+ stdlib, no network.

## Covers
| ID | Meaning | Proof (test) |
|---|---|---|
| `BR-1` | Shared config declares enabled CLIs, role models, `review_policy`; unconfigured CLIs hard-fail <2s with hint | layering, preflight tests |
| `RISK-2` / `INV-1` | Unconfigured/unauth runner never spawns | `preflight_runner` raises before any side effect |
| `CUJ-1` | No config -> setup writes v1 JSON; same-family fallback, no Codex | setup + seat tests |
| `EDGE-1` | `codex` unconfigured -> hard-fail <2s + hint; `strict-cross-vendor` same | preflight + strict seat tests |

## Shared Contracts (published; signatures in tech-plan §2)
| Symbol | Signature | Behavior |
|---|---|---|
| `load_config` | `(repo, cli=None, *, home=None) -> dict` | Deep-merge `DEFAULT < ~/.config/ai-plugins/config.json < <repo>/.ai-plugins.json < cli`; `cli` is a partial dict in config shape. Missing files OK. Malformed JSON or bad `version` -> `ConfigError` naming the file. Returns new dict (no shared mutation). |
| `save_user_config` | `(cfg, *, home=None) -> Path` | Validates, writes `~/.config/ai-plugins/config.json` atomically (tmp + `os.replace`), file `0600`, dir created. |
| `preflight_runner` | `(runner, cfg, *, which=shutil.which, home=None, clock=time.monotonic) -> None` | Checks in order: known runner; `cfg.runners[runner].enabled` is true; `which(binary)` found; local auth file present (if runner has one). Raises `PreflightError(runner, reason, hint)`; hint always contains `swarmctl config`. No subprocess, no network. |
| `resolve_review_seat` | `(cfg, role, builder_runner, *, which=..., home=...) -> ReviewSeat` | See policy table. `ReviewSeat(runner, model, same_family_fallback)` is a frozen dataclass. |
| `run_interactive_setup` | `(stdin, stdout, *, which=..., home=None) -> dict` | Prompts via the injected streams; saves via `save_user_config`; returns cfg. EOF/blank input takes defaults. |

## Defaults and tables
| Item | Value |
|---|---|
| Claude-only default | `version 1`, `default_runner claude`, `review_policy cross-vendor-if-available`, `runners {claude: enabled}` (others absent == disabled), roles/swarmctl block exactly as tech-plan §2 |
| Runner -> binary / auth file | `claude -> claude / none` (local login not checkable offline); `codex -> codex / ~/.codex/auth.json`; `gemini -> gemini / none`; `opencode -> opencode / none`; `custom -> env SWARMCTL_CUSTOM_CMD first token / none` |
| Known runners | keys of adapters `RUNNER_TEMPLATES` plus `claude` (duplicated as a constant; no import of adapters, avoids cycle with SLICE-4) |

| `review_policy` | Behavior |
|---|---|
| `cross-vendor-if-available` | First enabled runner `!= builder_runner` (stable order: claude, codex, gemini, opencode, custom) that passes preflight; else `builder_runner`, `same_family_fallback=True`. Model = `roles[role].model` if that role's runner matches, else runner `default_model`. |
| `same-family-ok` | `roles[role]` runner/model, `same_family_fallback=False`. |
| `strict-cross-vendor` | As first, but `RuntimeError` (hint `swarmctl config`) if none. |
| unknown value | `ConfigError` at load/validate time |

## Invariants
| ID | Invariant |
|---|---|
| `INV-1` | `preflight_runner` is pure local checks; preflight completes <2s (test with injected `which`, asserts 0 subprocess/socket via patching `socket.socket` and `subprocess.Popen` to raise) |
| C-1 | Precedence strictly CLI > repo > user > default; dict keys deep-merged, scalars/lists replaced |
| C-2 | Never reads or writes anything outside `home` / `repo` passed in; tests use tmp dirs only |
| C-3 | A disabled-by-default runner (e.g. codex) is never enabled implicitly by auth file presence (opt-in) |
| C-4 | Saved JSON round-trips through `load_config` unchanged |

## Edge cases
| Case | Result |
|---|---|
| No files at all | Claude-only default |
| Repo file sets `runners.codex.enabled=true`, no `codex` binary | `PreflightError` "not found on PATH" + hint |
| codex enabled + binary, no `~/.codex/auth.json` | `PreflightError` "not authenticated" + hint |
| Unknown runner name | `PreflightError` listing known runners |
| Non-object JSON / invalid JSON | `ConfigError` w/ path |
| Setup stdin: `y` for codex, then codex preflight fails | Saved with codex enabled but warning line printed to stdout (user opted in; hard-fail happens at use) |
| Setup with no TTY / EOF | Defaults saved (Claude-only) |

## Out of scope
CLI `swarmctl config` command and `add --runner` wiring (SLICE-7), `install.sh --configure` (SLICE-10), docs routing (SLICE-9), adapter changes.

## Gate
`tools/gate.sh --fast` PASS; baseline 178 tests plus new `test_config.py` tests.
