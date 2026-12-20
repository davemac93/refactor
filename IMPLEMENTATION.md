# Implementation guide

**For the AI agent that installs this framework into a repository.** This file is your whole task. Work through the phases in order; each phase ends with a commit. When a step says **STOP**, stop and report what you found and which decision you need.

The human who started you has approved exactly this: a new branch, the framework files, `ruff` (and `ty` if the repository has no type checker) as pinned dev dependencies, one formatting commit, and the quality baseline. Nothing else.

## Ground rules

- Do not change application behavior. You add tooling and documentation. You do not refactor, fix bugs or update dependencies.
- Write only facts you verified in the code. Where the code does not tell, write `UNKNOWN` and list it in the final report.
- Keep every file you write short, and write it in English.
- Run every command you put into a file. A documented command that you did not run successfully is a bug.
- `FRAMEWORK` means the directory that contains this file. All other paths are relative to the root of the repository you work in.

## Phase 0: Prepare (no changes)

1. `git status --porcelain` must print nothing. Otherwise **STOP**.
2. Find the default branch: `git symbolic-ref --short refs/remotes/origin/HEAD` (for example `origin/main`). If that fails and the human named no branch, **STOP**.
3. Create the branch: `git switch -c chore/ai-framework`.
4. Run `python3 --version`. The framework's scripts need Python 3.8 or newer. Find the Python version the code targets (`requires-python`, Dockerfiles, `.python-version`). If `python3` is older than that target, the scripts cannot parse the newest syntax: then use the project's interpreter (for example `uv run python`) in every place this guide and the hook files say `python3`.
5. Find out how the repository installs dependencies and runs tools: `uv` (`uv.lock`), Poetry (`poetry.lock`), pip (`requirements*.txt`) or containers (`docker-compose*.yml`, `compose*.yaml`). Run the tests of one app the way the repository does it (README, Makefile, CI file). If no tests can run on this machine, **STOP** and report what is missing.

## Phase 1: Discover (read only)

Collect these facts; Phase 3 writes them into files. Starting points: `git ls-files | head -300`, `git ls-files '*Dockerfile*' '*compose*' '*.toml' '*.cfg' '*.ini' '*.yaml' '*.yml'`, `git grep -n "FastAPI(" -- '*.py'`, `git grep -n -E "import redis|from redis" -- '*.py'`.

1. **Apps.** A directory is an app when it has its own entry point (a `FastAPI(` instance, a worker or a job `__main__`) and its own deploy unit (Dockerfile, manifest, chart). For each app note: name, path, its top-level import names as other code imports them (`orders` or `apps.orders`), entry points, how it runs (Deployment and replicas, CronJob and schedule, worker), where its tests are and the command that runs them.
2. **Shared code.** Directories that two or more apps import, and their import names.
3. **Tooling.** Python version; dependency manager; formatter and linters (ruff, black, isort, flake8, pylint) and their settings, above all the line length; type checker (mypy, pyright, ty) and how strict it is; the CI system and its file.
4. **Data.** PostgreSQL: one database or one per app; ORM or driver; the migration tool, where migrations live and how they run. Redis: which apps use it and for what.
5. **Deployment.** Where the manifests or charts live; the environments or namespaces you can see.
6. **Boundary breaks today.** Imports from one app into another, and from shared code into apps.

If you cannot tell which directories are apps, **STOP**.

## Phase 2: Copy the files

1. From the repository root run `bash "$FRAMEWORK/install.sh" .`. It copies `FRAMEWORK/template/` and `FRAMEWORK/snippets/claude-settings.json` (as `.claude/settings.json`), installs the skills into `.agents/skills/` (read by Codex) with symlinks in `.claude/skills/` (read by Claude Code), and adds `.ai/.state/` and `__pycache__/` to `.gitignore`. It never overwrites a file; it prints `SKIP` for each one that already exists.
2. Resolve each `SKIP`:
   - `AGENTS.md` or `CLAUDE.md`: keep the team's rules that are still true, rewrite them into the structure of `FRAMEWORK/template/AGENTS.md`, and keep the result under 100 lines. Move all content of `CLAUDE.md` into `AGENTS.md` and leave `CLAUDE.md` with the single line `@AGENTS.md`.
   - `.claude/settings.json`: merge the `permissions` and `hooks` entries of `FRAMEWORK/snippets/claude-settings.json` into it.
   - `.codex/hooks.json`: add the template's `Stop` entry to it.
   - Anything else: **STOP** and report the conflict.
3. Commit: `git add -A && git commit -m "chore(ai): add AI framework files"`.

## Phase 3: Configure

1. **`.ai/config.ini`.** Replace the example app with one `[app:<name>]` section per app from Phase 1 (`path`, `packages`, `tests`). Fill `[shared]` and `base_ref`. Write the `[commands]` the way this repository runs its tools. Add generated or vendored code to `exclude`.
2. **Ruff.** Merge `FRAMEWORK/snippets/ruff.toml` into the repository's ruff configuration (`[tool.ruff]` in the root `pyproject.toml`, or `ruff.toml`). Keep the repository's `line-length` and `target-version`. If the repository formats with black or lints with flake8, isort or pylint, **STOP** and ask whether ruff may replace them; never run two formatters. Add ruff as a pinned dev dependency if it is missing.
3. **Types.** If the repository uses mypy or pyright and it passes today, put its command into `[commands] types`. If it fails today, leave `types` empty and report it. If there is no type checker, add `ty` as a pinned dev dependency and set `types` to its check command with its baseline option (`ty check --help` shows it), so that only new errors fail. If ty offers no baseline option, leave `types` empty and report it.
4. **`AGENTS.md`.** Replace every `<placeholder>` with verified facts and commands. Keep it under 100 lines.
5. **Every app.** Create `<app path>/AGENTS.md` from `FRAMEWORK/snippets/app-AGENTS.md` (at most 15 lines) and `<app path>/CLAUDE.md` with the single line `@AGENTS.md`.
6. **`docs/ai/architecture.md`** and the "This repository" part of **`docs/ai/environment-mk8s.md`**: fill them from Phase 1. Keep the rules in `environment-mk8s.md` as they are; list every known deviation under "Known debt" in `architecture.md`.
7. **Permissions.** In `.claude/settings.json`, add `allow` rules for the repository's real test and lint commands (for example `Bash(uv run pytest:*)` or `Bash(docker compose run:*)`).
8. Run `python3 scripts/ai/check.py --all --no-tests`. Fix configuration mistakes (wrong paths, wrong commands) until the only failures are real findings in the code. They are expected: the baseline in Phase 4 records them.
9. Commit: `git add -A && git commit -m "chore(ai): configure the framework for this repository"`.

## Phase 4: Format once and record the baseline

1. Run the format command on the whole repository (for example `uv run ruff format .`). If files changed, run the tests of every app; they must pass. Commit it on its own: `style: apply ruff format (no behavior change)`. Put that commit's full SHA into `.git-blame-ignore-revs` (create the file) and commit it.
2. Run `python3 scripts/ai/check.py --init-baseline`. It records every current violation in `.ai/baseline.json`.
3. Run `python3 scripts/ai/check.py --all`. It must pass now.
4. Commit: `git add -A && git commit -m "chore(ai): record the quality baseline"`.

## Phase 5: Prove that the gates work

Do each item, confirm the result, then undo it with `git checkout -- . && git clean -fd`. Never commit these changes.

1. Add a new function with five nested `if` statements to a module of any app. `python3 scripts/ai/check.py` must fail with `[complexity]`.
2. Add `import <package of another app>` to a module of one app. The check must fail with `[boundary]`.
3. Append a line to the lock file (`uv.lock`, `poetry.lock` or a `requirements*.txt`). `python3 scripts/ai/scope_guard.py` must fail with `[dependency]`.
4. With the change from item 1 in place, run `echo '{"session_id":"test","stop_hook_active":false}' | python3 scripts/ai/check.py --hook claude; echo "exit=$?"`. It must print the problem and `exit=2`. Then `echo '{"session_id":"test2","stop_hook_active":false}' | python3 scripts/ai/check.py --hook codex` must print JSON with `"decision": "block"`.
5. `python3 scripts/ai/plan_lint.py --no-file-check .agents/skills/refactor-plan/references/example-plan.md` must pass.
6. `python3 "$FRAMEWORK/tests/test_framework.py"` must pass.
7. After undoing, `python3 scripts/ai/check.py` passes on the clean tree.

## Phase 6: CI

Add one step to the existing CI pipeline that runs `python3 scripts/ai/check.py --ci` on pull requests, after the dependencies are installed and with the base branch fetched. `FRAMEWORK/snippets/ci.md` has examples. If you cannot find the CI configuration, do not invent one; put it in the report. Commit: `ci: run the AI quality gate`.

## Phase 7: Report

Answer the human in the chat, not in a file:
1. The apps you found (name, path, how they run) and the shared code.
2. The baseline numbers from `python3 scripts/ai/ratchet.py report .`: functions over limits, the highest cognitive complexity, files over the size limit, lint findings, imports across app boundaries.
3. Every `UNKNOWN` and every decision you need.
4. A suggested reference app for the first refactor (mid-sized, changed often, patterns the other apps share) and why.
5. Next steps: push the branch and open a pull request; Codex users run `/hooks` once and trust the repository hook; then start the refactor as `README.md` describes.

## Acceptance checklist

- [ ] Branch `chore/ai-framework` with one commit per phase.
- [ ] `AGENTS.md` is under 100 lines, and every command in it was run.
- [ ] Every app has an `AGENTS.md` of at most 15 lines and a `CLAUDE.md`.
- [ ] `.ai/config.ini` lists every app, and `python3 scripts/ai/check.py --all` passes.
- [ ] `.ai/baseline.json` exists.
- [ ] Every item of Phase 5 behaved as described.
- [ ] No application code, test or migration changed, apart from the formatting commit.
