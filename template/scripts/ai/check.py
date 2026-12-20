#!/usr/bin/env python3
"""The quality gate. Agents run it before they finish (the Stop hooks run it for them); CI runs it on pull requests.

check.py                  changed files of this branch against the base branch
check.py --all            the whole repository
check.py --ci             like the default, but a missing tool is a failure
check.py --hook claude    Stop hook for Claude Code: exit 2 sends the agent back to work
check.py --hook codex     Stop hook for Codex: prints a JSON "block" decision
check.py --init-baseline  record today's violations (once, at installation)
check.py --update-baseline  tighten the baseline after a refactor section
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys

sys.dont_write_bytecode = True
import aiconfig as ai  # noqa: E402
import ratchet  # noqa: E402
import scope_guard  # noqa: E402


class Report:
    def __init__(self, strict: bool) -> None:
        self.strict = strict
        self.problems = []  # (kind, message, fix)
        self.warnings = []  # (kind, message)
        self.steps = []

    def problem(self, kind: str, message: str, fix: str = "") -> None:
        self.problems.append((kind, message, fix))

    def warn(self, kind: str, message: str) -> None:
        self.warnings.append((kind, message))

    def missing_tool(self, step: str, detail: str) -> None:
        message = f"{step}: {detail}. Install the repository's dev dependencies."
        if self.strict:
            self.problem("setup", message)
        else:
            self.warn("setup", message)

    def render(self, files: list, apps: list) -> str:
        lines = []
        if self.problems:
            lines.append(
                f"AI CHECK FAILED: {len(self.problems)} problem(s). Fix them, then run `python3 scripts/ai/check.py` again."
            )
            lines.extend(
                f"{n}. [{kind}] {message}"
                for n, (kind, message, _) in enumerate(self.problems, 1)
            )
            fixes = {}
            for kind, _, fix in self.problems:
                if fix:
                    fixes.setdefault(kind, fix)
            if fixes:
                lines.append("How to fix:")
                lines.extend(f"- [{kind}] {fix}" for kind, fix in fixes.items())
        else:
            lines.append("AI CHECK PASSED")
        lines.extend(f"warning [{kind}] {message}" for kind, message in self.warnings)
        app_names = ", ".join(app.name for app in apps) or "none"
        lines.append(
            f"Checked {len(files)} Python file(s); apps: {app_names}; steps: {', '.join(self.steps) or 'none'}."
        )
        return "\n".join(lines)


def indent(text: str) -> str:
    return "\n".join("   " + line for line in text.splitlines())


def check_config(cfg: ai.Config, report: Report) -> None:
    if not cfg.apps:
        report.warn("setup", "no [app:<name>] sections in .ai/config.ini")
    for app in cfg.apps:
        if not (cfg.root / app.path).is_dir():
            message = f"app '{app.name}': path '{app.path}' does not exist; fix .ai/config.ini"
            if report.strict:
                report.problem("setup", message)
            else:
                report.warn("setup", message)


def run_format(cfg: ai.Config, report: Report, files: list, fix: bool) -> None:
    if not files:
        return
    if fix and cfg.commands.get("format"):
        ai.run(
            ai.fill(cfg.commands["format"], files), cfg.root
        )  # formatting is always safe to apply
    command = cfg.commands.get("format_check", "")
    if not command:
        return
    report.steps.append("format")
    code, out, err = ai.run(ai.fill(command, files), cfg.root)
    if code == 127:
        report.missing_tool("format", f"tool not found: `{command}`")
    elif code != 0:
        fix_hint = "Run the formatter: " + cfg.commands.get("format", "").replace(
            "{files}", "<files>"
        )
        report.problem(
            "format",
            "files are not formatted:\n" + indent(ai.tail(out + err, 15)),
            fix_hint,
        )


def run_ratchet(cfg: ai.Config, report: Report, all_files: bool, since) -> None:
    report.steps.append("ratchet")
    result = ratchet.check(cfg, all_files=all_files, since=since)
    for problem in result.problems:
        report.problem(problem.kind, problem.message, problem.fix)
    for note in result.notes:
        report.warn("ratchet", note)
    for detail in result.missing_tools:
        report.missing_tool("lint", detail)


def run_scope(cfg: ai.Config, report: Report, since: str) -> None:
    report.steps.append("scope")
    problems, warnings, _ = scope_guard.evaluate(cfg, since)
    for kind, message in problems:
        report.problem(kind, message)
    for kind, message in warnings:
        report.warn(kind, message)


def run_command(cfg: ai.Config, report: Report, name: str, files) -> None:
    """Optional pass/fail commands from [commands]: types, extra."""
    command = cfg.commands.get(name, "")
    if not command or ("{files}" in command and files == []):
        return
    report.steps.append(name)
    code, out, err = ai.run(ai.fill(command, files), cfg.root)
    if code == 127:
        report.missing_tool(name, f"tool not found: `{command}`")
    elif code != 0:
        report.problem(
            name, f"`{command}` failed (exit {code}):\n" + indent(ai.tail(out + err))
        )


def run_tests(cfg: ai.Config, report: Report, apps: list) -> None:
    for app in apps:
        if not app.tests:
            report.warn(
                "tests", f"no test command for app '{app.name}' in .ai/config.ini"
            )
            continue
        report.steps.append(f"tests:{app.name}")
        code, out, err = ai.run(app.tests, cfg.root)
        if code == 127:
            report.missing_tool(f"tests:{app.name}", f"tool not found: `{app.tests}`")
        elif code == 5:  # pytest: no tests collected
            report.warn(
                "tests", f"app '{app.name}': no tests were collected by `{app.tests}`"
            )
        elif code != 0:
            report.problem(
                "tests",
                f"tests of app '{app.name}' failed (exit {code}): `{app.tests}`\n"
                + indent(ai.tail(out + err)),
                "Fix the code, not the tests. Never edit an existing test to make it pass.",
            )


# --- hooks -------------------------------------------------------------------


def read_payload() -> dict:
    if sys.stdin is None or sys.stdin.isatty():
        return {}
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def state_file(cfg: ai.Config, name: str):
    directory = cfg.root / ai.STATE_DIR
    directory.mkdir(parents=True, exist_ok=True)
    return directory / name


def fingerprint(cfg: ai.Config) -> str:
    """Identifies the exact state of the working tree, so an unchanged tree is not checked twice."""
    digest = hashlib.sha1()
    for args in (("rev-parse", "HEAD"), ("diff", "HEAD", "--binary")):
        digest.update(ai.git(cfg.root, *args).encode("utf-8", "replace"))
    for path in ai.untracked_files(cfg.root):
        try:
            stat = (cfg.root / path).stat()
        except OSError:
            continue
        digest.update(f"{path}:{stat.st_size}:{stat.st_mtime_ns}".encode())
    return digest.hexdigest()


def unchanged_since_last_pass(cfg: ai.Config) -> bool:
    marker = state_file(cfg, "last-pass")
    return marker.is_file() and marker.read_text() == fingerprint(cfg)


def finish_hook(
    cfg: ai.Config, tool: str, payload: dict, report_text: str, failed: bool
) -> int:
    session = re.sub(
        r"[^A-Za-z0-9_.-]", "_", str(payload.get("session_id") or "default")
    )[:80]
    attempts_file = state_file(cfg, f"stop-attempts-{session}")
    if not failed:
        if attempts_file.exists():
            attempts_file.unlink()
        state_file(cfg, "last-pass").write_text(fingerprint(cfg))
        return 0
    attempts = (
        int(attempts_file.read_text() or "0") + 1 if attempts_file.exists() else 1
    )
    attempts_file.write_text(str(attempts))
    state_file(cfg, "last-failure.txt").write_text(report_text + "\n")
    if attempts > cfg.hook["max_attempts"]:
        attempts_file.unlink()
        print(
            f"AI check still fails after {cfg.hook['max_attempts']} attempts; the agent may stop. "
            f"The open problems are in {ai.STATE_DIR}/last-failure.txt.",
            file=sys.stderr,
        )
        return 0
    if tool == "codex":
        print(json.dumps({"decision": "block", "reason": report_text}))
        return 0
    print(report_text, file=sys.stderr)
    return 2


# --- main --------------------------------------------------------------------


def parse_args(argv) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AI quality gate.")
    parser.add_argument("--all", action="store_true", help="check the whole repository")
    parser.add_argument(
        "--since",
        help="compare with this commit instead of the merge-base with base_ref",
    )
    parser.add_argument("--ci", action="store_true", help="a missing tool is a failure")
    parser.add_argument(
        "--hook", choices=["claude", "codex"], help="run as a Stop hook"
    )
    parser.add_argument("--no-tests", action="store_true", help="skip the apps' tests")
    parser.add_argument(
        "--init-baseline", action="store_true", help="record today's violations"
    )
    parser.add_argument(
        "--update-baseline", action="store_true", help="tighten the baseline"
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="with --init-baseline: overwrite (humans only)",
    )
    return parser.parse_args(argv)


def run_checks(cfg: ai.Config, args: argparse.Namespace) -> tuple:
    report = Report(strict=args.ci)
    since = None if args.all else ai.resolve_since(cfg, args.since)
    changed = ai.all_files(cfg.root) if args.all else ai.changed_files(cfg.root, since)
    files = ai.python_files(cfg, changed)
    apps = list(cfg.apps) if args.all else ai.affected_apps(cfg, changed)
    command_files = None if args.all else files
    check_config(cfg, report)
    run_format(cfg, report, files, fix=bool(args.hook))
    run_ratchet(cfg, report, args.all, since)
    if not args.all:
        run_scope(cfg, report, since)
    run_command(cfg, report, "types", command_files)
    run_command(cfg, report, "extra", command_files)
    if not args.no_tests and not (args.hook and not cfg.hook["run_tests"]):
        run_tests(cfg, report, apps)
    return report, files, apps


def main(argv=None) -> int:
    args = parse_args(argv)
    cfg = ai.load_config()
    if args.init_baseline:
        return ratchet.init(cfg, force=args.force)
    if args.update_baseline:
        return ratchet.update(cfg)
    payload = read_payload() if args.hook else {}
    if args.hook and unchanged_since_last_pass(cfg):
        return 0
    report, files, apps = run_checks(cfg, args)
    text = report.render(files, apps)
    failed = bool(report.problems)
    if args.hook:
        return finish_hook(cfg, args.hook, payload, text, failed)
    print(text)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
