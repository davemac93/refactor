#!/usr/bin/env python3
"""Validates a refactor plan before a model executes it.

  plan_lint.py PLAN.md [--no-file-check]

The format is defined in .agents/skills/refactor-plan/references/plan-format.md.
--no-file-check skips the check that every listed file exists (use it outside the repository).
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

HEADER_FIELDS = ("plan", "scope", "goal", "executor", "base commit", "status")
TASK_FIELDS = (
    "status",
    "goal",
    "files",
    "budget",
    "steps",
    "do not",
    "verify",
    "done when",
    "stop if",
)
PLAN_STATUSES = {"active", "done", "abandoned"}
SECTION_STATUSES = {"todo", "in-progress", "done", "blocked", "outline"}
TASK_STATUSES = {"todo", "in-progress", "done", "blocked"}
REVIEWS = {"human", "standard"}
LIMITS = {
    "standard": {"budget": 80, "files": 3, "tasks": 5},
    "strong": {"budget": 200, "files": 8, "tasks": 8},
}
MAX_STEPS = 12
MAX_DETAILED_AHEAD = 2
VAGUE = re.compile(
    r"\b(as needed|if needed|if necessary|where appropriate|as appropriate|appropriately|where possible|"
    r"if possible|clean ?up|tidy|improve\w*|properly|better|etc|and so on|tbd|todo|fixme|maybe|consider|"
    r"optionally|various|as you see fit|refactor)\b",
    re.IGNORECASE,
)
FIELD = re.compile(r"^- ([A-Za-z][A-Za-z ]*?):[ \t]?(.*)$")
SECTION = re.compile(r"^## (S\d+): (\S.*)$")
TASK = re.compile(r"^### (S\d+)\.T(\d+): (\S.*)$")
ROADMAP_ROW = re.compile(r"^\|\s*(S\d+)\s*\|[^|]*\|\s*([a-z-]+)\s*\|\s*$")
BACKTICKS = re.compile(r"`([^`]+)`")
STEP = re.compile(r"^\s*\d+\.\s+\S", re.MULTILINE)


class Block:
    """The header, a section or a task, with its `- Field: value` lines."""

    def __init__(self, ident: str, title: str, line: int) -> None:
        self.ident, self.title, self.line = ident, title, line
        self.fields = {}  # lower-case name -> [line number, text]
        self.tasks = []
        self.section_id, self.number = "", 0

    def get(self, name: str) -> str:
        return self.fields.get(name, [self.line, ""])[1].strip()

    def line_of(self, name: str) -> int:
        return self.fields.get(name, [self.line])[0]


def parse(lines) -> tuple:
    header = Block("header", "", 1)
    sections, roadmap = [], {}
    current, last_field = header, None
    for number, line in enumerate(lines, 1):
        row = ROADMAP_ROW.match(line)
        if row:
            roadmap[row.group(1)] = (number, row.group(2))
        task, section, field = TASK.match(line), SECTION.match(line), FIELD.match(line)
        if task and sections:
            current = Block(f"{task.group(1)}.T{task.group(2)}", task.group(3), number)
            current.section_id, current.number = task.group(1), int(task.group(2))
            sections[-1].tasks.append(current)
            last_field = None
        elif section:
            current, last_field = (
                Block(section.group(1), section.group(2), number),
                None,
            )
            sections.append(current)
        elif line.startswith(("## ", "### ")):
            current, last_field = None, None
        elif current is not None and field:
            last_field = field.group(1).strip().lower()
            current.fields[last_field] = [number, field.group(2)]
        elif (
            current is not None
            and last_field
            and (line[:1] in (" ", "\t") or not line.strip())
        ):
            current.fields[last_field][1] += "\n" + line
        else:
            last_field = None
    return header, sections, roadmap


def repo_root(path: Path):
    result = subprocess.run(
        ["git", "-C", str(path.parent.resolve()), "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
    )
    return Path(result.stdout.strip()) if result.returncode == 0 else None


def listed_files(text: str) -> list:
    """[(path, is_new)] from backticked paths; `path` (new) marks a file the task creates."""
    found = []
    for match in BACKTICKS.finditer(text):
        after = text[match.end() : match.end() + 10].lstrip()
        found.append((match.group(1).strip(), after.startswith("(new)")))
    return found


class PlanLinter:
    def __init__(self, path: Path, check_files: bool) -> None:
        self.path = path
        self.root = repo_root(path) if check_files else None
        self.errors = []
        self.executor = "standard"
        self.limits = LIMITS["standard"]
        self.in_progress = []

    def error(self, line: int, message: str) -> None:
        self.errors.append(f"{self.path}:{line}: {message}")

    def run(self) -> list:
        header, sections, roadmap = parse(
            self.path.read_text(encoding="utf-8").splitlines()
        )
        self.check_header(header)
        if not sections:
            self.error(1, "the plan has no sections ('## S0: <title>')")
        if not roadmap:
            self.error(
                1, "the Roadmap table is missing ('| S0 | <title> | <status> |')"
            )
        detailed = sum(
            1 for section in sections if self.check_section(section, roadmap)
        )
        if detailed > MAX_DETAILED_AHEAD:
            self.error(
                1,
                f"{detailed} sections are detailed but not done; detail at most {MAX_DETAILED_AHEAD} and mark later ones 'outline'",
            )
        if len(self.in_progress) > 1:
            self.error(self.in_progress[1], "more than one task is in progress")
        idents = [section.ident for section in sections]
        for ident in sorted({i for i in idents if idents.count(i) > 1}):
            self.error(1, f"section {ident} appears more than once")
        for ident, (line, _) in roadmap.items():
            if ident not in idents:
                self.error(
                    line,
                    f"the Roadmap lists {ident} but there is no '## {ident}: ...' section",
                )
        return self.errors

    def check_header(self, header: Block) -> None:
        for name in HEADER_FIELDS:
            if not header.get(name):
                self.error(1, f"header field '- {name.capitalize()}:' is missing")
        executor = header.get("executor").lower()
        if executor in LIMITS:
            self.executor, self.limits = executor, LIMITS[executor]
        elif executor:
            self.error(
                header.line_of("executor"), "Executor must be 'standard' or 'strong'"
            )
        status = header.get("status").lower()
        if status and status not in PLAN_STATUSES:
            self.error(
                header.line_of("status"),
                f"plan Status must be one of {sorted(PLAN_STATUSES)}",
            )

    def check_section(self, section: Block, roadmap: dict) -> bool:
        """Check one section; return True if it is detailed but not done yet."""
        status = section.get("status").lower()
        if status not in SECTION_STATUSES:
            self.error(
                section.line,
                f"{section.ident}: Status must be one of {sorted(SECTION_STATUSES)}",
            )
        if not section.get("goal"):
            self.error(section.line, f"{section.ident}: '- Goal:' is missing")
        review = section.get("review").lower()
        if review and review not in REVIEWS:
            self.error(
                section.line_of("review"),
                f"{section.ident}: Review must be 'human' or 'standard'",
            )
        if section.ident in roadmap and roadmap[section.ident][1] != status:
            line, listed = roadmap[section.ident]
            self.error(
                line,
                f"the Roadmap says {section.ident} is '{listed}' but the section says '{status}'",
            )
        elif roadmap and section.ident not in roadmap:
            self.error(
                section.line, f"{section.ident} is missing from the Roadmap table"
            )
        if status == "outline":
            if section.tasks:
                self.error(
                    section.line,
                    f"{section.ident} is 'outline' but has tasks; outline sections hold only a goal",
                )
            return False
        if not section.tasks:
            self.error(
                section.line,
                f"{section.ident} has no tasks; add tasks or mark it 'outline'",
            )
        if len(section.tasks) > self.limits["tasks"]:
            self.error(
                section.line,
                f"{section.ident} has {len(section.tasks)} tasks; at most {self.limits['tasks']} for executor '{self.executor}'",
            )
        for index, task in enumerate(section.tasks, 1):
            self.check_task(task, section.ident, index)
        return status in ("todo", "in-progress", "blocked")

    def check_task(self, task: Block, section_ident: str, index: int) -> None:
        if task.section_id != section_ident:
            self.error(task.line, f"{task.ident} is inside section {section_ident}")
        if task.number != index:
            self.error(task.line, f"{task.ident} should be numbered T{index}")
        for name in TASK_FIELDS:
            if not task.get(name):
                self.error(
                    task.line_of(name),
                    f"{task.ident}: '- {name.capitalize()}:' is missing or empty",
                )
        status = task.get("status").lower()
        if status not in TASK_STATUSES:
            self.error(
                task.line_of("status"),
                f"{task.ident}: Status must be one of {sorted(TASK_STATUSES)}",
            )
        if status == "in-progress":
            self.in_progress.append(task.line)
        if status == "blocked" and not task.get("blocked"):
            self.error(
                task.line,
                f"{task.ident} is blocked but has no '- Blocked:' line with the reason",
            )
        self.check_files(task, status)
        self.check_instructions(task)

    def check_files(self, task: Block, status: str) -> None:
        files = listed_files(task.get("files"))
        line = task.line_of("files")
        if task.get("files") and not files:
            self.error(
                line,
                f"{task.ident}: list files in backticks, e.g. `apps/orders/service.py`",
            )
        if len(files) > self.limits["files"]:
            self.error(
                line,
                f"{task.ident}: {len(files)} files; at most {self.limits['files']} for executor '{self.executor}'",
            )
        for path, is_new in files:
            if any(char in path for char in "*?["):
                self.error(
                    line, f"{task.ident}: '{path}' is a pattern; list exact files"
                )
            elif path.startswith("/") or ".." in Path(path).parts:
                self.error(
                    line,
                    f"{task.ident}: '{path}' must be relative to the repository root",
                )
            elif (
                self.root
                and not is_new
                and status in ("todo", "in-progress")
                and not (self.root / path).exists()
            ):
                self.error(
                    line,
                    f"{task.ident}: '{path}' does not exist; mark files the task creates with (new)",
                )

    def check_instructions(self, task: Block) -> None:
        budget = re.match(r"^\s*(\d+)", task.get("budget"))
        if task.get("budget") and not budget:
            self.error(
                task.line_of("budget"),
                f"{task.ident}: Budget must be a number of changed lines",
            )
        elif budget and int(budget.group(1)) > self.limits["budget"]:
            self.error(
                task.line_of("budget"),
                f"{task.ident}: Budget {budget.group(1)} > {self.limits['budget']} lines for executor '{self.executor}'",
            )
        steps = STEP.findall(task.get("steps"))
        if task.get("steps") and not steps:
            self.error(
                task.line_of("steps"), f"{task.ident}: Steps must be a numbered list"
            )
        elif len(steps) > MAX_STEPS:
            self.error(
                task.line_of("steps"),
                f"{task.ident}: {len(steps)} steps; split the task (at most {MAX_STEPS})",
            )
        if task.get("verify") and not BACKTICKS.search(task.get("verify")):
            self.error(
                task.line_of("verify"),
                f"{task.ident}: Verify must contain a command in backticks",
            )
        done = task.get("done when")
        if done and not (BACKTICKS.search(done) or re.search(r"\d", done)):
            self.error(
                task.line_of("done when"),
                f"{task.ident}: 'Done when' must be measurable: a command in backticks or a number",
            )
        for name in ("steps", "done when"):
            for match in VAGUE.finditer(BACKTICKS.sub("", task.get(name))):
                self.error(
                    task.line_of(name),
                    f"{task.ident}: vague word '{match.group(0)}' in {name.capitalize()}; say exactly what to do",
                )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Validate a refactor plan.")
    parser.add_argument("plan")
    parser.add_argument(
        "--no-file-check",
        action="store_true",
        help="do not check that listed files exist",
    )
    args = parser.parse_args(argv)
    path = Path(args.plan)
    if not path.is_file():
        print(f"error: {path} not found")
        return 1
    errors = PlanLinter(path, check_files=not args.no_file_check).run()
    if errors:
        print(f"PLAN LINT FAILED: {len(errors)} problem(s)")
        print("\n".join(errors))
        return 1
    print("PLAN LINT PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
