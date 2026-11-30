# Goldfish Report: config-and-preflight (manual verification; run_workflow denied by permission prompt timeout)
Verified directly against repo: adapters.py RUNNER_TEMPLATES = {codex, opencode, gemini, custom}; claude via ClaudeAdapter; SWARMCTL_CUSTOM_CMD read at adapters.py:234; cli.py has no config code (no conflict); tests import via sys.path insert of scripts/ (spec files match); spec 90 lines.
Open items (non-blocking, spec chose defaults):
1. `load_config(repo)` has no CLI arg in the contract; spec adds optional `cli=None` kwarg (compatible).
2. Contract omits injectable `which/home/clock`; added as keyword-only (compatible). clock accepted for preflight 2s budget assertion.
3. Claude/gemini/opencode have no checkable local auth offline -> only enabled+which. Only codex checks ~/.codex/auth.json.
4. Env vars (e.g. XDG_CONFIG_HOME) ignored; path is fixed ~/.config/ai-plugins/config.json per design.
5. config.py duplicates the runner-name list instead of importing adapters (avoids SLICE-4 cycle).
