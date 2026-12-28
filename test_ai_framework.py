#!/usr/bin/env python3
"""Self-tests: python3 test_ai_framework.py

Installs the framework into throwaway git repositories and checks that the gate passes on clean code
and fails on the problems it exists to catch. Standard library only; ruff is used when it is installed.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
import ai_framework as framework  # noqa: E402

RUFF = shutil.which("ruff")
CONFIG = f"""\
[repo]
base_ref = main
shared_paths = libs/common, uv.lock
exclude = scripts/ai_check.py
review_paths = **/*.lock
[app:alpha]
path = apps/alpha
packages = alpha
tests = {sys.executable} -c "print('ok')"
[app:beta]
path = apps/beta
packages = beta
tests = {sys.executable} -c "import sys; sys.path.insert(0, 'apps/beta'); import beta.api"
[commands]
lint = {RUFF + " check --isolated --no-cache --output-format json --exit-zero --select F401 {files}" if RUFF else ""}
[limits]
function_complexity = 6
function_lines = 30
function_args = 4
file_lines = 120
branch_lines = 400
[hook]
run_tests = true
max_attempts = 2
"""
LEGACY = """\
def legacy(kind, amount, region, urgent):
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
    return 6
"""
LOOP = "        for _ in range(amount):\n            if urgent and region:\n                return 4\n"
COMPLEX = """\
def decide(a, b, c, d):
    if a:
        if b:
            if c:
                if d:
                    return 1
    return 0
"""
ALPHA, BETA = "apps/alpha/alpha/service.py", "apps/beta/beta/api.py"
EXAMPLE_PLAN = framework.SKILLS["refactor-plan"].split("```markdown\n")[1].split("```")[0]


class GateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "test@example.com")
        self.git("config", "user.name", "Test")
        self.write("AGENTS.md", "team rules\n")
        self.write("uv.lock", "version = 1\n")
        self.write(ALPHA, LEGACY)
        self.write(BETA, "def ping():\n    return 1\n")
        self.write("libs/common/common/settings.py", "NAME = 1\n")
        self.installed = self.call("ai_framework.py", "install", str(self.repo), "--codex", cwd=Path(__file__).parent)
        self.write(".ai/config.ini", CONFIG)
        self.expect(self.gate("baseline"), 0, "1 functions")
        self.commit()
        self.git("switch", "-q", "-c", "work")

    def git(self, *args) -> None:
        subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True)

    def commit(self) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")

    def write(self, path: str, text: str) -> None:
        (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
        (self.repo / path).write_text(text, encoding="utf-8")

    def call(self, *args, cwd=None, stdin="") -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, *args], cwd=cwd or self.repo, input=stdin, capture_output=True, encoding="utf-8"
        )

    def gate(self, *args, **kwargs) -> subprocess.CompletedProcess:
        return self.call("scripts/ai_check.py", *args, **kwargs)

    def expect(self, result, code: int, *needles) -> None:
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, code, output)
        for needle in needles:
            self.assertIn(needle, output)

    # install

    def test_install_keeps_existing_files(self) -> None:
        self.expect(self.installed, 0, "SKIP  AGENTS.md", "WRITE CLAUDE.md")
        self.assertEqual((self.repo / "AGENTS.md").read_text(), "team rules\n")
        for path in (".claude/settings.json", ".codex/hooks.json"):
            self.assertIn("Stop", json.loads((self.repo / path).read_text())["hooks"])
        self.assertIn(".ai/.state/", (self.repo / ".gitignore").read_text())
        self.assertNotIn("INSTALLER", (self.repo / "scripts/ai_check.py").read_text())

    def test_default_config_loads(self) -> None:
        self.write(".ai/config.ini", framework.FILES[".ai/config.ini"])
        self.expect(self.gate("check", "--no-tests"), 1, "apps/example' does not exist")

    # ratchet

    def test_clean_branch_passes(self) -> None:
        self.expect(self.gate("check"), 0, "PASSED")
        self.expect(self.gate("check", "--all"), 0, "PASSED")

    def test_new_violations_fail(self) -> None:
        cases = {
            "[complexity]": COMPLEX,
            "[args]": "def call(a, b, c, d, e):\n    return a\n",
            "[lines]": "def long():\n" + "    print()\n" * 31,
            "[file]": "X = 1\n" * 121,
            "[boundary]": "from alpha.service import legacy\n\nlegacy(1, 2, 3, 4)\n",
        }
        if RUFF:
            cases["[lint]"] = "import os\n"
        for kind, code in cases.items():
            with self.subTest(kind):
                self.write("apps/beta/beta/new.py", code)
                self.expect(self.gate("check", "--ci"), 1, kind, f"How to fix {kind}")

    def test_non_ascii_file_name_is_checked(self) -> None:
        self.write("apps/beta/beta/p\u0142atno\u015bci.py", COMPLEX)
        self.expect(self.gate("check"), 1, "[complexity]")

    def test_shared_code_may_not_import_an_app(self) -> None:
        self.write("libs/common/common/bad.py", "import alpha.service\n\nX = alpha.service\n")
        self.expect(self.gate("check"), 1, "[boundary]")

    def test_legacy_function_may_improve_but_not_get_worse(self) -> None:
        self.write(ALPHA, LEGACY.replace("    return 6", "    return 6 if region else 7"))
        self.expect(self.gate("check"), 1, "old code may not get worse")
        self.write(ALPHA, LEGACY.replace(LOOP, "        return 4\n"))
        self.expect(self.gate("check"), 0)

    def test_legacy_function_may_move_but_not_be_copied(self) -> None:
        self.write("apps/alpha/alpha/moved.py", LEGACY)
        self.expect(self.gate("check"), 1, "[complexity]", "moved.py")
        self.write(ALPHA, "")
        self.expect(self.gate("check"), 0)
        self.write("apps/alpha/alpha/moved.py", LEGACY.replace("if urgent and region", "if urgent"))
        self.expect(self.gate("check"), 0)

    def test_baseline_can_be_tightened_but_not_loosened(self) -> None:
        self.write(ALPHA, LEGACY.replace(LOOP, "        return 4\n"))
        self.expect(self.gate("baseline"), 0)
        self.write(ALPHA, LEGACY)
        self.expect(self.gate("check"), 1, "old code may not get worse")
        self.expect(self.gate("baseline"), 1, "Refusing")

    def test_hand_edited_baseline_does_not_help(self) -> None:
        self.write("apps/beta/beta/new.py", COMPLEX)
        baseline = json.loads((self.repo / ".ai/baseline.json").read_text())
        baseline["functions"]["apps/beta/beta/new.py::decide"] = {"complexity": 99, "lines": 99, "args": 9, "digest": ""}
        self.write(".ai/baseline.json", json.dumps(baseline))
        self.expect(self.gate("check"), 1, "[complexity]")

    # check

    def test_broken_code_and_failing_tests_fail(self) -> None:
        self.write(BETA, "raise RuntimeError('boom')\n")
        self.expect(self.gate("check"), 1, "[tests]", "boom")
        self.expect(self.gate("check", "--no-tests"), 0)
        self.write(BETA, "def ping(:\n")
        self.expect(self.gate("check", "--no-tests"), 1, "cannot parse")

    def test_ci_fails_without_the_base_branch(self) -> None:
        self.git("branch", "-D", "main")
        self.expect(self.gate("check", "--ci"), 1, "no merge-base")

    def test_dependency_change_asks_for_review(self) -> None:
        self.write("uv.lock", "version = 2\n")
        self.expect(self.gate("check", "--ci"), 0, "a person must review uv.lock")

    def test_hook_blocks_then_lets_the_agent_stop(self) -> None:
        self.write("apps/beta/beta/new.py", COMPLEX)
        codes = [self.gate("check", "--hook", "claude", stdin='{"session_id": "a"}').returncode for _ in range(3)]
        self.assertEqual(codes, [2, 2, 0])
        self.assertIn("[complexity]", (self.repo / ".ai/.state/last-failure.txt").read_text())
        codex = self.gate("check", "--hook", "codex", stdin='{"session_id": "b"}')
        self.assertEqual(json.loads(codex.stdout)["decision"], "block")

    def test_hook_remembers_a_pass_until_the_code_changes(self) -> None:
        self.expect(self.gate("check", "--hook", "claude", stdin="{}"), 0)
        self.assertTrue((self.repo / ".ai/.state/passed").is_file())
        self.write("apps/beta/beta/new.py", COMPLEX)
        self.expect(self.gate("check", "--hook", "claude", stdin="{}"), 2)

    def test_report(self) -> None:
        self.expect(self.gate("report", "apps/alpha"), 0, "files=1", "over_limits=1", "service.py::legacy", "Hotspot")

    # plans

    def test_plan_lint(self) -> None:
        def lint(old: str = "", new: str = "") -> str:
            self.assertIn(old, EXAMPLE_PLAN)
            self.write("PLAN.md", EXAMPLE_PLAN.replace(old, new, 1) if old else EXAMPLE_PLAN)
            return self.gate("plan", "PLAN.md").stdout

        self.assertIn("PASSED", lint())
        self.assertIn("'- Verify:' is missing", lint("- Verify: `uv run pytest -q apps/invoices/tests/characterization`\n"))
        self.assertIn("vague words", lint("1. Use", "1. Clean up the module, then use"))
        self.assertIn("up to 80", lint("- Budget: 60", "- Budget: 120"))
        self.assertIn("does not exist", lint(" (new)"))
        self.assertIn("is frozen", lint(" (new)"))
        self.assertIn("outline without tasks", lint("- Status: outline", "- Status: todo"))

    def test_task_stays_in_scope(self) -> None:
        self.write("docs/refactor/x/PLAN.md", EXAMPLE_PLAN)
        self.commit()
        self.write("docs/refactor/x/PLAN.md", EXAMPLE_PLAN.replace("todo", "in-progress"))
        new = "apps/invoices/tests/characterization/test_get_invoice.py"
        self.write(new, "X = 1\n")
        task = ("task", "docs/refactor/x/PLAN.md", "S0.T1")
        self.expect(self.gate(*task), 0, "PASSED: 1 file(s), 1 changed line(s)")
        self.write(new, "X = 1\n" * 61)
        self.expect(self.gate(*task), 1, "61 changed lines > budget 60")
        self.git("mv", ALPHA, "apps/alpha/alpha/renamed.py")
        self.expect(self.gate(*task), 1, "renamed.py is not in", "service.py is not in")

    # the framework obeys its own rules

    def test_framework_is_plain_ascii(self) -> None:
        """So that it survives copying through mail, chat and Windows editors."""
        Path(framework.__file__).read_bytes().decode("ascii")

    def test_gate_functions_meet_the_default_limits(self) -> None:
        self.write(".ai/config.ini", framework.FILES[".ai/config.ini"].replace("exclude = scripts/ai_check.py,", "exclude ="))
        self.assertIn("over_limits=0", self.gate("report", "scripts").stdout)

    def test_examples_pass_the_gate(self) -> None:
        self.write(".ai/config.ini", framework.FILES[".ai/config.ini"])
        blocks = framework.FILES["docs/ai/examples.md"].split("```python\n# ")[1:]
        self.assertGreater(len(blocks), 10)
        for block in blocks:
            path, code = block.split("```")[0].split("\n", 1)
            compile(code, path, "exec")
            self.write(f"examples/{path}", code)
        self.assertIn("over_limits=0", self.gate("report", "examples").stdout)

    def test_agent_files_stay_short(self) -> None:
        self.assertLessEqual(len(framework.FILES["AGENTS.md"].splitlines()), 100)
        for name, text in framework.SKILLS.items():
            self.assertTrue(text.startswith(f"\n---\nname: {name}\ndescription: "))
            description = text.splitlines()[3].partition(": ")[2]
            self.assertNotIn(": ", description)
            self.assertLessEqual(len(description), 1024)


if __name__ == "__main__":
    os.chdir(Path(__file__).parent)
    unittest.main()
