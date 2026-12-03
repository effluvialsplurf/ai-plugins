# Contract Plan: `hive-repo-tools-docs` (`SLICE-3`)

- **Spec:** `docs/specs/hive-repo-tools-docs.md`
- **Branch:** `slice/hive-repo-tools-docs`
- **Budget:** 2 commits, <=320 LOC

## Commit 1: `test(tools): update agnostic tests + deep-review/build-loop hivectl refs & patch bumps`
1. `tools/test_check_agnostic.py`:
   - Rename `test_swarmctl_gets_no_model_id_exemption` → `test_hive_gets_no_model_id_exemption` and point fixture paths to `plugins/hive/skills/s/SKILL.md` and `plugins/hive/agents/a.md`.
2. `plugins/build-loop/scripts/codex-review.sh`:
   - Lines `46, 49, 54, 58, 61, 66`: replace `'swarmctl config'` with `'hivectl config'`.
3. `plugins/build-loop/skills/build-loop/SKILL.md`:
   - Lines `28, 31`: replace `swarmctl config` with `hivectl config`.
4. `plugins/deep-review/skills/deep-review/SKILL.md`:
   - Lines `58, 60, 67`: replace `swarmctl` / `swarmctl config` with `hivectl` / `hivectl config`.
5. `tools/test_agnostic_skills.py`:
   - Line `147` (`test_v2_config_routing_and_coordinator_done_documented`): check `any(f"{cmd} {sub}" in swarm_skill for cmd in ("hivectl", "swarmctl"))` for `("config", "ui", "watch", "inspect", "resume")` so it passes both now and after `SLICE-11`.
   - Lines `200, 207, 214, 221` (`test_codex_review_sh_fails_fast_when_codex_disabled_in_config`): assert `"hivectl config"` in `res.stderr`.
   - Keep `command -v swarmctl` and `lean-runbook` `` `swarmctl` `` assertions untouched until `SLICE-11`.
6. Version bumps via `python3 tools/bump_version.py <plugin> patch`:
   - `deep-review`: `0.3.1` → `0.3.2` (`plugins/deep-review/.claude-plugin/plugin.json` + `.claude-plugin/marketplace.json`).
   - `build-loop`: `0.3.1` → `0.3.2` (`plugins/build-loop/.claude-plugin/plugin.json` + `.claude-plugin/marketplace.json`).
- **Verify C1:** `python3 -m unittest tools/test_agnostic_skills.py tools/test_check_agnostic.py tools/test_bump_version.py` + `python3 tools/bump_version.py --check --check-changed`.

## Commit 2: `docs(repo): rebrand README, PORTABILITY, CONVERSION-PROMPTS, and guide.html to Hive/hivectl`
1. `README.md`: update `plugins/hive/`, `hive@ai-plugins`, `hivectl` CLI/shim, `hive` plugin table row, `--only hive`, `hivectl mcp`.
2. `docs/PORTABILITY.md`: update `plugins/hive`, `scripts/bin/hivectl`, `hivectl mcp`, `skills/hive/SKILL.md`, `--only hive`, `hive`'s `mcpServers`.
3. `docs/CONVERSION-PROMPTS.md`: update `hive`, `hivectl` shims, `plugins/hive`, `hive@ai-plugins`, and `{{PLUGINS}}` examples.
4. `docs/guide.html`: update `hive` / `hivectl` / `.hive/` / `hive@ai-plugins` / `plugins/hive/` across headings, tables, SVG tier label, and CLI parity reference.
5. Include `docs/specs/hive-repo-tools-docs.md` & `.loop/hive-repo-tools-docs/{plan,LOOP-STATE}.md`.
- **Verify C2:** `tools/gate.sh` (`gate: PASS`, `>=279` tests) and `python3 tools/bump_version.py --check --check-changed`.
