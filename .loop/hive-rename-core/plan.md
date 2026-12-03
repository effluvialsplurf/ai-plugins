# Plan: hive-rename-core (SLICE-1, epic swarmctl-v3)

Spec: `docs/specs/hive-rename-core.md` (D1..D10, §5 coupling matrix). Gate: `tools/gate.sh` (full) after C3.

## Invariants
- `EPIC.md` never modified/committed. No push. No `lean-runbook done/finish`.
- Config key `"swarmctl"`, `SWARMCTL_*` env, `CONFIG_HINT`, localStorage keys, `install.sh` unchanged (SLICE-2).
- bin name == package dir (`hivectl`) so `install.sh` stays name-agnostic.

## C1 — moves (+ docs)
- `git mv plugins/swarmctl plugins/hive`; `scripts/swarmctl`->`scripts/hivectl`; `scripts/bin/swarmctl`->`scripts/bin/hivectl`; `skills/swarmctl`->`skills/hive`.
- Add spec + `.loop/hive-rename-core/{plan,LOOP-STATE}.md`. No content edits.

## C2 — mechanical rename inside plugins/hive
- `plugin.json`: name `hive`, version `0.4.0`, mcp key `hive`, command `.../bin/hivectl`.
- All `swarmctl.` module/import/`-m` refs -> `hivectl`; argparse `prog="hivectl"`; MCP serverInfo `hive`; adapter allowlist/prompt `hivectl post|read`; user hints `swarmctl init/resume` -> `hivectl`.
- Prefixes: `.swarm`->`.hive`, `swarm/<sid>/<w>`->`hive/...`, `refs/swarm-rescue`->`refs/hive-rescue`, tempdir `hivectl-<uid>`.
- Tests in `plugins/hive/scripts/tests/` updated mechanically (keep `parents[4]` literal).
- SKILL.md frontmatter `name: hive` only if tools tests stay consistent.

## C3 — tools/gate wiring
- `marketplace.json`: hive 0.4.0, `./plugins/hive`.
- `gate.sh` suite path; `bump_version.py` skip removed plugin dirs (TDD test first, mutation-checked); `check_agnostic.py` dual allowlist.
- Minimal path/name edits: `tools/test_{gate,layout,bump_version,agnostic_skills,install}.py`.

## Verify
- `tools/gate.sh` PASS, tests >= 230; `git status` clean; `grep swarmctl` in plugins/hive py leaves only D6 items.
