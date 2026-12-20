#!/usr/bin/env python3
"""Checks the size and shape of a change: allowed files, frozen files, dependencies, review paths, size.

  scope_guard.py [--since REF] [--allow GLOB]... [--frozen GLOB]... [--max-lines N] [--max-files N] [--allow-deps]

By default it looks at uncommitted changes (--since HEAD), the way refactor-step uses it.
--max-lines and --max-files make size a hard limit; without them, size only warns.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.dont_write_bytecode = True
import aiconfig as ai  # noqa: E402

LOCK_FILES = ("uv.lock", "poetry.lock", "Pipfile.lock", "pdm.lock")


def dependency_tables(text: str):
    """The dependency-related parts of a pyproject.toml as comparable text; None if TOML cannot be read."""
    data = ai.load_toml(text)
    if data is None:
        return None
    project, tool = data.get("project", {}), data.get("tool", {})
    poetry = tool.get("poetry", {})
    picked = {
        "project.dependencies": project.get("dependencies"),
        "project.optional-dependencies": project.get("optional-dependencies"),
        "dependency-groups": data.get("dependency-groups"),
        "tool.poetry": {
            key: value
            for key, value in poetry.items()
            if "depend" in key or key == "group"
        },
        "tool.uv.dev-dependencies": tool.get("uv", {}).get("dev-dependencies"),
    }
    return json.dumps(picked, sort_keys=True, default=str)


def dependency_change(cfg: ai.Config, since: str, path: str) -> tuple:
    """(reason, certain) when `path` changes dependencies; ("", True) when it does not."""
    name = os.path.basename(path)
    if name.startswith("requirements") or name in LOCK_FILES:
        return f"{path} changed", True
    if name != "pyproject.toml":
        return "", True
    current = cfg.root / path
    new_text = current.read_text(encoding="utf-8") if current.is_file() else ""
    try:
        old_text = ai.git(cfg.root, "show", f"{since}:{path}")
    except RuntimeError:
        old_text = ""
    old, new = dependency_tables(old_text), dependency_tables(new_text)
    if old is None or new is None:
        return (
            f"{path} changed and its dependencies could not be compared (needs Python 3.11+ or tomli)",
            False,
        )
    return (f"{path}: dependency lists changed", True) if old != new else ("", True)


def _check_path(
    cfg: ai.Config, since: str, path: str, options: dict, found: dict
) -> None:
    if options["frozen"] and ai.matches(path, options["frozen"]):
        found["problems"].append(
            (
                "frozen",
                f"{path} is frozen and must not change. Undo it: `git checkout {since} -- {path}` (delete it if it is new).",
            )
        )
    if options["allow"] is not None and not ai.matches(path, options["allow"]):
        found["problems"].append(
            (
                "scope",
                f"{path} is not in the task's file list. Undo the change, or stop and report why it is needed.",
            )
        )
    if ai.matches(path, cfg.scope["dependency_files"]):
        reason, certain = dependency_change(cfg, since, path)
        if reason and not options["allow_deps"]:
            target = found["problems"] if certain else found["warnings"]
            target.append(
                (
                    "dependency",
                    f"{reason}. New or changed dependencies need approval (ask first).",
                )
            )
    if ai.matches(path, cfg.scope["review_paths"]):
        found["warnings"].append(
            ("review", f"{path} changed: a human must review this change.")
        )


def evaluate(cfg: ai.Config, since: str, **options) -> tuple:
    """Return (problems, warnings, stats). Options: allow, frozen, max_lines, max_files, allow_deps."""
    settings = {
        "allow": options.get("allow"),
        "frozen": list(cfg.scope["frozen"]) + list(options.get("frozen") or []),
        "allow_deps": options.get("allow_deps", False),
    }
    rows = ai.numstat(cfg.root, since)
    found = {"problems": [], "warnings": []}
    for path, _, _ in rows:
        _check_path(cfg, since, path, settings, found)
    stats = {
        "files": len(rows),
        "lines": sum(added + deleted for _, added, deleted in rows),
    }
    sizes = (
        ("max_lines", "lines", "changed lines", "max_changed_lines"),
        ("max_files", "files", "changed files", "max_files"),
    )
    for option, stat, unit, config_key in sizes:
        hard = options.get(option)
        limit = hard if hard is not None else cfg.scope[config_key]
        if stats[stat] > limit:
            target = found["problems"] if hard is not None else found["warnings"]
            target.append(
                (
                    "size",
                    f"{stats[stat]} {unit} > {limit}. Make the change smaller or split the task.",
                )
            )
    return found["problems"], found["warnings"], stats


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Check the size and shape of a change."
    )
    parser.add_argument(
        "--since",
        default="HEAD",
        help="compare with this commit (default: HEAD, i.e. uncommitted changes)",
    )
    parser.add_argument(
        "--allow",
        action="append",
        help="glob of a file the change may touch (repeatable)",
    )
    parser.add_argument(
        "--frozen",
        action="append",
        default=[],
        help="glob of files that must not change (repeatable)",
    )
    parser.add_argument("--max-lines", type=int)
    parser.add_argument("--max-files", type=int)
    parser.add_argument(
        "--allow-deps", action="store_true", help="dependency changes were approved"
    )
    args = parser.parse_args(argv)
    cfg = ai.load_config()
    problems, warnings, stats = evaluate(
        cfg,
        args.since,
        allow=args.allow,
        frozen=args.frozen,
        max_lines=args.max_lines,
        max_files=args.max_files,
        allow_deps=args.allow_deps,
    )
    for kind, message in warnings:
        print(f"warning [{kind}] {message}")
    if problems:
        print(f"SCOPE CHECK FAILED: {len(problems)} problem(s)")
        for number, (kind, message) in enumerate(problems, 1):
            print(f"{number}. [{kind}] {message}")
        return 1
    print(
        f"SCOPE CHECK PASSED: {stats['files']} file(s), {stats['lines']} changed line(s)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
