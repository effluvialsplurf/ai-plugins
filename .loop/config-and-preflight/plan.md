# Plan: config-and-preflight
Commits: (1) config.py load/save/validate/preflight + tests; (2) review seat + interactive setup + tests.
## Signatures
- `class ConfigError(ValueError)`; `class PreflightError(RuntimeError)(runner, reason, hint)`
- `default_config() -> dict`; `validate_config(cfg) -> dict`
- `load_config(repo, cli=None, *, home=None) -> dict`; `save_user_config(cfg, *, home=None) -> Path`
- `preflight_runner(runner, cfg, *, which=shutil.which, home=None, clock=time.monotonic) -> None`
- `@dataclass(frozen) ReviewSeat(runner, model, same_family_fallback)`; `resolve_review_seat(cfg, role, builder_runner, *, which, home)`
- `run_interactive_setup(stdin, stdout, *, which, home) -> dict`
## Invariants
Precedence CLI>repo>user>default; deep-merge dicts; preflight no subprocess/socket; hint contains `swarmctl config`; save is 0600 atomic; round-trip.
## Tests
default when empty; each layer overrides; deep merge; bad JSON -> ConfigError; save/load roundtrip + mode 0600; preflight: disabled, missing binary, codex no auth, ok, unknown, no Popen/socket, elapsed<2s; seat: 3 policies, fallback, strict raises; setup: EOF defaults, codex y, blank.
