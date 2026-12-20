"""Measurements for the ratchet: cognitive complexity, size, arguments, app-boundary imports, lint findings.

Standard library only; runs on Python 3.8 or newer.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
from dataclasses import dataclass, field

import aiconfig as ai


@dataclass
class Function:
    path: str
    qualname: str
    line: int
    complexity: int
    lines: int
    args: int
    digest: str

    @property
    def key(self) -> str:
        return f"{self.path}::{self.qualname}"

    def value(self, metric: str) -> int:
        return getattr(self, metric)


@dataclass
class Snapshot:
    functions: list = field(default_factory=list)
    files: dict = field(default_factory=dict)  # path -> code lines
    imports: list = field(default_factory=list)  # "path -> package"
    unparsed: list = field(default_factory=list)


class Cognitive(ast.NodeVisitor):
    """Sonar-style cognitive complexity of one function body; nested functions count separately."""

    def __init__(self) -> None:
        self.score = 0
        self.nesting = 0

    def nested(self, nodes) -> None:
        self.nesting += 1
        for node in nodes:
            self.visit(node)
        self.nesting -= 1

    def visit_If(self, node: ast.If, elif_branch: bool = False) -> None:
        self.score += 1 if elif_branch else 1 + self.nesting
        self.visit(node.test)
        self.nested(node.body)
        if len(node.orelse) == 1 and isinstance(node.orelse[0], ast.If):
            self.visit_If(node.orelse[0], elif_branch=True)
        elif node.orelse:
            self.score += 1
            self.nested(node.orelse)

    def _loop(self, node, condition) -> None:
        self.score += 1 + self.nesting
        self.visit(condition)
        self.nested(node.body)
        if node.orelse:
            self.score += 1
            self.nested(node.orelse)

    def visit_For(self, node: ast.For) -> None:
        self._loop(node, node.iter)

    visit_AsyncFor = visit_For

    def visit_While(self, node: ast.While) -> None:
        self._loop(node, node.test)

    def visit_Try(self, node) -> None:
        for statement in node.body + node.orelse + node.finalbody:
            self.visit(statement)
        for handler in node.handlers:
            self.score += 1 + self.nesting
            self.nested(handler.body)

    visit_TryStar = visit_Try

    def visit_IfExp(self, node: ast.IfExp) -> None:
        self.score += 1 + self.nesting
        self.visit(node.test)
        self.nested([node.body, node.orelse])

    def visit_BoolOp(self, node: ast.BoolOp) -> None:
        self.score += 1
        for value in node.values:
            self.visit(value)

    def visit_Match(self, node) -> None:
        self.score += 1 + self.nesting
        self.visit(node.subject)
        for case in node.cases:
            if case.guard is not None:
                self.visit(case.guard)
            self.nested(case.body)

    def visit_comprehension(self, node: ast.comprehension) -> None:
        self.score += len(node.ifs)
        self.generic_visit(node)

    def visit_Lambda(self, node: ast.Lambda) -> None:
        self.nested([node.body])

    def visit_FunctionDef(self, node) -> None:
        """Nested functions and classes are measured on their own."""

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef


def measure_function(path: str, qualname: str, node) -> Function:
    visitor = Cognitive()
    for statement in node.body:
        visitor.visit(statement)
    arguments = node.args
    names = [
        arg.arg for arg in arguments.posonlyargs + arguments.args + arguments.kwonlyargs
    ]
    if names and names[0] in ("self", "cls"):
        names = names[1:]
    parts = [node.args, *node.body, *node.decorator_list]
    digest = hashlib.sha1(
        "|".join(ast.dump(part) for part in parts).encode()
    ).hexdigest()[:16]
    lines = node.end_lineno - node.lineno + 1
    return Function(
        path, qualname, node.lineno, visitor.score, lines, len(names), digest
    )


def measure_source(path: str, source: str) -> tuple:
    """(code lines, functions, tree) for one file; tree is None when the file does not parse."""
    code_lines = sum(
        1
        for line in source.splitlines()
        if line.strip() and not line.strip().startswith("#")
    )
    try:
        tree = ast.parse(source)
    except SyntaxError:  # also raised for syntax newer than this interpreter
        return code_lines, [], None
    functions, seen = [], {}

    def walk(node, prefix: str) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                qualname = prefix + child.name
                seen[qualname] = seen.get(qualname, 0) + 1
                unique = (
                    qualname if seen[qualname] == 1 else f"{qualname}#{seen[qualname]}"
                )
                functions.append(measure_function(path, unique, child))
                walk(child, qualname + ".")
            elif isinstance(child, ast.ClassDef):
                walk(child, prefix + child.name + ".")
            else:
                walk(child, prefix)

    walk(tree, "")
    return code_lines, functions, tree


def imported_modules(tree) -> list:
    modules = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules.append(node.module)
            modules.extend(f"{node.module}.{alias.name}" for alias in node.names)
    return modules


def boundary_breaks(cfg: ai.Config, path: str, tree) -> list:
    """Imports of another app's package from an app, or of any app's package from shared code."""
    where = ai.owner(cfg, path)
    if where is None:
        return []
    forbidden = [
        package for app in cfg.apps if app.name != where for package in app.packages
    ]
    found = set()
    for module in imported_modules(tree):
        for package in forbidden:
            if module == package or module.startswith(package + "."):
                found.add(f"{path} -> {package}")
    return sorted(found)


def snapshot(cfg: ai.Config, paths) -> Snapshot:
    snap = Snapshot()
    for path in paths:
        try:
            source = (cfg.root / path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        code_lines, functions, tree = measure_source(path, source)
        snap.files[path] = code_lines
        snap.functions.extend(functions)
        if tree is None:
            snap.unparsed.append(path)
        else:
            snap.imports.extend(boundary_breaks(cfg, path, tree))
    return snap


def lint_counts(cfg: ai.Config, paths) -> tuple:
    """({path: {rule: count}}, error, tool_missing) from the configured lint command (ruff JSON)."""
    command = cfg.commands.get("lint", "")
    if not command or (paths is not None and not paths):
        return {}, "", False
    code, out, err = ai.run(ai.fill(command, paths), cfg.root)
    if code == 127:
        return {}, f"lint tool not found: `{command}`", True
    try:
        findings = json.loads(out or "[]")
    except ValueError:
        return (
            {},
            f"`{command}` did not print JSON (exit {code}): {ai.tail(err or out, 5)}",
            False,
        )
    counts = {}
    for item in findings:
        path = os.path.relpath(item.get("filename", ""), cfg.root).replace(os.sep, "/")
        if ai.matches(path, cfg.exclude):
            continue
        rule = item.get("code") or "syntax-error"
        counts.setdefault(path, {})
        counts[path][rule] = counts[path].get(rule, 0) + 1
    return counts, "", False
