"""Shared helpers for the AI framework scripts: configuration, git and path matching.

Standard library only; runs on Python 3.8 or newer.
"""

from __future__ import annotations

import configparser
import functools
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

CONFIG_FILE = ".ai/config.ini"
BASELINE_FILE = ".ai/baseline.json"
STATE_DIR = ".ai/.state"

DEFAULT_LIMITS = {
    "function_complexity": 15,
    "function_lines": 60,
    "function_args": 5,
    "file_lines": 400,
}
DEFAULT_DEPENDENCY_FILES = [
    "**/pyproject.toml",
    "**/requirements*.txt",
    "**/uv.lock",
    "**/poetry.lock",
]


@dataclass
class App:
    name: str
    path: str
    packages: list = field(default_factory=list)
    tests: str = ""


def _default_scope() -> dict:
    return {
        "max_changed_lines": 400,
        "max_files": 20,
        "frozen": [],
        "dependency_files": list(DEFAULT_DEPENDENCY_FILES),
        "review_paths": [],
    }


@dataclass
class Config:
    root: Path
    base_ref: str = "origin/main"
    exclude: list = field(default_factory=list)
    apps: list = field(default_factory=list)
    shared_paths: list = field(default_factory=list)
    commands: dict = field(default_factory=dict)
    limits: dict = field(default_factory=lambda: dict(DEFAULT_LIMITS))
    scope: dict = field(default_factory=_default_scope)
    hook: dict = field(default_factory=lambda: {"run_tests": True, "max_attempts": 3})


def split_list(value: str) -> list:
    """Split a config value written one item per line or comma-separated."""
    return [item.strip() for item in re.split(r"[\n,]", value or "") if item.strip()]


def repo_root() -> Path:
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True
    )
    if result.returncode != 0:
        sys.exit("error: run this inside a git repository")
    return Path(result.stdout.strip())


def load_config(root: Path | None = None) -> Config:
    """Read .ai/config.ini; exit with a message if it is missing."""
    root = root or repo_root()
    path = root / CONFIG_FILE
    if not path.is_file():
        sys.exit(
            f"error: {CONFIG_FILE} is missing; install the framework first (IMPLEMENTATION.md)"
        )
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(path, encoding="utf-8")
    cfg = Config(root=root)
    _read_repo(parser, cfg)
    _read_apps(parser, cfg)
    if parser.has_section("commands"):
        cfg.commands = {key: value.strip() for key, value in parser["commands"].items()}
    if parser.has_section("limits"):
        cfg.limits.update({key: int(value) for key, value in parser["limits"].items()})
    _read_scope(parser, cfg)
    if parser.has_section("hook"):
        hook = parser["hook"]
        cfg.hook["run_tests"] = hook.getboolean("run_tests", fallback=True)
        cfg.hook["max_attempts"] = hook.getint("max_attempts", fallback=3)
    return cfg


def _read_repo(parser: configparser.ConfigParser, cfg: Config) -> None:
    if parser.has_section("repo"):
        repo = parser["repo"]
        cfg.base_ref = repo.get("base_ref", cfg.base_ref).strip()
        cfg.exclude = split_list(repo.get("exclude", ""))


def _read_apps(parser: configparser.ConfigParser, cfg: Config) -> None:
    for name in parser.sections():
        if name.startswith("app:"):
            section = parser[name]
            cfg.apps.append(
                App(
                    name=name[len("app:") :].strip(),
                    path=section.get("path", "").strip().strip("/"),
                    packages=split_list(section.get("packages", "")),
                    tests=section.get("tests", "").strip(),
                )
            )
    if parser.has_section("shared"):
        cfg.shared_paths = [
            path.strip("/") for path in split_list(parser["shared"].get("paths", ""))
        ]


def _read_scope(parser: configparser.ConfigParser, cfg: Config) -> None:
    if not parser.has_section("scope"):
        return
    scope = parser["scope"]
    for key in ("max_changed_lines", "max_files"):
        if key in scope:
            cfg.scope[key] = scope.getint(key)
    for key in ("frozen", "dependency_files", "review_paths"):
        if key in scope:
            cfg.scope[key] = split_list(scope[key])


# --- git -------------------------------------------------------------------


def git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout


def resolve_since(cfg: Config, since: str | None = None) -> str:
    """The commit to compare with: the given ref, else the merge-base with base_ref, else HEAD."""
    if since:
        return since
    result = subprocess.run(
        ["git", "merge-base", "HEAD", cfg.base_ref],
        cwd=cfg.root,
        capture_output=True,
        text=True,
    )
    if result.returncode == 0 and result.stdout.strip():
        return result.stdout.strip()
    warn(
        f"base ref '{cfg.base_ref}' not found; comparing with HEAD (uncommitted changes only)"
    )
    return "HEAD"


def untracked_files(root: Path) -> list:
    return [
        path
        for path in git(root, "ls-files", "--others", "--exclude-standard").splitlines()
        if path
    ]


def changed_files(root: Path, since: str) -> list:
    """Existing files changed since `since` (committed, staged or not) plus untracked files."""
    tracked = git(root, "diff", "--name-only", "--diff-filter=ACMR", since).splitlines()
    return sorted({path for path in tracked + untracked_files(root) if path})


def all_files(root: Path) -> list:
    tracked = git(root, "ls-files").splitlines()
    return sorted(
        {
            path
            for path in tracked + untracked_files(root)
            if path and (root / path).is_file()
        }
    )


def renames(root: Path, since: str) -> dict:
    """Map new path -> old path for files git sees as renamed since `since`."""
    mapping = {}
    for line in git(root, "diff", "--name-status", "-M", since).splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and parts[0].startswith("R"):
            mapping[parts[2]] = parts[1]
    return mapping


def numstat(root: Path, since: str) -> list:
    """(path, added, deleted) for every change since `since`, untracked files included."""
    rows = []
    tokens = git(root, "diff", "--numstat", "-z", "-M", since).split("\0")
    index = 0
    while index < len(tokens):
        token = tokens[index]
        index += 1
        if not token:
            continue
        added, deleted, path = token.split("\t", 2)
        if not path:  # a rename: the old and the new path follow
            path = tokens[index + 1]
            index += 2
        rows.append((path, _number(added), _number(deleted)))
    rows.extend((path, count_lines(root / path), 0) for path in untracked_files(root))
    return rows


def _number(value: str) -> int:
    return int(value) if value.isdigit() else 0


def count_lines(path: Path) -> int:
    try:
        return path.read_bytes().count(b"\n")
    except OSError:
        return 0


# --- paths -----------------------------------------------------------------


@functools.lru_cache(maxsize=256)
def _glob_regex(pattern: str) -> re.Pattern:
    parts, index = [], 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            parts.append("(?:.*/)?")
            index += 3
        elif pattern.startswith("**", index):
            parts.append(".*")
            index += 2
        elif pattern[index] == "*":
            parts.append("[^/]*")
            index += 1
        elif pattern[index] == "?":
            parts.append("[^/]")
            index += 1
        else:
            parts.append(re.escape(pattern[index]))
            index += 1
    return re.compile("^" + "".join(parts) + "$")


def matches(path: str, patterns) -> bool:
    """True if `path` matches any glob; `**` spans directories, `*` does not."""
    return any(_glob_regex(pattern).match(path) for pattern in patterns)


def _under(path: str, directory: str) -> bool:
    return bool(directory) and (path == directory or path.startswith(directory + "/"))


def owner(cfg: Config, path: str) -> str | None:
    """Name of the app that contains `path`, "shared" for shared code, or None."""
    for app in cfg.apps:
        if _under(path, app.path):
            return app.name
    if any(_under(path, shared) for shared in cfg.shared_paths):
        return "shared"
    return None


def affected_apps(cfg: Config, paths) -> list:
    """Apps whose tests must run for these changes; shared code and root dependencies affect all."""
    names = set()
    for path in paths:
        where = owner(cfg, path)
        if where == "shared" or (
            where is None and matches(path, cfg.scope["dependency_files"])
        ):
            return list(cfg.apps)
        if where:
            names.add(where)
    return [app for app in cfg.apps if app.name in names]


def python_files(cfg: Config, paths) -> list:
    return [
        path
        for path in paths
        if path.endswith(".py")
        and not matches(path, cfg.exclude)
        and (cfg.root / path).is_file()
    ]


def under_any(path: str, targets) -> bool:
    return any(
        target in (".", "") or _under(path, target.strip("/")) for target in targets
    )


# --- commands --------------------------------------------------------------


def run(command: str, root: Path, timeout: int | None = None) -> tuple:
    """Run a shell command; return (exit code, stdout, stderr). Exit 127 means the tool is missing."""
    try:
        result = subprocess.run(
            command,
            shell=True,
            cwd=root,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return 124, "", f"timed out after {timeout}s"
    return result.returncode, result.stdout, result.stderr


def fill(command: str, files) -> str:
    """Replace {files} with shell-quoted paths, or with '.' when files is None."""
    target = "." if files is None else " ".join(shlex.quote(path) for path in files)
    return command.replace("{files}", target)


def tail(text: str, lines: int = 25) -> str:
    return "\n".join(text.strip().splitlines()[-lines:])


def warn(message: str) -> None:
    print(f"warning: {message}", file=sys.stderr)


def load_toml(text: str):
    """Parse TOML with tomllib (3.11+) or tomli; None if neither is available or the text is invalid."""
    try:
        import tomllib as toml
    except ImportError:
        try:
            import tomli as toml
        except ImportError:
            return None
    try:
        return toml.loads(text)
    except ValueError:
        return None
