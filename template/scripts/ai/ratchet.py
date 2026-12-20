#!/usr/bin/env python3
"""The ratchet: new code must meet the limits, old code may not get worse.

Compares the measurements of measure.py (cognitive complexity, lines and arguments per function,
file size, lint findings, imports across app boundaries) with the violations recorded in
.ai/baseline.json.

  ratchet.py check [--all] [--since REF]   compare changed (or all) files with the baseline
  ratchet.py init [--force]                record today's violations as the baseline
  ratchet.py update                        tighten the baseline after improvements
  ratchet.py report PATH...                markdown measurements of a scope (for plans)
  ratchet.py summary PATH...               one line of numbers (before and after a task)
  ratchet.py hotspots PATH... [--days N]   files ranked by complexity x recent changes
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field

sys.dont_write_bytecode = True
import aiconfig as ai  # noqa: E402
import measure as m  # noqa: E402

PYTHON = f"{sys.version_info[0]}.{sys.version_info[1]}"
LABELS = {"complexity": "cognitive complexity", "lines": "lines", "args": "arguments"}
LIMIT_KEYS = {
    "complexity": "function_complexity",
    "lines": "function_lines",
    "args": "function_args",
}
FIXES = {
    "complexity": "Split it into well-named helper functions and return early; do not add classes or layers.",
    "lines": "Shorten it: extract helpers or delete branches that are no longer needed.",
    "args": "Pass fewer arguments: use an existing model for related values, or split the function.",
    "file": "Split the module by responsibility, or delete dead code.",
    "lint": "Run the linter on the file and fix the reported rule (see [commands] lint in .ai/config.ini).",
    "boundary": "Apps must not import each other and shared code must not import apps. Duplicate the small "
    "piece, or move it to shared code if three apps need it.",
}


@dataclass
class Problem:
    kind: str
    message: str
    fix: str = ""


@dataclass
class Result:
    files: list
    problems: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    missing_tools: list = field(default_factory=list)


# --- comparing ---------------------------------------------------------------


def over_limits(cfg: ai.Config, function: m.Function) -> dict:
    """{metric: (value, limit)} for every limit the function breaks."""
    result = {}
    for metric, key in LIMIT_KEYS.items():
        value, limit = function.value(metric), cfg.limits[key]
        if value > limit:
            result[metric] = (value, limit)
    return result


def compare_functions(cfg: ai.Config, functions, baseline: dict, moved: dict) -> list:
    recorded = baseline.get("functions", {})
    by_digest = {}
    for entry in recorded.values():
        by_digest.setdefault(entry.get("digest"), entry)
    problems = []
    for function in functions:
        over = over_limits(cfg, function)
        if not over:
            continue
        old_path = moved.get(function.path, "")
        entry = (
            recorded.get(function.key)
            or recorded.get(f"{old_path}::{function.qualname}")
            or by_digest.get(function.digest)
        )
        where = f"{function.path}:{function.line} {function.qualname}"
        for metric, (value, limit) in over.items():
            if entry is None:
                message = f"{where}: {LABELS[metric]} {value} > {limit} (new code must meet the limit)"
            elif value > entry.get(metric, 0):
                message = f"{where}: {LABELS[metric]} {value} > baseline {entry.get(metric)} (old code may not get worse)"
            else:
                continue
            problems.append(Problem(metric, message, FIXES[metric]))
    return problems


def compare_files(cfg: ai.Config, files: dict, baseline: dict, moved: dict) -> list:
    recorded, limit = baseline.get("files", {}), cfg.limits["file_lines"]
    problems = []
    for path, lines in files.items():
        if lines <= limit:
            continue
        allowed = recorded.get(path, recorded.get(moved.get(path, "")))
        if allowed is None:
            message = (
                f"{path}: {lines} code lines > {limit} (new files must meet the limit)"
            )
        elif lines > allowed:
            message = f"{path}: {lines} code lines > baseline {allowed}"
        else:
            continue
        problems.append(Problem("file", message, FIXES["file"]))
    return problems


def compare_lint(lint: dict, baseline: dict, moved: dict) -> list:
    recorded = baseline.get("lint", {})
    problems = []
    for path, rules in sorted(lint.items()):
        allowed = recorded.get(path) or recorded.get(moved.get(path, "")) or {}
        for rule, count in sorted(rules.items()):
            if count > allowed.get(rule, 0):
                message = f"{path}: {rule} found {count}x, baseline allows {allowed.get(rule, 0)}"
                problems.append(Problem("lint", message, FIXES["lint"]))
    return problems


def compare_imports(imports, baseline: dict, moved: dict) -> list:
    recorded = set(baseline.get("imports", []))
    problems = []
    for item in sorted(set(imports)):
        path, _, package = item.partition(" -> ")
        if (
            item not in recorded
            and f"{moved.get(path, path)} -> {package}" not in recorded
        ):
            problems.append(
                Problem(
                    "boundary",
                    f"{item}: import across an app boundary",
                    FIXES["boundary"],
                )
            )
    return problems


def compare(
    cfg: ai.Config, snap: m.Snapshot, lint: dict, baseline: dict, moved: dict
) -> list:
    return (
        compare_functions(cfg, snap.functions, baseline, moved)
        + compare_files(cfg, snap.files, baseline, moved)
        + compare_lint(lint, baseline, moved)
        + compare_imports(snap.imports, baseline, moved)
    )


# --- baseline ----------------------------------------------------------------


def load_baseline(cfg: ai.Config) -> dict:
    path = cfg.root / ai.BASELINE_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def violations(cfg: ai.Config, snap: m.Snapshot, lint: dict) -> dict:
    """Everything in the snapshot that breaks a limit, in baseline format."""
    functions = {
        function.key: {
            "complexity": function.complexity,
            "lines": function.lines,
            "args": function.args,
            "digest": function.digest,
        }
        for function in snap.functions
        if over_limits(cfg, function)
    }
    files = {
        path: lines
        for path, lines in snap.files.items()
        if lines > cfg.limits["file_lines"]
    }
    return {
        "version": 1,
        "functions": functions,
        "files": files,
        "lint": lint,
        "imports": sorted(set(snap.imports)),
    }


def save_baseline(cfg: ai.Config, data: dict) -> None:
    data["commit"] = ai.git(cfg.root, "rev-parse", "HEAD").strip()
    path = cfg.root / ai.BASELINE_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def describe(data: dict) -> str:
    lint_total = sum(sum(rules.values()) for rules in data.get("lint", {}).values())
    return (
        f"{len(data.get('functions', {}))} functions and {len(data.get('files', {}))} files over limits, "
        f"{lint_total} lint findings, {len(data.get('imports', []))} imports across app boundaries"
    )


def measure_repository(cfg: ai.Config) -> tuple:
    files = ai.python_files(cfg, ai.all_files(cfg.root))
    lint, error, _ = m.lint_counts(cfg, None)
    return m.snapshot(cfg, files), lint, error


def init(cfg: ai.Config, force: bool = False) -> int:
    if (cfg.root / ai.BASELINE_FILE).exists() and not force:
        print(
            f"{ai.BASELINE_FILE} already exists. Use 'update' to tighten it; --force overwrites it (humans only).",
            file=sys.stderr,
        )
        return 1
    snap, lint, error = measure_repository(cfg)
    if error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    data = violations(cfg, snap, lint)
    save_baseline(cfg, data)
    print(f"Baseline recorded in {ai.BASELINE_FILE}: {describe(data)}.")
    return 0


def update(cfg: ai.Config) -> int:
    baseline = load_baseline(cfg)
    if not baseline:
        print("No baseline yet; run 'init' first.", file=sys.stderr)
        return 1
    snap, lint, error = measure_repository(cfg)
    if error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    try:
        moved = (
            ai.renames(cfg.root, baseline["commit"]) if baseline.get("commit") else {}
        )
    except RuntimeError:  # the baseline commit is not in this clone
        moved = {}
    problems = compare(cfg, snap, lint, baseline, moved)
    if problems:
        print(
            "Refusing to update: these are new or worse than the baseline. Fix them; do not record them.",
            file=sys.stderr,
        )
        for problem in problems:
            print(f"- [{problem.kind}] {problem.message}", file=sys.stderr)
        return 1
    data = violations(cfg, snap, lint)
    before = describe(baseline)
    save_baseline(cfg, data)
    print(f"Baseline tightened. Before: {before}. Now: {describe(data)}.")
    return 0


def check(cfg: ai.Config, all_files: bool = False, since: str | None = None) -> Result:
    if all_files:
        files, moved = ai.python_files(cfg, ai.all_files(cfg.root)), {}
    else:
        since = since or ai.resolve_since(cfg)
        changed = ai.changed_files(cfg.root, since)
        if (
            ai.BASELINE_FILE in changed
        ):  # a baseline changed on this branch applies to every file
            return check(cfg, all_files=True)
        files, moved = ai.python_files(cfg, changed), ai.renames(cfg.root, since)
    result = Result(files=files)
    baseline = load_baseline(cfg)
    if not baseline:
        result.notes.append(
            "no baseline recorded yet, so every violation counts as new; run `python3 scripts/ai/check.py --init-baseline` once"
        )
    snap = m.snapshot(cfg, files)
    lint, error, missing = m.lint_counts(cfg, None if all_files else files)
    if missing:
        result.missing_tools.append(error)
    elif error:
        result.problems.append(
            Problem(
                "lint",
                error,
                "Fix [commands] lint in .ai/config.ini; it must print ruff JSON.",
            )
        )
    result.problems.extend(compare(cfg, snap, lint, baseline, moved))
    result.notes.extend(
        f"{path}: not parsed by Python {PYTHON}; run the scripts with the project's interpreter"
        for path in snap.unparsed
    )
    return result


# --- reports -----------------------------------------------------------------


def scope_files(cfg: ai.Config, targets) -> list:
    return [
        path
        for path in ai.python_files(cfg, ai.all_files(cfg.root))
        if ai.under_any(path, targets)
    ]


def report(cfg: ai.Config, targets) -> int:
    files = scope_files(cfg, targets)
    snap = m.snapshot(cfg, files)
    lint, _, _ = m.lint_counts(cfg, files)
    over = sorted(
        (f for f in snap.functions if over_limits(cfg, f)),
        key=lambda f: (-f.complexity, -f.lines),
    )
    big_files = [
        path for path, lines in snap.files.items() if lines > cfg.limits["file_lines"]
    ]
    rules = {}
    for path_rules in lint.values():
        for rule, count in path_rules.items():
            rules[rule] = rules.get(rule, 0) + count
    print(f"## Measurements: {', '.join(targets)}\n")
    print("| Metric | Value |\n|---|---|")
    print(
        f"| Python files | {len(files)} |\n| Code lines | {sum(snap.files.values())} |"
    )
    print(
        f"| Functions | {len(snap.functions)} |\n| Functions over limits | {len(over)} |"
    )
    print(
        f"| Max cognitive complexity | {max((f.complexity for f in snap.functions), default=0)} |"
    )
    print(f"| Files over {cfg.limits['file_lines']} code lines | {len(big_files)} |")
    print(
        f"| Lint findings | {sum(rules.values())} |\n| Imports across app boundaries | {len(snap.imports)} |"
    )
    if over:
        print(
            "\n### Functions over limits (top 30)\n\n| Function | Complexity | Lines | Args |\n|---|---|---|---|"
        )
        for f in over[:30]:
            print(
                f"| `{f.path}:{f.line}` {f.qualname} | {f.complexity} | {f.lines} | {f.args} |"
            )
    if rules:
        print("\n### Lint findings by rule\n\n| Rule | Count |\n|---|---|")
        for rule, count in sorted(rules.items(), key=lambda item: -item[1]):
            print(f"| {rule} | {count} |")
    if snap.imports:
        print("\n### Imports across app boundaries\n")
        print("\n".join(f"- `{item}`" for item in sorted(set(snap.imports))))
    return 0


def summary(cfg: ai.Config, targets) -> int:
    files = [
        path for path in targets if path.endswith(".py") and (cfg.root / path).is_file()
    ]
    files += scope_files(
        cfg, [target for target in targets if not target.endswith(".py")]
    )
    snap = m.snapshot(cfg, sorted(set(files)))
    data = {
        "files": len(snap.files),
        "code_lines": sum(snap.files.values()),
        "functions": len(snap.functions),
        "max_complexity": max((f.complexity for f in snap.functions), default=0),
        "functions_over_limits": sum(1 for f in snap.functions if over_limits(cfg, f)),
    }
    print(json.dumps(data))
    return 0


def hotspots(cfg: ai.Config, targets, days: int) -> int:
    files = scope_files(cfg, targets)
    churn = {}
    for line in ai.git(
        cfg.root, "log", f"--since={days} days ago", "--name-only", "--format="
    ).splitlines():
        if line:
            churn[line] = churn.get(line, 0) + 1
    complexity = {}
    for function in m.snapshot(cfg, files).functions:
        complexity[function.path] = (
            complexity.get(function.path, 0) + function.complexity
        )
    rows = sorted(
        ((complexity.get(p, 0) * churn.get(p, 0), p) for p in files), reverse=True
    )[:15]
    print(
        f"| File | Commits ({days} days) | Total complexity | Score |\n|---|---|---|---|"
    )
    for score, path in rows:
        print(
            f"| `{path}` | {churn.get(path, 0)} | {complexity.get(path, 0)} | {score} |"
        )
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Complexity, size, lint and boundary ratchet."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    check_parser = commands.add_parser("check")
    check_parser.add_argument("--all", action="store_true")
    check_parser.add_argument("--since")
    commands.add_parser("init").add_argument("--force", action="store_true")
    commands.add_parser("update")
    for name in ("report", "summary"):
        commands.add_parser(name).add_argument("paths", nargs="+")
    hotspot_parser = commands.add_parser("hotspots")
    hotspot_parser.add_argument("paths", nargs="+")
    hotspot_parser.add_argument("--days", type=int, default=180)
    args = parser.parse_args(argv)
    cfg = ai.load_config()
    if args.command == "check":
        result = check(cfg, all_files=args.all, since=args.since)
        for note in result.notes + result.missing_tools:
            print(f"note: {note}")
        for problem in result.problems:
            print(f"[{problem.kind}] {problem.message}")
        return 1 if result.problems else 0
    if args.command == "init":
        return init(cfg, force=args.force)
    if args.command == "update":
        return update(cfg)
    if args.command == "report":
        return report(cfg, args.paths)
    if args.command == "summary":
        return summary(cfg, args.paths)
    return hotspots(cfg, args.paths, args.days)


if __name__ == "__main__":
    sys.exit(main())
