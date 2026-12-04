"""CUJ-4 / CUJ-7 / INV-2 / INV-9 / INV-10 / BR-7 for agnostic skills and shared v2 config routing."""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LR = ROOT / "plugins/lean-runbook"
RUNBOOK = LR / "skills/lean-runbook/scripts/runbook.py"
FORBIDDEN = re.compile(
    r"~/\.gemini|CLAUDE_PLUGIN_ROOT|PLUGIN_DATA|gemini-\d|gemini-[a-z]+-|claude-(?:opus|sonnet|haiku|sub)|gpt-\w|"
    r"\b(?:Argon|Neon)\b|swarm\(|swarm_pane|/teamwork|invoke_subagent|run_workflow|"
    r"\b(?:gemini|claude|opus|sonnet|haiku|gpt|codex|flash|o3|o4)\b|\.gemini/|\.claude/|"
    r"subagent_type|run_command|write_to_file|mcp__|\b(?:Task|Agent) tool\b", re.I)
ALLOWED = re.compile(r"harness-[\w-]+\.md|Claude Code")
PROBE = re.compile(r"--version|command\s+-v\s+(?!hivectl\b)|`\s*(?:which|type)\s+\S|^\s*\$?\s*(?:which|type)\s+\S", re.M)
ROLES = ("planner", "builder", "reviewer", "explorer", "orchestrator")


def core_files():
    files = [*LR.glob("skills/*/SKILL.md"), *LR.glob("skills/*/templates/*.md"), *LR.glob("rules/*.md"),
             *(p for p in LR.glob("skills/*/references/*.md") if not p.name.startswith(("harness-", "version-")))]
    assert len(files) >= 10, files
    return files


def runbook_module():
    spec = importlib.util.spec_from_file_location("runbook_under_test", RUNBOOK)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class AgnosticSkillTests(unittest.TestCase):
    def test_core_text_has_no_provider_ids_or_install_paths(self):
        hits = [f"{f.relative_to(ROOT)}:{n}: {m.group(0)}" for f in core_files()
                for n, line in enumerate(f.read_text().splitlines(), 1) for m in FORBIDDEN.finditer(ALLOWED.sub("", line))]
        self.assertEqual(hits, [])

    def test_next_guidance_is_harness_neutral_for_every_stage(self):
        mod = runbook_module()
        for i in range(len(mod.STAGES) + 1):
            text = mod.next_guidance({"slug": "s", "done": list(mod.STAGES[:i])})
            self.assertTrue(text)
            self.assertIsNone(FORBIDDEN.search(text), (i, text))
            self.assertNotIn("workflows/", text, (i, text))
        # Also verify design_check.py::next_guidance() across every design stage
        dc_path = LR / "skills/lean-design/scripts/design_check.py"
        spec = importlib.util.spec_from_file_location("design_check_under_test", dc_path)
        dc = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = dc
        spec.loader.exec_module(dc)
        for i in range(len(dc.STAGES) + 1):
            text = dc.next_guidance({"slug": "s", "done": list(dc.STAGES[:i])})
            self.assertTrue(text)
            self.assertIsNone(FORBIDDEN.search(text), (i, text))
            self.assertNotIn("native swarm", text.lower(), (i, text))

    def test_skill_names_five_roles_and_four_tier_ladder(self):
        text = (LR / "skills/lean-runbook/SKILL.md").read_text()
        for role in ROLES:
            self.assertRegex(text, rf"`{role}`")
        for tier in ("native swarm", "`hivectl`", "native subagents", "fresh sessions"):
            self.assertIn(tier, text)
        tiers = ("native swarm", "`hivectl`", "native subagents", "fresh sessions")
        ladder = text[text.index("native swarm") - 8:]
        pos = [ladder.index(t) for t in tiers]
        self.assertEqual(pos, sorted(pos))
        roles_sentence = re.search(r"five abstract roles:(.*?)\.(?:\s|$)", text, re.S).group(1)
        for role in ROLES:
            self.assertIn(f"`{role}`", roles_sentence)

    def test_no_runtime_probe_in_any_core_file(self):
        for f in core_files():
            self.assertIsNone(PROBE.search(f.read_text()), f)

    def test_shim_fallback_is_followable_before_first_start(self):
        for skill, script, extra in (("lean-runbook", "runbook.py", "references/harness-claude.md"),
                                     ("lean-design", "design_check.py", None)):
            self.assertTrue((LR / f"skills/{skill}/scripts/{script}").is_file())
            for f in [LR / f"skills/{skill}/SKILL.md"] + ([LR / f"skills/lean-runbook/{extra}"] if extra else []):
                text = f.read_text()
                self.assertIn(f"scripts/{script}", text, f)
                self.assertRegex(text, r"(?i)once a feature is active", f)

    def test_review_fixes_in_core_text(self):
        skill = (LR / "skills/lean-runbook/SKILL.md").read_text()
        row = next(l for l in skill.splitlines() if l.startswith("| 5 |"))
        self.assertRegex(row, r"(?i)families match")
        self.assertIn("branch-review.md", row)
        self.assertRegex(row, r"(?i)never claim cross-family")
        self.assertIn("§2-4", skill)
        self.assertNotIn("in this plugin", (LR / "skills/lean-design/references/goldfish-review.md").read_text())
        self.assertNotIn("Critic:", (LR / "skills/lean-runbook/templates/epic-ledger.md").read_text())
        self.assertIn("${CLAUDE_PLUGIN_ROOT}/skills/lean-runbook/scripts/runbook.py",
                      (LR / "skills/lean-runbook/references/harness-claude.md").read_text())

    def test_core_skill_links_each_harness_adapter(self):
        text = (LR / "skills/lean-runbook/SKILL.md").read_text()
        for name in ("claude", "antigravity", "generic"):
            self.assertIn(f"](./references/harness-{name}.md)", text, name)

    def test_only_runtime_probe_is_command_v_hivectl(self):
        for f in LR.glob("skills/*/SKILL.md"):
            probes = re.findall(r"command -v ([\w-]+)", f.read_text())
            self.assertTrue(set(probes) <= {"hivectl"}, (f, probes))
        self.assertIn("command -v hivectl", (LR / "skills/lean-runbook/SKILL.md").read_text())

    def test_harness_references_exist_and_skill_links_resolve(self):
        for name in ("antigravity", "claude", "generic"):
            self.assertTrue((LR / f"skills/lean-runbook/references/harness-{name}.md").is_file(), name)
        for f in [*LR.glob("skills/*/SKILL.md"), *LR.glob("skills/*/references/*.md"), *LR.glob("rules/*.md")]:
            for target in re.findall(r"\]\((\./[^)#]+|\.\./[^)#]+)\)", f.read_text()):
                self.assertTrue((f.parent / target).exists(), f"{f.relative_to(ROOT)} -> {target}")
        self.assertIn("harness-antigravity.md", (LR / "rules/AGENTS.md").read_text())

    def test_referenced_commands_and_env_vars_exist(self):
        src = RUNBOOK.read_text() + (LR / "skills/lean-design/scripts/design_check.py").read_text()
        for f in LR.glob("skills/*/SKILL.md"):
            text = f.read_text()
            for var in set(re.findall(r"\b[A-Z][A-Z_]*_DATA\b", text)):
                self.assertIn(var, src, var)
            cmds = set(re.findall(r"`(?:lean-runbook|lean-design) (start|status|done|skip|finish|init|check)\b", text))
            self.assertTrue(cmds, f"expected shim commands in {f.relative_to(ROOT)}")
            for cmd in cmds:
                self.assertIn(f'"{cmd}"', src, cmd)
        self.assertTrue((LR / "bin/lean-runbook").is_file() and (LR / "bin/lean-design").is_file())

    def test_all_agents_keep_model_inherit(self):
        agents = sorted(ROOT.glob("plugins/*/agents/*.md"))
        self.assertGreaterEqual(len(agents), 4, agents)
        for agent_file in agents:
            fm = re.match(r"---\n(.*?\n)?---", agent_file.read_text(), re.S)
            self.assertIsNotNone(fm, agent_file)
            models = re.findall(r"^model:\s*(.*?)\s*$", fm.group(1) or "", re.M)
            self.assertTrue(models and re.sub(r"\s+#.*$", "", models[-1]).strip("\"'") == "inherit", agent_file)

    def test_v2_config_routing_and_coordinator_done_documented(self):
        swarm_skill = (ROOT / "plugins/hive/skills/hive/SKILL.md").read_text()
        for subcmd in ("config", "ui", "watch", "inspect", "resume"):
            self.assertIn(f"hivectl {subcmd}", swarm_skill, subcmd)
        for token in ("--role", "--review-for", "--branch", "--detach", "--timeout", "--allow-write",
                      "--allow-subagents", "~/.config/ai-plugins/config.json", ".ai-plugins.json"):
            self.assertIn(token, swarm_skill, token)
        claude_ref = (LR / "skills/lean-runbook/references/harness-claude.md").read_text()
        generic_ref = (LR / "skills/lean-runbook/references/harness-generic.md").read_text()
        lr_skill = (LR / "skills/lean-runbook/SKILL.md").read_text()
        ld_skill = (LR / "skills/lean-design/SKILL.md").read_text()
        dr_skill = (ROOT / "plugins/deep-review/skills/deep-review/SKILL.md").read_text()
        bl_skill = (ROOT / "plugins/build-loop/skills/build-loop/SKILL.md").read_text()
        for doc in (claude_ref, generic_ref, lr_skill):
            self.assertIn("--resolve-seat", doc)
            self.assertIn("~/.config/ai-plugins/config.json", doc)
            self.assertRegex(doc, r"(?i)coordinator owns|only the `orchestrator` runs")
            self.assertRegex(doc, r"(?i)structured handoff")
            self.assertRegex(doc, r"(?i)consolidat")
        for doc in (ld_skill, dr_skill, bl_skill):
            self.assertIn("~/.config/ai-plugins/config.json", doc)
            self.assertIn("review_policy", doc)

    def test_mcp_first_cursor_load_budget_and_single_vendor_docs(self):
        hive_skill = (ROOT / "plugins/hive/skills/hive/SKILL.md").read_text()
        claude_ref = (LR / "skills/lean-runbook/references/harness-claude.md").read_text()
        lr_skill = (LR / "skills/lean-runbook/SKILL.md").read_text()
        goldfish_ref = (LR / "skills/lean-design/references/goldfish-review.md").read_text()

        for name, doc in (("hive", hive_skill), ("harness-claude", claude_ref)):
            self.assertRegex(doc, r"(?i)prefer.*MCP", name)
            self.assertRegex(doc, r"(?i)fallback", name)
            for tok in ("--since", "--after-seq", "after_seq", "next_since", "head_seq"):
                self.assertIn(tok, doc, (name, tok))
            self.assertRegex(doc, r"(?i)exclusive", name)
            self.assertRegex(doc, r"\[min\.\.max\]", name)
            self.assertRegex(doc, r"(?i)subagents.*workers|native subagents", name)

        for tok in ("--preset single-vendor", "orchestration_tool", "--force-capacity", "branch_fallback"):
            self.assertIn(tok, hive_skill, tok)
        for tok in ("--preset claude-only", "single-vendor", "orchestration_tool", "SessionStart", "pre-tool-use.sh"):
            self.assertIn(tok, claude_ref, tok)

        for name, doc in (("lean-runbook", lr_skill), ("goldfish-review", goldfish_ref)):
            self.assertIn("same-family-ok", doc, name)
            self.assertIn("single-vendor", doc, name)
            self.assertRegex(doc, r"(?i)without nagging", name)
            self.assertRegex(doc, r"(?i)never claim cross-family", name)
        self.assertIn("orchestration_tool", lr_skill)
        self.assertRegex(lr_skill, r"\[min\.\.max\]")
        self.assertIn("strict-cross-vendor", goldfish_ref)

    def test_zero_manual_steps_review_premise_enforced(self):
        premise_files = (
            LR / "skills/lean-runbook/SKILL.md",
            ROOT / "plugins/deep-review/skills/deep-review/SKILL.md",
            ROOT / "plugins/deep-review/skills/deep-review/references/correctness.md",
            ROOT / "plugins/deep-review/skills/deep-review/references/testing.md",
            ROOT / "plugins/build-loop/skills/build-loop/SKILL.md",
            ROOT / "plugins/build-loop/templates/task-review.md",
        )
        for path in premise_files:
            rel = path.relative_to(ROOT)
            text = path.read_text()
            self.assertRegex(text, r"(?i)zero\s+manual\s+steps", rel)
            self.assertRegex(text, r"(?i)skipped\s+verification", rel)
            self.assertRegex(text, r"(?i)manual\s+setup", rel)
            self.assertIn("BLOCKER", text, rel)
            self.assertIn("HIGH", text, rel)

        non_adapter_docs = (
            *premise_files,
            ROOT / "plugins/hive/skills/hive/SKILL.md",
            LR / "skills/lean-design/references/goldfish-review.md",
        )
        link_strip = re.compile(r"(?:harness|version)-[\w-]+\.md")
        for path in non_adapter_docs:
            cleaned = link_strip.sub("", path.read_text())
            self.assertIsNone(re.search(r"claude-only|mcp__", cleaned, re.I), path.relative_to(ROOT))

    def test_codex_review_sh_fails_fast_when_codex_disabled_in_config(self):
        script = ROOT / "plugins/build-loop/scripts/codex-review.sh"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            home = tmp_path / "home"
            user_cfg = home / ".config/ai-plugins/config.json"
            user_cfg.parent.mkdir(parents=True, exist_ok=True)
            wt = tmp_path / "wt"
            wt.mkdir()
            subprocess.run(["git", "init", "-q", str(wt)], check=True)
            subprocess.run(["git", "-C", str(wt), "commit", "-q", "--allow-empty", "-m", "init"], check=True)
            stub = tmp_path / "bin"
            stub.mkdir()
            (stub / "codex").write_text("#!/bin/sh\nexit 0\n")
            (stub / "codex").chmod(0o755)
            ctx = tmp_path / "ctx.md"
            rubric = tmp_path / "rubric.md"
            out = tmp_path / "out.md"
            ctx.write_text("ctx")
            rubric.write_text("rubric")
            base_env = {**os.environ, "HOME": str(home), "PATH": f"{stub}:{os.environ['PATH']}"}
            base_env.pop("AI_PLUGINS_CONFIG", None)

            def run_script(*extra):
                t0 = time.monotonic()
                res = subprocess.run(["bash", str(script), str(wt), "HEAD", str(ctx), str(rubric), str(out), *extra],
                                     env=base_env, cwd=tmp_path, capture_output=True, text=True, timeout=5)
                return res, time.monotonic() - t0

            # (a) Missing config file -> strict opt-in (INV-1), fails fast with exit 2
            res, elapsed = run_script("--dry-run")
            self.assertEqual(res.returncode, 2, res.stderr)
            self.assertLessEqual(elapsed, 2.0)
            self.assertIn("hivectl config", res.stderr)

            # (b) Explicit runners.codex.enabled = false -> exit 2
            user_cfg.write_text(json.dumps({"version": 1, "runners": {"claude": {"enabled": True}, "codex": {"enabled": False}}}))
            res, elapsed = run_script("--dry-run")
            self.assertEqual(res.returncode, 2, res.stderr)
            self.assertLessEqual(elapsed, 2.0)
            self.assertIn("hivectl config", res.stderr)

            # (c) Non-bool runners.codex.enabled = "false" -> fails closed with exit 2
            user_cfg.write_text(json.dumps({"version": 1, "runners": {"codex": {"enabled": "false"}}}))
            res, _ = run_script("--dry-run")
            self.assertEqual(res.returncode, 2, res.stderr)
            self.assertIn("runners.codex.enabled must be true or false", res.stderr)
            self.assertIn("hivectl config", res.stderr)

            # (d) Malformed JSON -> fails closed with exit 2
            user_cfg.write_text("{bad json")
            res, _ = run_script("--dry-run")
            self.assertEqual(res.returncode, 2, res.stderr)
            self.assertIn("invalid config JSON", res.stderr)
            self.assertIn("hivectl config", res.stderr)

            # (e) Deep-merged layers: user enables codex, repo .ai-plugins.json customizes claude -> passes guard
            user_cfg.write_text(json.dumps({"version": 1, "runners": {"codex": {"enabled": True}}}))
            (wt / ".ai-plugins.json").write_text(json.dumps({"version": 1, "runners": {"claude": {"default_model": "sonnet"}}}))
            res, elapsed = run_script("--dry-run")
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertLessEqual(elapsed, 2.0)
            self.assertIn("codex --search exec", res.stdout)


if __name__ == "__main__":
    unittest.main()
