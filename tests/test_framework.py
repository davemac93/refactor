#!/usr/bin/env python3
"""Self-tests for the framework. Run: python3 tests/test_framework.py

Builds throwaway git repositories with two apps and shared code, then checks that the gates pass
on clean code and fail on the problems they exist to catch. Standard library only.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
FRAMEWORK = Path(__file__).resolve().parents[1]
SCRIPTS = FRAMEWORK / "template" / "scripts" / "ai"
EXAMPLE_PLAN = FRAMEWORK / "skills" / "refactor-plan" / "references" / "example-plan.md"
RUFF = shutil.which("ruff")
HAS_TOML = sys.version_info >= (3, 11)

CONFIG = """\
[repo]
base_ref = main
exclude = .venv/**

[app:alpha]
path = apps/alpha
packages = alpha
tests = {python} -c "print('alpha ok')"

[app:beta]
path = apps/beta
packages = beta
tests = {python} -c "print('beta ok')"

[shared]
paths = libs/common

[commands]
format =
format_check =
lint = {lint}
types =
extra =

[limits]
function_complexity = 6
function_lines = 30
function_args = 4
file_lines = 120

[hook]
run_tests = true
max_attempts = 2
"""

PYPROJECT = """\
[project]
name = "fixture"
version = "0.1.0"
dependencies = ["fastapi"]
"""

LEGACY = """\
def legacy_route(kind, amount, region, urgent):
    if kind == "a":
        if amount > 10:
            if region == "eu":
                return 1
            return 2
        return 3
    elif kind == "b":
        for _ in range(amount):
            if urgent and region:
                return 4
    else:
        return 5
    return 6
"""

SIMPLE = """\


def total(items):
    return sum(items)
"""

NEW_COMPLEX = """\
def decide(a, b, c, d):
    if a:
        if b:
            if c:
                if d:
                    return 1
    return 0
"""


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True)


def build_repo(repo: Path) -> None:
    (repo / "scripts" / "ai").mkdir(parents=True)
    for script in SCRIPTS.glob("*.py"):
        shutil.copy(script, repo / "scripts" / "ai" / script.name)
    lint = (
        f"{RUFF} check --no-cache --isolated --output-format json --exit-zero --select F401 {{files}}"
        if RUFF
        else ""
    )
    files = {
        ".ai/config.ini": CONFIG.format(python=sys.executable, lint=lint),
        ".gitignore": ".ai/.state/\n__pycache__/\n",
        "pyproject.toml": PYPROJECT,
        "uv.lock": "version = 1\n",
        "apps/alpha/alpha/__init__.py": "",
        "apps/alpha/alpha/service.py": "import json\n\n\n" + LEGACY + SIMPLE,
        "apps/beta/beta/__init__.py": "",
        "apps/beta/beta/api.py": 'def ping():\n    return "pong"\n',
        "libs/common/common/__init__.py": "",
        "libs/common/common/settings.py": 'NAME = "fixture"\n',
    }
    for relative, text in files.items():
        path = repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "test@example.com")
    git(repo, "config", "user.name", "Test")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "init")
    result = subprocess.run(
        [sys.executable, "scripts/ai/check.py", "--init-baseline"],
        cwd=repo,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "baseline")
    git(repo, "switch", "-q", "-c", "work")


class RepoTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.repo = self.tmp / "repo"
        build_repo(self.repo)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_script(
        self, name: str, *args: str, stdin: str | None = None
    ) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, f"scripts/ai/{name}", *args],
            cwd=self.repo,
            input=stdin,
            capture_output=True,
            text=True,
        )

    def write(self, relative: str, text: str) -> None:
        path = self.repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text))

    def edit(self, relative: str, old: str, new: str) -> None:
        path = self.repo / relative
        text = path.read_text()
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1))

    def assertFails(self, result: subprocess.CompletedProcess, *needles: str) -> None:  # noqa: N802
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        for needle in needles:
            self.assertIn(needle, output)

    def assertPasses(self, result: subprocess.CompletedProcess) -> None:  # noqa: N802
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class RatchetTest(RepoTest):
    def test_clean_branch_passes(self) -> None:
        result = self.run_script("check.py")
        self.assertPasses(result)
        self.assertIn("AI CHECK PASSED", result.stdout)

    def test_full_repository_passes_after_baseline(self) -> None:
        self.assertPasses(self.run_script("check.py", "--all"))

    def test_new_complex_function_fails(self) -> None:
        self.write("apps/beta/beta/rules.py", NEW_COMPLEX)
        self.assertFails(
            self.run_script("check.py"),
            "[complexity]",
            "new code must meet the limit",
            "How to fix",
        )

    def test_worse_legacy_function_fails(self) -> None:
        self.edit(
            "apps/alpha/alpha/service.py",
            "    else:\n        return 5\n",
            '    elif kind == "c":\n        return 7\n    else:\n        return 5\n',
        )
        self.assertFails(
            self.run_script("check.py"), "[complexity]", "old code may not get worse"
        )

    def test_improved_legacy_function_passes(self) -> None:
        self.edit(
            "apps/alpha/alpha/service.py",
            "        for _ in range(amount):\n            if urgent and region:\n                return 4\n",
            "        return 4\n",
        )
        self.assertPasses(self.run_script("check.py"))

    def test_moved_legacy_function_passes(self) -> None:
        (self.repo / "apps/alpha/alpha/service.py").write_text(SIMPLE.lstrip())
        self.write("apps/alpha/alpha/routing.py", LEGACY)
        self.assertPasses(self.run_script("check.py"))

    def test_long_new_file_fails(self) -> None:
        body = "".join(f"VALUE_{n} = {n}\n" for n in range(130))
        self.write("apps/beta/beta/constants.py", body)
        self.assertFails(self.run_script("check.py"), "[file]")

    def test_too_many_arguments_fails(self) -> None:
        self.write(
            "apps/beta/beta/calls.py", "def call(a, b, c, d, e):\n    return a\n"
        )
        self.assertFails(self.run_script("check.py"), "[args]")

    def test_import_between_apps_fails(self) -> None:
        self.write(
            "apps/alpha/alpha/extra.py",
            "from beta.api import ping\n\n\ndef call():\n    return ping()\n",
        )
        self.assertFails(
            self.run_script("check.py"),
            "[boundary]",
            "apps/alpha/alpha/extra.py -> beta",
        )

    def test_shared_code_importing_an_app_fails(self) -> None:
        self.write(
            "libs/common/common/bad.py", "import alpha.service\n\nX = alpha.service\n"
        )
        self.assertFails(self.run_script("check.py"), "[boundary]")

    @unittest.skipUnless(RUFF, "ruff is not installed")
    def test_new_lint_finding_fails(self) -> None:
        self.write("apps/beta/beta/extra.py", "import os\n")
        self.assertFails(self.run_script("check.py"), "[lint]", "F401")

    def test_update_baseline_tightens(self) -> None:
        self.edit(
            "apps/alpha/alpha/service.py",
            "        for _ in range(amount):\n            if urgent and region:\n                return 4\n",
            "        return 4\n",
        )
        self.assertPasses(self.run_script("check.py", "--update-baseline"))
        baseline = json.loads((self.repo / ".ai/baseline.json").read_text())
        entry = baseline["functions"]["apps/alpha/alpha/service.py::legacy_route"]
        self.assertEqual(entry["complexity"], 8)
        self.edit(
            "apps/alpha/alpha/service.py",
            "        return 4\n",
            "        for _ in range(amount):\n            if urgent and region:\n                return 4\n",
        )
        self.assertFails(self.run_script("check.py"), "old code may not get worse")

    def test_update_baseline_refuses_new_violations(self) -> None:
        self.write("apps/beta/beta/rules.py", NEW_COMPLEX)
        self.assertFails(
            self.run_script("check.py", "--update-baseline"), "Refusing to update"
        )

    def test_init_baseline_does_not_overwrite(self) -> None:
        self.assertFails(
            self.run_script("check.py", "--init-baseline"), "already exists"
        )

    def test_failing_tests_fail_the_check(self) -> None:
        self.edit(
            ".ai/config.ini",
            "tests = " + sys.executable + " -c \"print('beta ok')\"",
            "tests = " + sys.executable + ' -c "raise SystemExit(3)"',
        )
        self.write("apps/beta/beta/api.py", 'def ping():\n    return "pong!"\n')
        self.assertFails(self.run_script("check.py"), "[tests]", "beta")

    def test_report_and_summary(self) -> None:
        report = self.run_script("ratchet.py", "report", "apps/alpha")
        self.assertPasses(report)
        self.assertIn("legacy_route", report.stdout)
        summary = self.run_script(
            "ratchet.py", "summary", "apps/alpha/alpha/service.py"
        )
        self.assertPasses(summary)
        data = json.loads(summary.stdout)
        self.assertEqual(data["functions_over_limits"], 1)
        self.assertEqual(data["max_complexity"], 14)


class ScopeTest(RepoTest):
    def test_allowlist_and_budget(self) -> None:
        self.write("apps/alpha/alpha/a.py", "X = 1\n")
        self.write("apps/beta/beta/b.py", "Y = 2\n")
        self.assertFails(
            self.run_script("scope_guard.py", "--allow", "apps/alpha/**"),
            "[scope]",
            "apps/beta/beta/b.py",
        )
        self.assertFails(
            self.run_script("scope_guard.py", "--max-lines", "1"), "[size]"
        )
        self.assertPasses(
            self.run_script("scope_guard.py", "--allow", "apps/**", "--max-lines", "10")
        )

    def test_frozen_file_fails(self) -> None:
        self.write(
            "apps/alpha/tests/characterization/test_api.py",
            "def test_x():\n    assert True\n",
        )
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "characterization tests")
        self.edit(
            "apps/alpha/tests/characterization/test_api.py", "assert True", "assert 1"
        )
        self.assertFails(
            self.run_script(
                "scope_guard.py", "--frozen", "apps/alpha/tests/characterization/**"
            ),
            "[frozen]",
        )

    def test_lock_file_change_needs_approval(self) -> None:
        (self.repo / "uv.lock").write_text("version = 2\n")
        self.assertFails(self.run_script("scope_guard.py"), "[dependency]")
        self.assertPasses(self.run_script("scope_guard.py", "--allow-deps"))

    @unittest.skipUnless(HAS_TOML, "needs tomllib (Python 3.11+)")
    def test_pyproject_dependency_change_is_detected(self) -> None:
        self.edit("pyproject.toml", '["fastapi"]', '["fastapi", "redis"]')
        self.assertFails(
            self.run_script("scope_guard.py"),
            "[dependency]",
            "dependency lists changed",
        )

    @unittest.skipUnless(HAS_TOML, "needs tomllib (Python 3.11+)")
    def test_pyproject_tool_change_is_not_a_dependency_change(self) -> None:
        (self.repo / "pyproject.toml").write_text(
            PYPROJECT + "\n[tool.ruff]\nline-length = 100\n"
        )
        self.assertPasses(self.run_script("scope_guard.py"))

    def test_check_flags_frozen_paths_from_config(self) -> None:
        self.edit(
            ".ai/config.ini", "[hook]", "[scope]\nfrozen = libs/common/**\n\n[hook]"
        )
        git(self.repo, "commit", "-q", "-am", "freeze shared code")
        self.write("libs/common/common/settings.py", 'NAME = "changed"\n')
        self.assertFails(self.run_script("check.py"), "[frozen]")


class HookTest(RepoTest):
    def test_claude_hook_blocks_then_lets_the_agent_stop(self) -> None:
        self.write("apps/beta/beta/rules.py", NEW_COMPLEX)
        payload = json.dumps({"session_id": "s1", "stop_hook_active": False})
        first = self.run_script("check.py", "--hook", "claude", stdin=payload)
        self.assertEqual(first.returncode, 2, first.stdout + first.stderr)
        self.assertIn("AI CHECK FAILED", first.stderr)
        second = self.run_script("check.py", "--hook", "claude", stdin=payload)
        self.assertEqual(second.returncode, 2)
        third = self.run_script("check.py", "--hook", "claude", stdin=payload)
        self.assertEqual(third.returncode, 0)
        self.assertIn("may stop", third.stderr)
        self.assertTrue((self.repo / ".ai/.state/last-failure.txt").is_file())

    def test_codex_hook_prints_a_block_decision(self) -> None:
        self.write("apps/beta/beta/rules.py", NEW_COMPLEX)
        result = self.run_script(
            "check.py", "--hook", "codex", stdin=json.dumps({"session_id": "c1"})
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        decision = json.loads(result.stdout)
        self.assertEqual(decision["decision"], "block")
        self.assertIn("[complexity]", decision["reason"])

    def test_passing_hook_is_cached(self) -> None:
        payload = json.dumps({"session_id": "s2"})
        self.assertPasses(
            self.run_script("check.py", "--hook", "claude", stdin=payload)
        )
        self.assertTrue((self.repo / ".ai/.state/last-pass").is_file())
        self.assertPasses(self.run_script("check.py", "--hook", "codex", stdin=payload))
        self.write("apps/beta/beta/rules.py", NEW_COMPLEX)
        self.assertEqual(
            self.run_script("check.py", "--hook", "claude", stdin=payload).returncode, 2
        )


class PlanLintTest(unittest.TestCase):
    def lint(self, text: str) -> subprocess.CompletedProcess:
        with tempfile.TemporaryDirectory() as directory:
            plan = Path(directory) / "PLAN.md"
            plan.write_text(text)
            return subprocess.run(
                [
                    sys.executable,
                    str(SCRIPTS / "plan_lint.py"),
                    "--no-file-check",
                    str(plan),
                ],
                capture_output=True,
                text=True,
            )

    def test_example_plan_passes(self) -> None:
        result = self.lint(EXAMPLE_PLAN.read_text())
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_template_fails_until_filled(self) -> None:
        template = (
            FRAMEWORK / "skills" / "refactor-plan" / "assets" / "plan-template.md"
        )
        self.assertNotEqual(self.lint(template.read_text()).returncode, 0)

    def test_missing_field_fails(self) -> None:
        text = EXAMPLE_PLAN.read_text().replace(
            "- Verify: `python3 scripts/ai/check.py`\n", "", 1
        )
        result = self.lint(text)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Verify", result.stdout)

    def test_vague_step_fails(self) -> None:
        text = EXAMPLE_PLAN.read_text().replace(
            "1. Run `git grep",
            "1. Clean up the module as needed, then run `git grep",
            1,
        )
        result = self.lint(text)
        self.assertIn("vague word", result.stdout)
        self.assertNotEqual(result.returncode, 0)

    def test_budget_over_limit_fails(self) -> None:
        result = self.lint(
            EXAMPLE_PLAN.read_text().replace("- Budget: 40", "- Budget: 120", 1)
        )
        self.assertIn("Budget 120", result.stdout)

    def test_too_many_files_fails(self) -> None:
        text = EXAMPLE_PLAN.read_text().replace(
            "- Files: `apps/invoices/db.py`",
            "- Files: `a.py`, `b.py`, `c.py`, `d.py`",
            1,
        )
        self.assertIn("4 files", self.lint(text).stdout)

    def test_too_many_detailed_sections_fails(self) -> None:
        text = EXAMPLE_PLAN.read_text()
        text = text.replace(
            "| S3 | Split the sync job | outline |",
            "| S3 | Split the sync job | todo |",
        )
        text = text.replace("- Status: outline", "- Status: todo")
        result = self.lint(text)
        self.assertIn("detail at most", result.stdout)
        self.assertIn("S3 has no tasks", result.stdout)

    def test_roadmap_mismatch_fails(self) -> None:
        text = EXAMPLE_PLAN.read_text().replace(
            "| S0 | Safety net | done |", "| S0 | Safety net | todo |"
        )
        self.assertIn("the Roadmap says S0", self.lint(text).stdout)


class StructureTest(unittest.TestCase):
    SPEC_FIELDS = {
        "name",
        "description",
        "license",
        "compatibility",
        "metadata",
        "allowed-tools",
    }

    def test_scripts_compile(self) -> None:
        for script in SCRIPTS.glob("*.py"):
            compile(script.read_text(), str(script), "exec")

    def test_json_files_parse(self) -> None:
        for path in (
            FRAMEWORK / "snippets" / "claude-settings.json",
            FRAMEWORK / "template" / ".codex" / "hooks.json",
        ):
            json.loads(path.read_text())

    def test_skills_follow_the_agent_skills_spec(self) -> None:
        skills = sorted(path for path in (FRAMEWORK / "skills").iterdir() if path.is_dir())
        self.assertTrue(skills)
        for skill in skills:
            text = (skill / "SKILL.md").read_text()
            match = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
            self.assertIsNotNone(match, skill)
            fields = dict(line.split(":", 1) for line in match.group(1).splitlines())
            self.assertLessEqual(set(fields), self.SPEC_FIELDS, skill)
            self.assertEqual(fields["name"].strip(), skill.name)
            self.assertRegex(skill.name, r"^[a-z0-9]+(-[a-z0-9]+)*$")
            description = fields["description"].strip()
            self.assertTrue(0 < len(description) <= 1024, skill)
            self.assertNotIn(
                ": ", description, f"{skill}: ': ' breaks YAML plain scalars"
            )
            self.assertLess(len(text.splitlines()), 500, skill)

    def test_agents_md_template_is_short(self) -> None:
        self.assertLessEqual(
            len((FRAMEWORK / "template" / "AGENTS.md").read_text().splitlines()), 100
        )


class InstallTest(unittest.TestCase):
    def test_install_copies_links_and_never_overwrites(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            git(repo, "init", "-q")
            (repo / "AGENTS.md").write_text("team rules\n")
            first = subprocess.run(
                ["bash", str(FRAMEWORK / "install.sh"), str(repo)],
                capture_output=True,
                text=True,
            )
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertIn("SKIP (exists): AGENTS.md", first.stdout)
            self.assertEqual((repo / "AGENTS.md").read_text(), "team rules\n")
            self.assertTrue((repo / "scripts/ai/check.py").is_file())
            self.assertTrue((repo / ".agents/skills/refactor-step/SKILL.md").is_file())
            link = repo / ".claude/skills/refactor-step"
            self.assertTrue(link.is_symlink())
            self.assertTrue((link / "SKILL.md").is_file())
            self.assertIn(".ai/.state/", (repo / ".gitignore").read_text())
            settings = json.loads((repo / ".claude/settings.json").read_text())
            self.assertIn("Stop", settings["hooks"])
            self.assertTrue((repo / ".codex/hooks.json").is_file())
            second = subprocess.run(
                ["bash", str(FRAMEWORK / "install.sh"), str(repo)],
                capture_output=True,
                text=True,
            )
            self.assertNotIn("ADD:", second.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
