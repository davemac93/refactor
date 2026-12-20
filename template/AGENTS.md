# AGENTS.md

Instructions for AI coding agents (Claude Code, Codex) in this repository. Keep this file under 100 lines: before you add a line, remove or merge one, or turn the rule into a check in `scripts/ai/`.

## Repository

<One or two sentences: which processes these apps automate and for whom.> Python <version>, FastAPI, PostgreSQL, Redis; every app is deployed on MicroK8s.

| App | Path | What it does |
|---|---|---|
| <name> | `<path>` | <one line> |

Every app has its own `AGENTS.md`; read it before you change the app. Shared code lives in `<shared path>`.

## Commands

- Gate, must pass before you finish: `python3 scripts/ai/check.py`
- Format: `<format command>`
- Tests of one app: `<test command>`
- One test: `<single test command>`
- Run an app locally: `<run command>`

## How to change code

1. Make the minimal change that solves the task. Do not add tests, docs, comments, type annotations, error handling, logging or refactoring the task did not ask for. Change as few lines and files as possible.
2. Prefer deleting and reusing code to adding code. No new base class, interface, factory, manager, wrapper or helper module unless three places need it now.
3. Follow the patterns in `docs/ai/reference.md`. Do not invent new structure.
4. Add a test only for behavior the task adds, or one test that reproduces the bug you fix. Never edit an existing test to make it pass.
5. Run the gate before you finish. Report results in numbers, not adjectives.

Details: `docs/ai/simple-code.md` (code rules with examples), `docs/ai/environment-mk8s.md` (deployment rules), `docs/ai/architecture.md` (apps, data, boundaries).

## Boundaries

Always:
- Work on a branch and keep each change small enough to review in one sitting.
- Keep apps independent: an app never imports another app; shared code never imports an app.

Ask first:
- Adding or upgrading a dependency.
- Changing migrations, Kubernetes manifests or charts, CI, auth, `.ai/` or `scripts/ai/`.
- Running `kubectl`, `helm` or migrations, even against DEV.

Never:
- Read, print or commit secrets (`.env` files, credentials, kubeconfig).
- Touch production clusters or data, or push to `<default branch>`.
- Edit `.ai/baseline.json` by hand, loosen a limit in `.ai/config.ini`, or disable a check to make it pass.

## Refactoring

Use the skills: `refactor-plan` (strongest model; plans and never edits code), `refactor-step` (executes exactly one task of a plan), `simplify-review` (lists code that can be deleted). Plans live in `docs/refactor/`.
