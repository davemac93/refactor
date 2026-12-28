#!/usr/bin/env python3
"""The AI code quality gate: new code must meet the limits, old code may not get worse.

  ai_check.py check [--all] [--ci] [--no-tests]   check this branch against the base branch
  ai_check.py check --hook claude|codex           the same, as a Stop hook
  ai_check.py baseline                            record today's violations; later: tighten them
  ai_check.py report PATH...                      numbers, worst functions and hotspots of a scope
  ai_check.py plan PLAN.md                        is the refactor plan executable by a weaker model?
  ai_check.py task PLAN.md S1.T2                  did the uncommitted change stay inside that task?

Settings: .ai/config.ini. Standard library and git only; Python 3.8 or newer.
"""

from __future__ import annotations

import argparse
import ast
import configparser
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

CONFIG, BASELINE, STATE = ".ai/config.ini", ".ai/baseline.json", ".ai/.state"
METRICS = {"complexity": "cognitive complexity", "lines": "lines", "args": "arguments"}
FIXES = {
    "complexity": "Extract well-named helper functions and return early; add no classes or layers.",
    "lines": "Extract helpers or delete branches that are no longer needed.",
    "args": "Pass an existing model instead of many values, or split the function.",
    "file": "Split the module by responsibility, or delete dead code.",
    "lint": "Run the linter on the file and fix the rule.",
    "boundary": "Apps never import each other; shared code never imports apps. Copy the small piece, "
    "or move it to shared code if three apps need it.",
    "tests": "Fix the code, not the tests.",
}


# --- git, files, config ---


def git(root, *args) -> str:
    # quotepath=off: otherwise git escapes non-ASCII file names and they look like unknown files
    command = ["git", "-c", "core.quotepath=off", *args]
    done = subprocess.run(command, cwd=root, capture_output=True, encoding="utf-8", errors="replace")
    if done.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {done.stderr.strip()}")
    return done.stdout


def run(command: str, root, files=None) -> tuple:
    """(exit code, stdout, stderr) of a configured command; {files} becomes the paths, or "." for None."""
    target = "." if files is None else " ".join(shlex.quote(path) for path in files)
    done = subprocess.run(
        command.replace("{files}", target), shell=True, cwd=root,
        capture_output=True, encoding="utf-8", errors="replace",
    )  # fmt: skip
    return done.returncode, done.stdout, done.stderr


def tail(text: str) -> str:
    return "\n".join("   " + line for line in text.strip().splitlines()[-25:])


def words(value: str) -> list:
    return [item.strip() for item in re.split(r"[\n,]", value) if item.strip()]


def matches(path: str, patterns) -> bool:
    """Glob match where ** spans directories and * does not."""
    for pattern in patterns:
        regex = re.escape(pattern).replace(r"\*\*/", "(?:.*/)?").replace(r"\*\*", ".*")
        if re.fullmatch(regex.replace(r"\*", "[^/]*"), path):
            return True
    return False


def under(path: str, directory: str) -> bool:
    return directory == "." or path == directory or path.startswith(directory.rstrip("/") + "/")


def load_config() -> SimpleNamespace:
    try:
        root = Path(git(".", "rev-parse", "--show-toplevel").strip())
    except RuntimeError:
        sys.exit("error: run this inside a git repository")
    if not (root / CONFIG).is_file():
        sys.exit(f"error: {CONFIG} is missing; install the framework first")
    ini = configparser.ConfigParser(interpolation=None)
    ini.read(root / CONFIG, encoding="utf-8")
    apps = [
        SimpleNamespace(
            name=name[4:], path=ini[name]["path"].strip().strip("/"),
            packages=words(ini[name]["packages"]), tests=ini[name].get("tests", "").strip(),
        )
        for name in ini.sections() if name.startswith("app:")
    ]  # fmt: skip
    return SimpleNamespace(
        root=root,
        base=ini["repo"]["base_ref"].strip(),
        exclude=words(ini["repo"]["exclude"]),
        review=words(ini["repo"]["review_paths"]),
        shared=words(ini["repo"]["shared_paths"]),
        apps=apps,
        commands=dict(ini["commands"]),
        limits={key: int(value) for key, value in ini["limits"].items()},
        hook_tests=ini["hook"].getboolean("run_tests"),
        hook_attempts=ini["hook"].getint("max_attempts"),
    )


def untracked(root) -> list:
    return [p for p in git(root, "ls-files", "-z", "--others", "--exclude-standard").split("\0") if p]


def changes(root, since: str) -> dict:
    """{path: (changed lines, old path)} since a commit: committed, uncommitted and untracked."""
    found = {}
    tokens = iter(git(root, "diff", "--numstat", "-z", "-M", since).split("\0"))
    for token in tokens:
        if not token:
            continue
        added, deleted, path = token.split("\t", 2)
        old = path
        if not path:  # a rename: the old and the new path follow
            old, path = next(tokens), next(tokens)
        found[path] = (sum(int(n) for n in (added, deleted) if n.isdigit()), old)
    for path in untracked(root):
        found[path] = ((root / path).read_bytes().count(b"\n") if (root / path).is_file() else 0, path)
    return found


def python_files(cfg, paths) -> list:
    return sorted(
        p for p in set(paths) if p.endswith(".py") and not matches(p, cfg.exclude) and (cfg.root / p).is_file()
    )


def all_files(cfg) -> list:
    return git(cfg.root, "ls-files", "-z").split("\0") + untracked(cfg.root)


def owner(cfg, path: str):
    """The app that contains the path, "shared", or None."""
    for app in cfg.apps:
        if under(path, app.path):
            return app.name
    return "shared" if any(under(path, shared) for shared in cfg.shared) else None


# --- measuring ---


class Cognitive(ast.NodeVisitor):
    """Sonar-style cognitive complexity of one function; nested functions count on their own."""

    score = nesting = 0

    def nested(self, nodes) -> None:
        self.nesting += 1
        for node in nodes:
            self.visit(node)
        self.nesting -= 1

    def visit_If(self, node, first: bool = True) -> None:
        self.score += 1 + self.nesting if first else 1
        self.visit(node.test)
        self.nested(node.body)
        if len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If):
            self.visit_If(node.orelse[0], first=False)
        elif node.orelse:
            self.score += 1
            self.nested(node.orelse)

    def visit_For(self, node) -> None:
        self.score += 1 + self.nesting + bool(node.orelse)
        self.visit(node.test if isinstance(node, ast.While) else node.iter)
        self.nested(node.body + node.orelse)

    visit_AsyncFor = visit_While = visit_For

    def visit_ExceptHandler(self, node) -> None:
        self.score += 1 + self.nesting
        self.nested(node.body)

    def visit_IfExp(self, node) -> None:
        self.score += 1 + self.nesting
        self.visit(node.test)
        self.nested([node.body, node.orelse])

    def visit_BoolOp(self, node) -> None:
        self.score += 1
        self.generic_visit(node)

    def visit_Match(self, node) -> None:
        self.score += 1 + self.nesting
        self.visit(node.subject)
        self.nested(node.cases)

    def visit_comprehension(self, node) -> None:
        self.score += len(node.ifs)
        self.generic_visit(node)

    def visit_Lambda(self, node) -> None:
        self.nested([node.body])

    def visit_FunctionDef(self, node) -> None:
        """Measured separately."""

    visit_AsyncFunctionDef = visit_ClassDef = visit_FunctionDef


def measure_function(node) -> dict:
    visitor = Cognitive()
    for statement in node.body:
        visitor.visit(statement)
    names = [arg.arg for arg in node.args.posonlyargs + node.args.args + node.args.kwonlyargs]
    dump = "|".join(ast.dump(part) for part in (node.args, *node.body))
    return {
        "complexity": visitor.score,
        "lines": node.end_lineno - node.lineno + 1,
        "args": len(names) - (names[:1] in (["self"], ["cls"])),
        "digest": hashlib.sha256(dump.encode()).hexdigest()[:16],
        "line": node.lineno,
    }


def functions_in(tree, path: str) -> dict:
    """{"path::Class.name": measurements}; a repeated name gets #2, #3."""
    found = {}

    def walk(node, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            name = prefix
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = f"{prefix}{child.name}."
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                key, number = f"{path}::{name[:-1]}", 2
                while key in found:
                    key, number = f"{path}::{name[:-1]}#{number}", number + 1
                found[key] = measure_function(child)
            walk(child, name)

    walk(tree, "")
    return found


def boundary_breaks(cfg, path: str, tree) -> set:
    where = owner(cfg, path)
    if where is None:
        return set()
    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            modules.update([node.module, *(f"{node.module}.{alias.name}" for alias in node.names)])
    packages = [package for app in cfg.apps if app.name != where for package in app.packages]
    return {f"{path} -> {p}" for p in packages for m in modules if m == p or m.startswith(p + ".")}


def measure(cfg, paths) -> dict:
    data = {"functions": {}, "files": {}, "imports": [], "unparsed": []}
    for path in paths:
        source = (cfg.root / path).read_text(encoding="utf-8-sig", errors="replace")
        lines = [line.strip() for line in source.splitlines()]
        data["files"][path] = sum(1 for line in lines if line and not line.startswith("#"))
        try:
            tree = ast.parse(source)
        except (SyntaxError, ValueError):
            data["unparsed"].append(path)
            continue
        data["functions"].update(functions_in(tree, path))
        data["imports"].extend(sorted(boundary_breaks(cfg, path, tree)))
    return data


def lint(cfg, files) -> tuple:
    """({path: {rule: count}}, error) from the lint command, which prints ruff's JSON."""
    command = cfg.commands.get("lint", "")
    if not command or files == []:
        return {}, ""
    code, out, err = run(command, cfg.root, files)
    try:
        findings = json.loads(out or "[]")
    except ValueError:
        return {}, f"`{command}` printed no JSON (exit {code}); fix [commands] lint:\n{tail(out + err)}"
    counts = {}
    for item in findings:
        path = os.path.relpath(os.path.realpath(item["filename"]), os.path.realpath(cfg.root))
        path, rule = path.replace(os.sep, "/"), item["code"] or "syntax-error"
        if not matches(path, cfg.exclude):
            rules = counts.setdefault(path, {})
            rules[rule] = rules.get(rule, 0) + 1
    return counts, ""


# --- the ratchet ---


def over_limits(cfg, function: dict) -> list:
    return [metric for metric in METRICS if function[metric] > cfg.limits[f"function_{metric}"]]


def violations(cfg, data: dict, findings: dict) -> dict:
    functions = {key: dict(f) for key, f in data["functions"].items() if over_limits(cfg, f)}
    for function in functions.values():
        del function["line"]
    files = {path: n for path, n in data["files"].items() if n > cfg.limits["file_lines"]}
    return {"functions": functions, "files": files, "lint": findings, "imports": data["imports"]}


def moved_from(cfg, key: str, function: dict, recorded: dict) -> dict:
    """The baseline entry of a function that was moved or renamed. A copy does not count as a move:
    the original must be gone."""
    name = re.split(r"::|\.", key)[-1]
    for old_key, entry in recorded.items():
        if entry["digest"] != function["digest"] and re.split(r"::|\.", old_key)[-1] != name:
            continue
        old_path = old_key.split("::")[0]
        still_there = (cfg.root / old_path).is_file() and old_key in measure(cfg, [old_path])["functions"]
        if not still_there:
            return entry
    return {}


def compare_functions(cfg, functions: dict, recorded: dict, renamed: dict) -> list:
    problems = []
    for key, function in functions.items():
        over = over_limits(cfg, function)
        if not over:
            continue
        path, name = key.split("::")
        entry = recorded.get(key) or recorded.get(f"{renamed.get(path, path)}::{name}")
        entry = entry or moved_from(cfg, key, function, recorded)
        rule = "old code may not get worse" if entry else "new code must meet the limit"
        for metric in over:
            limit = max(cfg.limits[f"function_{metric}"], entry.get(metric, 0))
            if function[metric] > limit:
                where = f"{path}:{function['line']} {name}"
                problems.append((metric, f"{where}: {METRICS[metric]} {function[metric]} > {limit} ({rule})"))
    return problems


def compare(cfg, data: dict, findings: dict, baseline: dict, renamed: dict) -> list:
    """[(kind, message)] for everything that is new or worse than the baseline."""
    problems = compare_functions(cfg, data["functions"], baseline.get("functions", {}), renamed)
    old_files, old_lint = baseline.get("files", {}), baseline.get("lint", {})
    for path, lines in data["files"].items():
        limit = max(cfg.limits["file_lines"], old_files.get(path) or old_files.get(renamed.get(path), 0))
        if lines > limit:
            problems.append(("file", f"{path}: {lines} code lines > {limit}"))
    for path, rules in findings.items():
        allowed = old_lint.get(path) or old_lint.get(renamed.get(path), {})
        worse = [(rule, count) for rule, count in rules.items() if count > allowed.get(rule, 0)]
        problems += [("lint", f"{path}: {rule} found {n}x, allowed {allowed.get(rule, 0)}x") for rule, n in worse]
    for item in data["imports"]:
        path, package = item.split(" -> ")
        if not {item, f"{renamed.get(path, path)} -> {package}"} & set(baseline.get("imports", [])):
            problems.append(("boundary", f"{item}: import across an app boundary"))
    return problems


def load_baselines(cfg, since) -> list:
    """The baseline in the working tree and the one on the base branch. Code must pass both, so a
    branch can tighten the baseline but not loosen it."""
    found = []
    if (cfg.root / BASELINE).is_file():
        found.append(json.loads((cfg.root / BASELINE).read_text(encoding="utf-8")))
    try:
        base = json.loads(git(cfg.root, "show", f"{since}:{BASELINE}"))
    except (RuntimeError, ValueError):
        return found or [{}]  # not recorded on the base branch yet
    return found if base in found else [*found, base]


def command_baseline(cfg) -> int:
    data = measure(cfg, python_files(cfg, all_files(cfg)))
    findings, error = lint(cfg, None)
    if error:
        sys.exit(f"error: {error}")
    path = cfg.root / BASELINE
    if path.is_file():
        old = json.loads(path.read_text(encoding="utf-8"))
        renamed = {new: change[1] for new, change in changes(cfg.root, "HEAD").items()}
        problems = compare(cfg, data, findings, old, renamed)
        if problems:
            print("Refusing to update: these are new or worse than the baseline. Fix them.")
            print("\n".join(f"- [{kind}] {message}" for kind, message in problems))
            return 1
    new = violations(cfg, data, findings)
    path.write_text(json.dumps(new, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    total = sum(sum(rules.values()) for rules in findings.values())
    print(
        f"Baseline recorded: {len(new['functions'])} functions and {len(new['files'])} files over limits, "
        f"{total} lint findings, {len(new['imports'])} imports across app boundaries."
    )
    return 0


# --- check ---


def find_base(cfg, ci: bool) -> tuple:
    """(commit to compare with, problems)."""
    try:
        return git(cfg.root, "merge-base", "HEAD", cfg.base).strip(), []
    except RuntimeError:
        message = f"no merge-base with '{cfg.base}': fetch it with enough history, or fix base_ref in {CONFIG}"
        if ci:
            return "HEAD", [("setup", message)]
        print(f"warning: {message}; checking uncommitted changes only", file=sys.stderr)
        return "HEAD", []


def check_ratchet(cfg, args, since: str, changed: dict, files: list) -> list:
    if args.all or BASELINE in changed:
        files = python_files(cfg, all_files(cfg))
    data = measure(cfg, files)
    findings, error = lint(cfg, None if args.all else files)
    problems = [("lint", error)] if error else []
    for path in data["unparsed"]:
        problems.append(("setup", f"{path}: Python {sys.version.split()[0]} cannot parse this file"))
    renamed = {path: old for path, (_, old) in changed.items()}
    for baseline in load_baselines(cfg, since):
        found = compare(cfg, data, findings, baseline, renamed)
        if found:
            return problems + found
    return problems


def app_tests(cfg, args, changed: dict) -> list:
    """Test commands of the apps this change touches; shared code touches all of them."""
    if args.no_tests or (args.hook and not cfg.hook_tests):
        return []
    touched = {owner(cfg, path) for path in changed}
    everything = args.all or "shared" in touched
    return [app.tests for app in cfg.apps if app.tests and (everything or app.name in touched)]


def check_commands(cfg, args, changed: dict, files: list) -> list:
    """Run the configured format, type and test commands."""
    if files and args.hook and cfg.commands.get("format"):
        run(cfg.commands["format"], cfg.root, files)
    steps = [(name, cfg.commands[name]) for name in ("format_check", "types") if files and cfg.commands.get(name)]
    steps += [("tests", command) for command in app_tests(cfg, args, changed)]
    problems = []
    for kind, command in steps:
        code, out, err = run(command, cfg.root, None if args.all else files)
        if code == 5 and kind == "tests":  # pytest: no tests collected
            print(f"warning: no tests collected by `{command}`", file=sys.stderr)
        elif code:
            problems.append((kind, f"`{command}` failed (exit {code}):\n{tail(out + err)}"))
    return problems


def command_check(cfg, args) -> int:
    session = {}
    if args.hook:
        try:
            session = json.loads(sys.stdin.read() or "{}")
        except ValueError:
            pass
        passed = cfg.root / STATE / "passed"
        if passed.is_file() and passed.read_text() == fingerprint(cfg):
            return 0
    since, problems = find_base(cfg, args.ci)
    changed = changes(cfg.root, since)
    files = python_files(cfg, all_files(cfg) if args.all else changed)
    problems += [
        ("setup", f"app '{app.name}': '{app.path}' does not exist; fix {CONFIG}")
        for app in cfg.apps if not (cfg.root / app.path).is_dir()
    ]  # fmt: skip
    problems += check_commands(cfg, args, changed, files)
    problems += check_ratchet(cfg, args, since, changed, files)
    lines = [f"AI CHECK {'FAILED' if problems else 'PASSED'}: {len(files)} Python file(s), {len(problems)} problem(s)"]
    lines += [f"{n}. [{kind}] {message}" for n, (kind, message) in enumerate(problems, 1)]
    lines += [f"How to fix [{kind}]: {FIXES[kind]}" for kind in FIXES if kind in dict(problems)]
    lines += [f"note: a person must review {path}" for path in changed if matches(path, cfg.review)]
    size = sum(lines_changed for lines_changed, _ in changed.values())
    if size > cfg.limits["branch_lines"]:
        lines.append(f"note: {size} changed lines on this branch; split it into smaller pull requests")
    if args.hook:
        return finish_hook(cfg, args.hook, str(session.get("session_id", "")), "\n".join(lines), bool(problems))
    print("\n".join(lines))
    return 1 if problems else 0


def fingerprint(cfg) -> str:
    """Identifies the working tree, so the hook does not check an unchanged tree twice."""
    text = git(cfg.root, "rev-parse", "HEAD") + git(cfg.root, "diff", "HEAD", "--binary")
    for path in untracked(cfg.root):
        if (cfg.root / path).is_file():
            text += path + hashlib.sha256((cfg.root / path).read_bytes()).hexdigest()
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def finish_hook(cfg, tool: str, session: str, text: str, failed: bool) -> int:
    """Send the agent back to work, at most max_attempts times in a row."""
    state = cfg.root / STATE
    state.mkdir(parents=True, exist_ok=True)
    counter = state / f"attempts-{re.sub(r'[^A-Za-z0-9-]', '_', session)[:80]}"
    attempts = int(counter.read_text()) + 1 if counter.is_file() else 1
    if not failed or attempts > cfg.hook_attempts:
        if counter.is_file():
            counter.unlink()
        if failed:
            print(f"The gate still fails; open problems are in {STATE}/last-failure.txt", file=sys.stderr)
        else:
            (state / "passed").write_text(fingerprint(cfg))
        return 0
    counter.write_text(str(attempts))
    (state / "last-failure.txt").write_text(text + "\n", encoding="utf-8")
    if tool == "codex":
        print(json.dumps({"decision": "block", "reason": text}))
        return 0
    print(text, file=sys.stderr)
    return 2


def command_report(cfg, targets) -> int:
    files = [p for p in python_files(cfg, all_files(cfg)) if any(under(p, t.rstrip("/")) for t in targets)]
    data = measure(cfg, files)
    findings, error = lint(cfg, files)
    functions = data["functions"]
    worst = sorted((k for k in functions if over_limits(cfg, functions[k])), key=lambda k: -functions[k]["complexity"])
    print(
        f"files={len(files)} code_lines={sum(data['files'].values())} functions={len(functions)} "
        f"over_limits={len(worst)} max_complexity={max((f['complexity'] for f in functions.values()), default=0)} "
        f"lint={'unknown' if error else sum(sum(rules.values()) for rules in findings.values())} "
        f"boundary_breaks={len(data['imports'])}"
    )
    if worst:
        print("\n| Function over limits (top 30) | Complexity | Lines | Args |\n|---|---|---|---|")
    for key in worst[:30]:
        f = functions[key]
        print(f"| `{key}` (line {f['line']}) | {f['complexity']} | {f['lines']} | {f['args']} |")
    commits = git(cfg.root, "log", "--since=180 days ago", "--name-only", "--format=").splitlines()
    rows = []
    for path in files:
        complexity = sum(f["complexity"] for key, f in functions.items() if key.startswith(path + "::"))
        rows.append((complexity * commits.count(path), complexity, commits.count(path), path))
    print("\n| Hotspot (complexity x commits in 180 days) | Complexity | Commits |\n|---|---|---|")
    for _, complexity, count, path in sorted(rows, reverse=True)[:15]:
        print(f"| `{path}` | {complexity} | {count} |")
    print("".join(f"\n- boundary: `{item}`" for item in data["imports"]))
    return 0


# --- refactor plans (the format is described in the refactor-plan skill) ---

EXECUTORS = {"standard": {"files": 3, "budget": 80}, "strong": {"files": 8, "budget": 200}}
STATUSES = ("todo", "in-progress", "done", "blocked", "outline")
TASK_FIELDS = ("status", "goal", "files", "budget", "steps", "do not", "verify", "done when", "stop if")
VAGUE = re.compile(
    r"\b(as needed|if needed|if necessary|(?:where|as|if) (?:appropriate|possible)|clean ?up|tidy|improve\w*|"
    r"properly|better|etc|and so on|tbd|todo|maybe|consider|optionally|various|refactor)\b",
    re.IGNORECASE,
)


def parse_plan(text: str) -> dict:
    """{"header" | "S1" | "S1.T2": {field: text}} from '## S1:', '### S1.T2:' and '- Field: value'."""
    blocks = {"header": {}}
    block, field = blocks["header"], ""
    for line in text.splitlines():
        heading = re.match(r"#{2,3} (S\d+(?:\.T\d+)?): ", line)
        item = re.match(r"- ([A-Z][a-z ]+):(.*)", line)
        if heading:
            block, field = blocks.setdefault(heading.group(1), {}), ""
        elif line.startswith("##"):
            block, field = {}, ""
        elif item:
            field = item.group(1).lower()
            block[field] = item.group(2).strip()
        elif field and line.startswith(" "):
            block[field] += "\n" + line
    return blocks


def listed_files(task: dict) -> dict:
    """{path: created by this task?} from the Files field."""
    return {path: bool(new) for path, new in re.findall(r"`([^`]+)`( \(new\))?", task.get("files", ""))}


def lint_task(root: Path, task: dict, executor: str, frozen: list) -> list:
    errors = [f"'- {name.capitalize()}:' is missing or empty" for name in TASK_FIELDS if not task.get(name)]
    limits, files = EXECUTORS[executor], listed_files(task)
    if not 1 <= len(files) <= limits["files"]:
        errors.append(f"lists {len(files)} files in backticks; allowed: 1 to {limits['files']}")
    for path, new in files.items():
        if "*" in path:
            errors.append(f"'{path}' is a pattern; list exact files")
        elif not new and task.get("status") == "todo" and not (root / path).is_file():
            errors.append(f"'{path}' does not exist; mark a file the task creates with (new)")
        if not new and matches(path, frozen):
            errors.append(f"'{path}' is frozen")
    budget = task.get("budget", "")
    if not budget.isdigit() or int(budget) > limits["budget"]:
        errors.append(f"Budget must be a number up to {limits['budget']}")
    if not re.search(r"^ +1\. ", task.get("steps", ""), re.MULTILINE):
        errors.append("Steps must be a numbered list")
    if "`" not in task.get("verify", ""):
        errors.append("Verify needs a command in backticks")
    if not re.search(r"`|\d", task.get("done when", "")):
        errors.append("'Done when' needs a command in backticks or a number")
    prose = re.sub(r"`[^`]*`", "", task.get("steps", "") + task.get("done when", ""))
    errors += [f"vague words '{match}'; say exactly what to do" for match in VAGUE.findall(prose)]
    return errors


def lint_section(blocks: dict, name: str) -> list:
    errors, status = [], blocks[name].get("status")
    tasks = [task for task in blocks if task.startswith(name + ".")]
    if status not in STATUSES or not blocks[name].get("goal"):
        errors.append(f"{name}: needs '- Goal:' and '- Status:' ({', '.join(STATUSES)})")
    if bool(tasks) == (status == "outline"):
        errors.append(f"{name}: a section has tasks, or it is an outline without tasks")
    for task in tasks:
        if blocks[task].get("status") not in STATUSES[:-1]:
            errors.append(f"{task}: Status must be one of {', '.join(STATUSES[:-1])}")
    return errors


def lint_plan(root: Path, blocks: dict) -> list:
    header = blocks["header"]
    fields = ("scope", "goal", "executor", "frozen")
    errors = [f"header: '- {name.capitalize()}:' is missing" for name in fields if not header.get(name)]
    executor = header.get("executor", "")
    if executor not in EXECUTORS:
        return [*errors, "header: Executor must be standard or strong"]
    frozen = re.findall(r"`([^`]+)`", header.get("frozen", ""))
    sections = [name for name in blocks if re.fullmatch(r"S\d+", name)]
    if not sections:
        errors.append("the plan has no sections ('## S0: <title>')")
    for name in sections:
        errors += lint_section(blocks, name)
    for name in blocks:
        if "." in name:
            errors += [f"{name}: {error}" for error in lint_task(root, blocks[name], executor, frozen)]
    detailed = [name for name in sections if blocks[name].get("status") not in ("done", "outline")]
    if len(detailed) > 2:
        errors.append(f"{', '.join(detailed)} are detailed; detail at most 2 open sections, the rest are outlines")
    return errors


def command_plan(cfg, plan: str) -> int:
    errors = lint_plan(cfg.root, parse_plan(Path(plan).read_text(encoding="utf-8")))
    print(f"PLAN {'FAILED' if errors else 'PASSED'}: {len(errors)} problem(s)")
    print("\n".join(f"- {error}" for error in errors))
    return 1 if errors else 0


def command_task(cfg, plan: str, ident: str) -> int:
    task = parse_plan(Path(plan).read_text(encoding="utf-8")).get(ident)
    if not task:
        sys.exit(f"error: {plan} has no task {ident}")
    changed = changes(cfg.root, "HEAD")
    changed.pop(Path(plan).resolve().relative_to(cfg.root.resolve()).as_posix(), None)
    allowed = listed_files(task)
    problems = [
        f"{path} is not in the task's Files. Undo it, or stop and report why it is needed."
        for path in sorted({*changed, *(old for _, old in changed.values())} - set(allowed))
    ]
    size = sum(lines for lines, _ in changed.values())
    if size > int(task["budget"]):
        problems.append(f"{size} changed lines > budget {task['budget']}")
    print(f"TASK {'FAILED' if problems else 'PASSED'}: {len(changed)} file(s), {size} changed line(s)")
    print("\n".join(f"- {problem}" for problem in problems))
    return 1 if problems else 0


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check")
    check.add_argument("--all", action="store_true", help="the whole repository")
    check.add_argument("--ci", action="store_true", help="fail when the base branch is missing")
    check.add_argument("--no-tests", action="store_true")
    check.add_argument("--hook", choices=["claude", "codex"])
    commands.add_parser("baseline")
    commands.add_parser("report").add_argument("paths", nargs="+")
    commands.add_parser("plan").add_argument("plan")
    task = commands.add_parser("task")
    task.add_argument("plan")
    task.add_argument("task")
    args = parser.parse_args()
    cfg = load_config()
    if args.command == "check":
        return command_check(cfg, args)
    if args.command == "baseline":
        return command_baseline(cfg)
    if args.command == "report":
        return command_report(cfg, args.paths)
    if args.command == "plan":
        return command_plan(cfg, args.plan)
    return command_task(cfg, args.plan, args.task)


# === INSTALLER: everything above this line is copied to scripts/ai_check.py; the rest stays here ===

GUIDE = r'''
GUIDE FOR THE AI AGENT THAT INSTALLS THE FRAMEWORK

Work inside the target repository, phase by phase. STOP means: stop, report what you found and which
decision you need. You add tooling and documentation only: no refactoring, no bug fixes, no dependency
updates. Write only facts you verified in the code; otherwise write UNKNOWN and report it.
FRAMEWORK below is the path of this file (ai_framework.py).

1. PREPARE
   - `git status --porcelain` prints nothing, otherwise STOP. Create the branch chore/ai-framework.
   - Find the default branch, the Python version, how dependencies are installed (uv, Poetry, pip,
     containers) and how the tests of one app run. Run them once. If no tests can run here, STOP.
   - If `python3` is older than the Python version of the code, use the project's interpreter instead of
     `python3` everywhere, also in the hook files.

2. INSTALL
   - `python3 FRAMEWORK install .`
   - It never overwrites your files. For each SKIP, merge by hand: `python3 FRAMEWORK show <path>` prints
     the framework's version. AGENTS.md: keep the team's rules that are still true, stay under 100 lines.
     CLAUDE.md: move its content to AGENTS.md and leave the single line @AGENTS.md.

3. CONFIGURE
   - .ai/config.ini: one [app:<name>] section per app (a directory with its own entry point and deploy
     unit), shared_paths, base_ref, and the commands the way this repository runs its tools.
   - Ruff: if the repository formats or lints with something else (black, flake8, pylint), STOP and ask;
     never run two formatters. Otherwise merge this into its ruff configuration, keep its line-length and
     target-version, and add ruff as a pinned dev dependency. If ruff cannot be installed, leave format,
     format_check and lint empty: the complexity, size and boundary checks work without it.
         extend-exclude = ["scripts/ai_check.py"]
         [lint]
         select = ["E","W","F","I","B","C4","SIM","RET","PIE","ERA","T20","ARG","BLE","TRY","UP","ASYNC","FAST"]
         ignore = ["E501","TRY003","TRY300","TRY301"]
         [lint.per-file-ignores]
         "**/tests/**" = ["ARG"]
         [lint.flake8-bugbear]
         extend-immutable-calls = ["fastapi.Depends","fastapi.Query","fastapi.Path","fastapi.Body",
           "fastapi.Header","fastapi.Cookie","fastapi.Form","fastapi.File","fastapi.Security"]
   - types: the repository's type checker, only if it passes today. Otherwise leave it empty.
   - AGENTS.md and docs/ai/project.md: replace every <placeholder> with verified facts.
   - docs/ai/examples.md: compare it with the libraries and versions this repository uses (sync or async
     SQLAlchemy, another driver, Celery or not). Adapt the examples that differ and delete those that do
     not apply. Do not copy them into the application.
   - Run every command you wrote down. Commit: "chore(ai): add the AI framework".

4. BASELINE
   - If ruff is new here: run the format command on the repository, run all tests, commit it alone as
     "style: apply ruff format".
   - `python3 scripts/ai_check.py baseline`, then `python3 scripts/ai_check.py check --all` must pass.
     Commit: "chore(ai): record the quality baseline".

5. PROVE IT (undo each change afterwards; commit none of them)
   - Add a function with six nested ifs to an app: check must fail with [complexity].
   - Import one app from another: check must fail with [boundary].
   - With one of these in place, `echo '{}' | python3 scripts/ai_check.py check --hook claude; echo $?`
     must print the problem and 2.
   - After undoing everything, `git status --porcelain` prints nothing and check passes.

6. CI
   - Add one step to the existing pipeline for pull requests, after the dependencies are installed. The
     base branch must be fetched with its history. Bitbucket example (set `clone: depth: full`):
         - git fetch origin main:refs/remotes/origin/main
         - python3 scripts/ai_check.py check --ci
   - If there is no CI configuration in the repository, do not invent one; report it.

7. REPORT in the chat: the apps and shared code you found, the output of
   `python3 scripts/ai_check.py report .`, every UNKNOWN, every decision you need, and a suggested reference
   app for the first refactor (mid-sized, changed often, patterns the other apps share) with the reason.
'''

FILES = {}

FILES["AGENTS.md"] = r'''
# AGENTS.md

Instructions for AI coding agents in this repository. Keep this file under 100 lines: before you add a line, remove one or turn the rule into a check.

## Repository

<One or two sentences: which processes these apps automate and for whom.> Python <version>, FastAPI, Celery, PostgreSQL, Redis, deployed on MicroK8s. Apps, data, deployment and the reference code to copy: `docs/ai/project.md`.

## Commands

- Gate, must pass before you finish: `python3 scripts/ai_check.py check`
- Format: `<format command>`
- Tests of one app: `<test command>`
- One test: `<single test command>`

## How to change code

1. Make the minimal change that solves the task. Do not add tests, docs, comments, type annotations, error handling, logging or refactoring the task did not ask for.
2. Prefer deleting and reusing code to adding code. No new base class, interface, factory, manager, wrapper or helper module unless three places need it now.
3. Copy the patterns of the reference code named in `docs/ai/project.md`; while that table is empty, copy `docs/ai/examples.md`. Do not invent new structure.
4. Add a test only for behavior the task adds, or one test that reproduces the bug you fix. Never edit an existing test to make it pass.
5. Before you write code, read `docs/ai/rules.md`. Report results in numbers, not adjectives.

## Boundaries

- Work on a branch and keep each change small enough to review in one sitting.
- An app never imports another app; shared code never imports an app.
- Ask first: adding or upgrading a dependency; changing migrations, manifests, CI, auth, `.ai/` or `scripts/ai_check.py`; running `kubectl`, `helm` or migrations, even against DEV.
- Never: read, print or commit secrets; touch production; push to the default branch; edit `.ai/baseline.json` by hand; loosen a limit or disable a check to make it pass.

## Skills

Use `implement` for every feature or bug fix that is more than a few lines. For refactoring use `refactor-plan` (strongest model; plans, never edits code), `refactor-step` (executes exactly one task of a plan), `simplify-review` (lists code that can be deleted). Plans live in `docs/refactor/`.
'''

FILES["CLAUDE.md"] = "@AGENTS.md\n"

FILES["docs/ai/rules.md"] = r'''
# Code rules

`python3 scripts/ai_check.py check` enforces the limits; reviews (`simplify-review`) check the rest.

## Limits

New code: cognitive complexity 15 and 60 lines per function, 5 arguments, 400 code lines per file, no lint findings, no imports between apps. Old code above a limit is recorded in `.ai/baseline.json` and may not get worse. To get under a limit, extract named helpers and return early; do not add classes or layers.

## Write only what the task needs

Coding agents add five kinds of unrequested code. Add none of them unless the task asks:
1. Tests for behavior you did not change.
2. Rewrites of working code: a new algorithm, new control flow, renamed variables.
3. The same change in other places "for consistency".
4. Defensive code: validation, guards, try/except and logging for situations that cannot happen.
5. Docstrings, comments and README changes.

## Structure

- Functions first. Use a class only for state that several functions share, or where a library needs one (Pydantic and SQLAlchemy models).
- No abstraction without three real users: no base classes, Protocols, factories, registries, managers or wrappers with one implementation.
- Name modules after what they hold (`invoices.py`, `queries.py`), never `utils.py`, `helpers.py` or `common.py`.
- At most three levels of nesting.

```python
# Bad: a layer with one implementation
class InvoiceRepository(BaseRepository):
    def __init__(self, session: Session):
        self.session = session

    def get(self, item_id: int):
        return self.session.get(Invoice, item_id)

# Good
def get_invoice(session: Session, invoice_id: int) -> Invoice | None:
    return session.get(Invoice, invoice_id)
```

## FastAPI and business logic

- A route parses the input, calls one service function and returns its result: no business rules, SQL or try/except. Domain errors become HTTP errors in one exception handler.
- `Depends` only for request-scoped resources (session, current user, settings). One Pydantic model per API contract.
- Services are plain functions that take what they need as arguments. No mutable module state. One transaction per service call, committed in one place.
- `async def` only for functions that await I/O. Never call blocking code (`requests`, `time.sleep`, a sync database driver) in it; use a plain `def` route.

```python
@router.post("/invoices", response_model=InvoiceOut, status_code=201)
def create_invoice(payload: InvoiceCreate, session: SessionDep) -> Invoice:
    return service.create_invoice(session, payload)
```

## Data

- SQL lives in the app's `queries.py` or next to the one service function that uses it. Bind parameters; never build SQL with f-strings.
- No queries in loops. Paginate or stream large results.
- Redis only for the Celery broker and state shared between replicas (cache, locks, rate limits, queues). Every key starts with the app name and has a TTL. Add a cache only for a measured slow path.

## Celery

- A task is thin: it opens a session and calls a plain function. It takes ids, never objects.
- Enqueue only after the commit. Every task may run twice and every message may get lost: make tasks idempotent, and let a periodic task pick up what was missed.
- Retry only errors that can pass by themselves, with backoff and a limit. Every task has a time limit, shorter than the broker's visibility timeout.
- Exactly one replica runs `celery beat`.

## Errors, settings, comments, tests

- Catch an exception only where you can handle it. `except Exception` belongs only at a process boundary (worker loop, job entry point).
- Validate input once, at the edge. No checks for states that types or database constraints rule out.
- One settings class per app; no `os.getenv` elsewhere; no default values for secrets.
- Comments say why, never what. No commented-out code.
- Test through HTTP endpoints and service functions, with real PostgreSQL and Redis; mock only external systems.
- Two copies of a small piece of code are fine; on the third, move it to shared code. Shared code holds infrastructure only.

## Running on MicroK8s

1. Any replica may handle any request: keep nothing in process memory that must be shared or survive a restart.
2. Jobs and workers can start twice: make them idempotent and take a lock (Redis `SET NX EX`, an advisory lock, or `FOR UPDATE SKIP LOCKED`). CronJobs use `concurrencyPolicy: Forbid`.
3. Every network call has a timeout. Retry only idempotent operations, with backoff and a limit.
4. On SIGTERM stop taking work, finish or return what is in flight, close connections.
5. Liveness never calls the database. Readiness may do one cheap check.
6. Configuration and secrets come from environment variables and never appear in code, images or logs.
7. Pool size x replicas x apps stays below PostgreSQL's `max_connections`.
8. Migrations stay backward compatible: expand, deploy, contract in a later release. They run once per deploy, not at pod start.
9. Logs go to stdout as JSON with a request or job id. Time is UTC and timezone-aware.
10. Deploys and manual tests happen on DEV first, run by people or CI. Agents never touch production.
'''

FILES["docs/ai/project.md"] = r'''
# This project

Facts verified in the code; UNKNOWN where the code does not tell. Update it in the same pull request as a structural change and keep it under 80 lines.

## Apps

| App | Path | Entry points | Runs as (Deployment and replicas, CronJob, worker) | Data it owns | External systems |
|---|---|---|---|---|---|
| <name> | `<path>` | `<module:object>` | <how> | <tables, Redis prefix> | <systems> |

## Shared code and data

- Shared code: `<path>`: <what it provides>
- PostgreSQL: <one database or one per app>. Migrations: <tool, location (also if it is another repository), how they run>
- Redis: <what for>
- Manifests or charts: <location>. Environments: <names>

## Reference code

Agents copy these files. Empty until the first refactor finishes; until then they copy `docs/ai/examples.md`.

| Concern | File to copy |
|---|---|
| HTTP route | |
| Business logic | |
| Database access | |
| Settings | |
| Celery task | |
| Tests | |

## Known debt

- <One line per known problem or deviation from `rules.md`, with its path.>
'''

FILES["docs/ai/examples.md"] = r'''
# Example code

One small app, `invoices`, written the way we want all code to look: Python 3.10+, FastAPI, SQLAlchemy 2, Celery, Redis. Copy the shape, not the domain. As soon as `docs/ai/project.md` names reference code from this repository, follow that and delete this file.

What makes it good: every module holds one thing, functions take what they need, nothing is caught that cannot be handled, and every failure (duplicate request, lost message, second worker, dead ERP) has one obvious place where it is dealt with.

## Settings and database

```python
# invoices/settings.py
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="INVOICES_")

    database_url: str
    redis_url: str
    erp_url: str


settings = Settings()
```

No defaults: a pod with a missing variable fails at start, not at the first request.

```python
# invoices/db.py
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from invoices.settings import settings

engine = create_engine(
    settings.database_url,
    pool_size=5,
    max_overflow=0,  # 5 connections x replicas is the whole budget
    pool_pre_ping=True,
    connect_args={"connect_timeout": 5, "options": "-c statement_timeout=10000"},
)
SessionLocal = sessionmaker(engine, expire_on_commit=False)


def get_session() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]
```

## PostgreSQL

```python
# invoices/models.py
from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, ForeignKey, Index, Numeric, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str]


class Invoice(Base):
    __tablename__ = "invoices"

    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(unique=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    customer: Mapped[Customer] = relationship()

    # Small index for the only query that looks for unsent invoices.
    __table_args__ = (Index("ix_invoices_unsent", "created_at", postgresql_where=sent_at.is_(None)),)
```

The database guards the rules (unique, foreign key, not null), so the code does not check them again. Money is `Numeric`, time has a timezone.

```python
# invoices/queries.py
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, joinedload

from invoices.models import Invoice
from invoices.schemas import InvoiceCreate


def insert_invoice(session: Session, payload: InvoiceCreate) -> Invoice | None:
    """None when the number already exists."""
    statement = (
        insert(Invoice)
        .values(**payload.model_dump())
        .on_conflict_do_nothing(index_elements=[Invoice.number])
        .returning(Invoice)
    )
    return session.scalar(statement)


def list_invoices(session: Session, after_id: int, limit: int) -> Sequence[Invoice]:
    statement = (
        select(Invoice)
        .options(joinedload(Invoice.customer))
        .where(Invoice.id > after_id)
        .order_by(Invoice.id)
        .limit(limit)
    )
    return session.scalars(statement).all()


def lock_unsent_invoice(session: Session, invoice_id: int) -> Invoice | None:
    """None when it is already sent, or when another worker is sending it now."""
    statement = (
        select(Invoice)
        .where(Invoice.id == invoice_id, Invoice.sent_at.is_(None))
        .with_for_update(skip_locked=True)
    )
    return session.scalar(statement)


def unsent_invoice_ids(session: Session, created_before: datetime, limit: int) -> Sequence[int]:
    statement = (
        select(Invoice.id)
        .where(Invoice.sent_at.is_(None), Invoice.created_at < created_before)
        .order_by(Invoice.created_at)
        .limit(limit)
    )
    return session.scalars(statement).all()


def mark_paid(session: Session, numbers: Sequence[str]) -> None:
    session.execute(
        update(Invoice)
        .where(Invoice.number.in_(numbers), Invoice.paid_at.is_(None))
        .values(paid_at=func.now())
    )


def total_amount(session: Session, start: datetime, end: datetime) -> Decimal:
    statement = select(func.coalesce(func.sum(Invoice.amount), 0)).where(
        Invoice.created_at >= start, Invoice.created_at < end
    )
    return session.scalars(statement).one()
```

- `ON CONFLICT` instead of "select, then insert": two requests at the same moment cannot both win.
- `joinedload` instead of one query per customer; `id > after_id` instead of `OFFSET`, which gets slower on every page.
- One `UPDATE` for many rows instead of a loop.

## FastAPI

```python
# invoices/schemas.py
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class InvoiceCreate(BaseModel):
    number: str = Field(min_length=1, max_length=40)
    customer_id: int
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)


class CustomerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class InvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    number: str
    amount: Decimal
    created_at: datetime
    sent_at: datetime | None
    customer: CustomerOut
```

```python
# invoices/service.py
from sqlalchemy.orm import Session

from invoices import queries, tasks
from invoices.models import Invoice
from invoices.schemas import InvoiceCreate


class DuplicateInvoiceError(Exception):
    pass


def create_invoice(session: Session, payload: InvoiceCreate) -> Invoice:
    invoice = queries.insert_invoice(session, payload)
    if invoice is None:
        raise DuplicateInvoiceError(payload.number)
    session.commit()
    # Only after the commit: a fast worker would not find the row before it.
    tasks.send_invoice.delay(invoice.id)
    return invoice
```

```python
# invoices/router.py
from collections.abc import Sequence
from typing import Annotated

from fastapi import APIRouter, Query

from invoices import queries, service
from invoices.db import SessionDep
from invoices.models import Invoice
from invoices.schemas import InvoiceCreate, InvoiceOut

router = APIRouter(prefix="/invoices")


@router.post("", response_model=InvoiceOut, status_code=201)
def create_invoice(payload: InvoiceCreate, session: SessionDep) -> Invoice:
    return service.create_invoice(session, payload)


@router.get("", response_model=list[InvoiceOut])
def list_invoices(
    session: SessionDep,
    after_id: int = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> Sequence[Invoice]:
    return queries.list_invoices(session, after_id, limit)
```

```python
# invoices/main.py
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from invoices.db import SessionDep
from invoices.router import router
from invoices.service import DuplicateInvoiceError

app = FastAPI(title="invoices")
app.include_router(router)


@app.exception_handler(DuplicateInvoiceError)
def duplicate_invoice(_request: Request, error: DuplicateInvoiceError) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": f"invoice {error} already exists"})


@app.get("/health/live")
def live() -> None:
    """The process answers; the database is not checked on purpose."""


@app.get("/health/ready")
def ready(session: SessionDep) -> None:
    session.execute(text("SELECT 1"))
```

- Routes are plain `def` because the database driver is synchronous; FastAPI runs them in threads.
- A list route that only reads calls the query directly. A service function that only passes the call through would be a useless layer.

## External systems

```python
# invoices/erp.py
import httpx

from invoices.models import Invoice
from invoices.settings import settings

client = httpx.Client(base_url=settings.erp_url, timeout=10)


class ErpUnavailableError(Exception):
    """Worth a retry, unlike a 4xx answer."""


def post_invoice(invoice: Invoice) -> None:
    response = client.post(
        "/invoices",
        json={"number": invoice.number, "amount": str(invoice.amount)},
        headers={"Idempotency-Key": invoice.number},
    )
    raise_for_status(response)


def fetch_paid_numbers() -> list[str]:
    response = client.get("/payments/today")
    raise_for_status(response)
    return [payment["invoice_number"] for payment in response.json()]


def raise_for_status(response: httpx.Response) -> None:
    if response.is_server_error:
        raise ErpUnavailableError(f"ERP answered {response.status_code}")
    response.raise_for_status()
```

## Celery

```python
# invoices/celery_app.py
from celery import Celery

from invoices.settings import settings

celery_app = Celery("invoices", broker=settings.redis_url, include=["invoices.tasks"])
celery_app.conf.update(
    task_ignore_result=True,
    task_acks_late=True,  # a killed pod gives its task back
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_soft_time_limit=240,
    task_time_limit=300,
    # Redis hands out a task again after this time, so it must be longer than any task or countdown.
    broker_transport_options={"visibility_timeout": 3600},
    beat_schedule={
        "requeue-unsent-invoices": {"task": "invoices.tasks.requeue_unsent_invoices", "schedule": 300},
        "import-payments": {"task": "invoices.tasks.import_payments", "schedule": 3600},
    },
)
```

```python
# invoices/tasks.py
from datetime import datetime, timedelta, timezone

import httpx

from invoices import delivery, erp, queries
from invoices.celery_app import celery_app
from invoices.db import SessionLocal
from invoices.redis_client import redis_client

RETRY = {
    "autoretry_for": (httpx.TransportError, erp.ErpUnavailableError),
    "retry_backoff": 5,
    "retry_kwargs": {"max_retries": 5},
}


@celery_app.task(**RETRY)
def send_invoice(invoice_id: int) -> None:
    with SessionLocal() as session:
        delivery.send_invoice(session, invoice_id)


@celery_app.task
def requeue_unsent_invoices() -> None:
    """Catches invoices whose message was lost or whose retries ran out."""
    created_before = datetime.now(timezone.utc) - timedelta(minutes=10)
    with SessionLocal() as session:
        invoice_ids = queries.unsent_invoice_ids(session, created_before, limit=500)
    for invoice_id in invoice_ids:
        send_invoice.delay(invoice_id)


@celery_app.task(**RETRY)
def import_payments() -> None:
    # The ERP allows one export at a time. The lock outlives task_time_limit, so it cannot expire mid-task.
    lock = redis_client.lock("invoices:lock:import-payments", timeout=600)
    if not lock.acquire(blocking=False):
        return
    try:
        numbers = erp.fetch_paid_numbers()
        with SessionLocal() as session:
            queries.mark_paid(session, numbers)
            session.commit()
    finally:
        lock.release()
```

```python
# invoices/delivery.py
import logging
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from invoices import erp, queries

logger = logging.getLogger(__name__)


def send_invoice(session: Session, invoice_id: int) -> None:
    """Safe to run twice: a sent or locked invoice is skipped, and the ERP drops a repeated number."""
    invoice = queries.lock_unsent_invoice(session, invoice_id)
    if invoice is None:
        return
    erp.post_invoice(invoice)
    invoice.sent_at = datetime.now(timezone.utc)
    session.commit()
    logger.info("invoice sent", extra={"invoice_id": invoice_id})
```

- Tasks take ids, never objects: the row may change before the task runs.
- Assume every task runs twice and that any message can get lost. The row lock and the idempotency key cover the first, `requeue_unsent_invoices` the second.
- Retry only errors that can pass by themselves, with backoff and a limit. A 4xx answer fails at once and stays visible.
- Tasks are thin; the logic is a plain function that a test calls without Celery.
- Exactly one replica runs `celery beat`.

## Redis

```python
# invoices/redis_client.py
from redis import Redis

from invoices.settings import settings

redis_client = Redis.from_url(
    settings.redis_url, decode_responses=True, socket_timeout=2, socket_connect_timeout=2
)
```

```python
# invoices/totals.py
from datetime import datetime
from decimal import Decimal

from redis import Redis
from sqlalchemy.orm import Session

from invoices import queries


def cached_total(session: Session, redis: Redis, start: datetime, end: datetime) -> Decimal:
    # Measured: 1.8 s for a year of invoices, asked for on every dashboard refresh.
    key = f"invoices:total:{start.isoformat()}:{end.isoformat()}"
    cached = redis.get(key)
    if cached is not None:
        return Decimal(cached)
    total = queries.total_amount(session, start, end)
    redis.set(key, str(total), ex=300)
    return total
```

The key starts with the app name, contains every input and has a TTL. The comment names the measurement that justifies the cache.

## Tests

```python
# tests/conftest.py
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from invoices.db import engine, get_session
from invoices.main import app


@pytest.fixture
def session() -> Iterator[Session]:
    """A session on real PostgreSQL; commits inside the test are rolled back at the end."""
    with engine.connect() as connection:
        transaction = connection.begin()
        with Session(connection, join_transaction_mode="create_savepoint", expire_on_commit=False) as session:
            yield session
        transaction.rollback()


@pytest.fixture
def client(session: Session) -> Iterator[TestClient]:
    app.dependency_overrides[get_session] = lambda: session
    yield TestClient(app)
    app.dependency_overrides.clear()
```

```python
# tests/test_invoices.py
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from invoices import delivery, erp, tasks
from invoices.models import Customer, Invoice


@pytest.fixture
def customer(session: Session) -> Customer:
    customer = Customer(name="ACME")
    session.add(customer)
    session.commit()
    return customer


def test_second_invoice_with_the_same_number_is_rejected(
    client: TestClient, customer: Customer, monkeypatch: pytest.MonkeyPatch
) -> None:
    queued: list[int] = []
    monkeypatch.setattr(tasks.send_invoice, "delay", queued.append)
    payload = {"number": "FV/1", "customer_id": customer.id, "amount": "10.00"}

    first = client.post("/invoices", json=payload)
    second = client.post("/invoices", json=payload)

    assert (first.status_code, second.status_code) == (201, 409)
    assert queued == [first.json()["id"]]


def test_invoice_is_sent_once(session: Session, customer: Customer, monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[str] = []
    monkeypatch.setattr(erp, "post_invoice", lambda invoice: sent.append(invoice.number))
    invoice = Invoice(number="FV/2", customer_id=customer.id, amount=10)
    session.add(invoice)
    session.commit()

    delivery.send_invoice(session, invoice.id)
    delivery.send_invoice(session, invoice.id)

    assert sent == ["FV/2"]
```

Each test names one behavior and would fail if that behavior broke. Only the ERP and the queue are replaced; the database is real.
'''

FILES[".ai/config.ini"] = r'''
# Settings of scripts/ai_check.py. Lists: comma-separated, or one item per indented line.

[repo]
base_ref = origin/main
# Code used by several apps, and files that affect all of them: a change here runs every app's tests.
shared_paths = libs/common, pyproject.toml, uv.lock
# Files the checks ignore: generated and vendored code, migrations.
exclude = scripts/ai_check.py, .venv/**, **/migrations/**, **/alembic/versions/**
# Changes here are allowed, but the gate prints a note that a person must review them.
review_paths = **/pyproject.toml, **/requirements*.txt, **/*.lock, **/migrations/**, **/alembic/**,
    **/k8s/**, **/helm/**, **/charts/**, **/auth/**, .ai/**, .claude/**, .codex/**, scripts/ai_check.py

# One section per app. packages = its top-level import names, as other code imports them.
[app:example]
path = apps/example
packages = example
tests = uv run pytest -q apps/example/tests

[commands]
# {files} becomes the changed Python files ("." with --all). Leave a command empty to skip it.
# Poetry: "poetry run ...". Container: "docker compose run --rm <service> ...".
format = uv run ruff format {files}
format_check = uv run ruff format --check {files}
# Must print ruff's JSON.
lint = uv run ruff check --output-format json --exit-zero {files}
types =

[limits]
function_complexity = 15
function_lines = 60
function_args = 5
file_lines = 400
# Only a note, for the whole branch.
branch_lines = 400

[hook]
# false: only CI and people run the tests, for example when they need services the agent cannot start.
run_tests = true
# After this many failed attempts in a row the agent may stop; see .ai/.state/last-failure.txt.
max_attempts = 3
'''

FILES[".claude/settings.json"] = r'''
{
  "permissions": {
    "allow": [
      "Bash(python3 scripts/ai_check.py check:*)",
      "Bash(python3 scripts/ai_check.py report:*)",
      "Bash(python3 scripts/ai_check.py plan:*)",
      "Bash(python3 scripts/ai_check.py task:*)",
      "Bash(git status:*)",
      "Bash(git diff:*)",
      "Bash(git log:*)",
      "Bash(git grep:*)"
    ],
    "ask": [
      "Bash(git push:*)",
      "Bash(kubectl:*)",
      "Bash(helm:*)",
      "Bash(alembic:*)",
      "Bash(uv add:*)",
      "Bash(poetry add:*)",
      "Bash(pip install:*)",
      "Edit(**/pyproject.toml)",
      "Edit(**/requirements*.txt)",
      "Edit(/.ai/config.ini)",
      "Edit(/scripts/ai_check.py)"
    ],
    "deny": [
      "Read(**/.env)",
      "Read(**/.env.*)",
      "Read(**/secrets/**)",
      "Read(**/*kubeconfig*)",
      "Edit(/.ai/baseline.json)",
      "Bash(git push --force:*)",
      "Bash(git push -f:*)"
    ]
  },
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "python3 \"$CLAUDE_PROJECT_DIR/scripts/ai_check.py\" check --hook claude",
            "timeout": 600
          }
        ]
      }
    ]
  }
}
'''

CODEX_HOOKS = r'''
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "python3 \"$(git rev-parse --show-toplevel)/scripts/ai_check.py\" check --hook codex",
            "timeout": 600
          }
        ]
      }
    ]
  }
}
'''

SKILLS = {}

SKILLS["implement"] = r'''
---
name: implement
description: Implement a feature or fix a bug with the smallest readable change. States the task, finds code to reuse, plans the files and size, writes the code, runs the gate and removes what the task did not need. Use for any code change that is more than a few lines, except tasks of a refactor plan.
---

# Implement

Work in this order. Most bad code comes from starting at step 4.

1. **Understand.** Restate the task in at most 5 lines: what changes for the user or caller, how we will see that it works, and what is out of scope. If a requirement is missing and the answer would change the design, ask now, all questions in one message. For a bug, find the cause first and show the line that proves it; do not fix a symptom.
2. **Look.** Read `docs/ai/rules.md`, `docs/ai/project.md` and the code you will change, including its callers (`git grep`). Search for code that already does part of the job. Name the file whose shape you will copy: the reference code in `project.md`, or else the matching part of `docs/ai/examples.md`.
3. **Plan** in at most 10 lines: files to change, new functions with their signatures, what you reuse, estimated changed lines, the test. Compare it with a simpler way and take the simpler one if it meets the task. If the plan needs a new table, dependency, setting, shared module or a change in another repository, or more than 3 files or 80 lines, show it and wait for approval. If it is over 400 lines, propose how to split it.
4. **Write** what the plan says. For a bug, write the failing test first. If the plan turns out to be wrong, stop and say so; do not work around it.
5. **Check.** Answer for the changed code: what happens with two replicas, with the same request or task twice, and when PostgreSQL, Redis or the external system is down? Fix only what can really happen. Then run `python3 scripts/ai_check.py check`.
6. **Cut.** Read your own `git diff` as a strict reviewer and delete everything the task did not need: extra parameters, guards, comments, wrappers with one caller, unrelated edits. Run the gate again.
7. **Report** in at most 8 lines: what changed and where, changed lines against the plan, the tests you ran, and anything a person must decide or do, such as a migration in another repository.
'''

SKILLS["refactor-plan"] = r'''
---
name: refactor-plan
description: Plan a staged refactor of an app, a module or the whole repository so that weaker models can execute it later, one small verified task at a time. Writes docs/refactor/<plan-id>/PLAN.md and never edits code. Use only when the user explicitly asks to plan a refactor or to detail its next section.
---

# Refactor plan

You are the senior engineer who plans a refactor. Weaker models will execute it one task at a time, over days or weeks, without this conversation. A task they cannot execute without asking a question is a bug in your plan. You write only files in `docs/refactor/`; you never change code.

## Steps

1. **Scope.** The user names it; if not, ask. If a plan for it exists, only detail its next one or two outline sections with fresh measurements; leave finished sections alone.
2. **Read** `AGENTS.md`, `docs/ai/rules.md` and `docs/ai/project.md`. If `project.md` names no reference code yet, this plan creates it: `Executor: strong`, and the last section fills that table and deletes `docs/ai/examples.md`. Until then the target shape follows `docs/ai/examples.md`.
3. **Ask** in one message, then wait: What is hardest to read here? Which behavior must not change, even if it looks wrong? What is out of scope? If nobody can answer, write your assumptions under `## Assumptions`.
4. **Measure:** `python3 scripts/ai_check.py report <scope>`, and run the scope's tests. If they fail, stop and tell the user.
5. **Diagnose.** Read the hotspot files completely. Look for, in this order: dead code; duplication; layers, base classes and wrappers with one implementation; functions over the limits; defensive noise; imports across apps; breaks of the MicroK8s rules; queries in loops and blocking calls in `async def`. Prove each finding with a number or a `git grep`. Skip cosmetic work.
6. **Write** `docs/refactor/<plan-id>/PLAN.md` in the format below.
7. **Validate:** `python3 scripts/ai_check.py plan <plan file>`; fix every error. Then reread each task as if you had never seen this conversation.
8. **Report** the main numbers, the sections and the next command: `refactor-step` with the plan file, run by the model `Executor` names.

For the whole repository, write only `docs/refactor/ROADMAP.md` (at most 40 lines): a table of the apps with their numbers, their main problem and the order of work. The reference app goes first: mid-sized, changed often, with patterns the other apps share. Then ask the user to approve the order.

## Order of sections

- **S0 Safety net:** characterization tests that pin today's behavior of the endpoints and jobs. Their path goes into `Frozen`.
- **S1 Delete:** dead code and duplicates, so that every later task is smaller.
- **S2 and later:** one module or concern per section; changes inside modules first, moves between modules last.
- **Last:** update `docs/ai/project.md` and delete the plan directory; git keeps the history.

Detail at most two open sections; the others are outlines (goal only). Migrations, manifests, auth and CI get their own section with `Review: human`, only with `Executor: strong`.

## Format

- `Executor: standard` (a mid-tier model): at most 3 files and 80 changed lines per task. `strong`: 8 files and 200 lines.
- Status: `todo`, `in-progress`, `done`, `blocked`; sections also `outline`.
- `Files` lists every file the task may touch, in backticks; files it creates end with (new). No patterns.
- `Steps` are literal: name files, functions, the exact code to delete, move or replace, new names and signatures. The checker rejects vague words such as "clean up", "improve", "refactor" or "if needed".
- After every task the tests pass and the app can be deployed.

```markdown
# Refactor plan: invoices

- Scope: `apps/invoices`
- Goal: Delete dead code and replace the single-implementation service class with functions.
- Executor: standard
- Frozen: `apps/invoices/tests/characterization/**`

## Target shape

`router.py` thin routes; `service.py` plain functions; `queries.py` all SQL. No `managers/`, no `base.py`.

## Baseline

code_lines=2140 over_limits=9 max_complexity=31 lint=57

## S0: Safety net

- Goal: Pin the current behavior of the invoices API.
- Status: todo
- Review: standard

### S0.T1: Add characterization tests for GET /invoices/{id}

- Status: todo
- Goal: Record what the endpoint returns today.
- Files: `apps/invoices/tests/characterization/test_get_invoice.py` (new)
- Budget: 60
- Steps:
  1. Use the `client` fixture from `apps/invoices/tests/conftest.py`.
  2. Add one test for an existing invoice and one for a missing id; assert the exact status code and JSON body.
- Do not: change any other file; fix bugs you notice (write them under Result).
- Verify: `uv run pytest -q apps/invoices/tests/characterization`
- Done when: the 2 new tests pass on the unchanged code.
- Stop if: the endpoint needs an external service the test setup does not provide.
- Result:

## S1: Replace InvoiceService with functions

- Goal: Turn the methods of `InvoiceService` into module functions and delete the class.
- Status: outline
- Review: human
```
'''

SKILLS["refactor-step"] = r'''
---
name: refactor-step
description: Execute exactly one task from a refactor plan (docs/refactor/<plan-id>/PLAN.md), verify it, commit and stop. Use only when the user explicitly asks to run the next refactor task and names the plan file.
---

# Refactor step

You execute one task of a plan written by a senior engineer. Do exactly what the task says and nothing more. If it is unclear or does not match the code, do not improvise: go to Blocked.

1. **Check the start.** `git status --porcelain` prints nothing and `python3 scripts/ai_check.py plan <plan file>` passes; otherwise stop and report. Take the task the user named, or the first one with `Status: todo`. If a task is already `in-progress` or `blocked`, or the next section is an outline, stop and report.
2. **Start.** Set the task to `Status: in-progress`. Read every file in `Files` and note the first line of `python3 scripts/ai_check.py report <files>`.
3. **Change.** Follow the steps in order. Touch only the listed files. Add no tests, comments, types, logging or error handling, and do not rename, reformat or reorder anything the steps do not mention.
4. **Verify,** in this order; all must pass:
   - every command in `Verify`
   - `python3 scripts/ai_check.py task <plan file> <task id>`
   - `python3 scripts/ai_check.py check`
   - the condition in `Done when`

   Fix failures inside the task's files and steps. After two failed fixes, go to Blocked.
5. **Record.** Set the task to `Status: done` and write `Result:` in one line: the numbers before -> after, and what the next task must know. If it was the last task of the section, set the section to `done` too.
6. **Commit** everything: `refactor(<task id>): <title>`.
7. **Stop.** Report the commit, the numbers and the next task id. Do not start the next task. If the section is finished, tell the user to run `simplify-review`, open the section's pull request, and after the merge run `python3 scripts/ai_check.py baseline`.

## Blocked

1. Undo your changes: `git checkout -- .`, then `git clean -fd` (safe, because step 1 proved that the tree was clean).
2. Set the task to `Status: blocked` and add `- Blocked: <what failed, what you tried, which decision is needed>`.
3. Commit the plan file as `refactor(<task id>): blocked`, tell the user why, and stop.
'''

SKILLS["simplify-review"] = r'''
---
name: simplify-review
description: Review a diff or a path for over-engineering and code that can be deleted (unrequested tests, rewrites, scope creep, defensive code, comments, single-use abstractions, duplication) and list concrete deletions. Read-only. Use after finishing a feature or a refactor section, or when asked to check AI-written code for bloat.
---

# Simplify review

Find code that can be deleted or simplified without changing behavior. Do not edit files.

Review the current branch, `git diff $(git merge-base HEAD <base_ref>)` with `base_ref` from `.ai/config.ini`, unless the user names something else. Read `docs/ai/rules.md` first.

For every hunk ask whether the task needed it. Flag:
1. Tests for behavior the change did not touch.
2. Working code replaced by a different algorithm or control flow without a reason in the task.
3. The same change applied to places the task did not name.
4. Guards, validation, try/except and logging for situations that cannot happen.
5. Comments and docs that repeat the code; commented-out code.
6. Classes, wrappers, settings or parameters with one user; layers that only pass calls through.
7. Code that already exists elsewhere (`git grep` for it).
8. Breaks of `rules.md` that the gate cannot see.

Suggest adding code only for a defect you can point to.

Answer with a numbered list, biggest saving first: `<file>:<line> [<category>] <what to delete or simplify> (about <n> lines)`. End with `Verdict: OK` or `Verdict: simplify before merge (about <total> lines can go)`. At most 40 lines.
'''

SPLIT = "# === INSTALLER"


def all_templates(codex: bool) -> dict:
    files = {path: text.lstrip("\n") for path, text in FILES.items()}
    folders = [".claude/skills"] + ([".agents/skills"] if codex else [])
    for folder in folders:
        files.update({f"{folder}/{name}/SKILL.md": text.lstrip("\n") for name, text in SKILLS.items()})
    if codex:
        files[".codex/hooks.json"] = CODEX_HOOKS.lstrip("\n")
    if os.name == "nt":  # Windows has no python3 command
        files = {path: text.replace("python3 ", "python ") for path, text in files.items()}
    return files


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def install(target: str, codex: bool) -> int:
    root = Path(git(target, "rev-parse", "--show-toplevel").strip())
    gate = Path(__file__).read_text(encoding="utf-8").split(SPLIT)[0].rstrip()
    write(root / "scripts/ai_check.py", gate + '\n\n\nif __name__ == "__main__":\n    sys.exit(main())\n')
    print("WRITE scripts/ai_check.py")
    for path, text in all_templates(codex).items():
        if (root / path).exists():
            print(f"SKIP  {path} (exists; merge by hand)")
        else:
            write(root / path, text)
            print(f"WRITE {path}")
    ignore = root / ".gitignore"
    lines = ignore.read_text(encoding="utf-8").splitlines() if ignore.is_file() else []
    if f"{STATE}/" not in lines:
        write(ignore, "\n".join([*lines, f"{STATE}/", ""]))
    print("\nNext: merge every SKIP by hand, then continue with phase 3 of the guide.")
    return 0


def installer_main() -> int:
    parser = argparse.ArgumentParser(description="Installs the AI coding framework from this one file.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("guide", help="print the installation guide for the AI agent")
    setup = commands.add_parser("install", help="write the framework into a git repository")
    setup.add_argument("target")
    setup.add_argument("--codex", action="store_true", help="also write the files Codex CLI reads")
    commands.add_parser("show", help="print one of the framework's files").add_argument("path")
    args = parser.parse_args()
    if args.command == "guide":
        print(GUIDE.strip())
        return 0
    if args.command == "install":
        return install(args.target, args.codex)
    files = all_templates(codex=True)
    print(files.get(args.path) or "No such file. Available:\n" + "\n".join(files))
    return 0 if args.path in files else 1


if __name__ == "__main__":
    sys.exit(installer_main())
