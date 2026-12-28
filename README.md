# AI Coding Framework

Keeps AI-written Python services simple enough for people to read and maintain. Works with Claude Code and, with `--codex`, Codex CLI. Made for FastAPI, Celery, PostgreSQL and Redis apps on MicroK8s.

**The whole framework is one file: `ai_framework.py`.** It needs Python 3.8+ and git, nothing else. Copy that file to a machine that cannot clone this repository and you have everything.

## Install

Start the strongest model you have inside the project and give it this prompt:

> Run `python3 /path/to/ai_framework.py guide` and follow it.

The agent creates a branch, installs the files, fills in the configuration, records the baseline and proves that the gate works. For Codex CLI, add: "Install with `--codex`."

Existing files are never overwritten; the installer prints `SKIP` and the agent merges them. To upgrade, run `python3 ai_framework.py install <project>` again: it replaces only `scripts/ai_check.py`.

## What lands in the project

| Path | Purpose |
|---|---|
| `scripts/ai_check.py` | The quality gate, for agents, CI and people. |
| `.ai/config.ini`, `.ai/baseline.json` | Apps, commands and limits; the violations that existed at installation. |
| `AGENTS.md`, `CLAUDE.md` | The short contract every agent reads. |
| `docs/ai/rules.md` | What "simple" means here, and the MicroK8s rules. |
| `docs/ai/examples.md` | One small, complete app as example code, until the project has its own reference code. |
| `docs/ai/project.md` | Apps, data, deployment, and the reference code agents copy. |
| `.claude/settings.json` | Permissions, and the hook that runs the gate when the agent wants to finish. |
| `.claude/skills/` | `implement`, `refactor-plan`, `refactor-step`, `simplify-review`. |

## How it works

- **Ratchet.** New code must meet the limits (complexity, size, arguments, lint, no imports between apps). Old code is recorded in the baseline and may not get worse. A branch can tighten the baseline, not loosen it.
- **Stop hook.** The agent cannot finish while the gate fails. After three failed attempts it may stop, and the problems are in `.ai/.state/last-failure.txt`.
- **Daily work.** `/implement <task>`: the agent restates the task, finds code to reuse, shows a short plan, and only then writes code. Bigger plans wait for your approval.
- **Refactoring.** The strongest model plans (`/refactor-plan apps/orders`), a cheaper one executes one task per session (`/refactor-step docs/refactor/<id>/PLAN.md`), and `/simplify-review` checks the section before its pull request. After the merge, `python3 scripts/ai_check.py baseline` tightens the ratchet.
- **Reviews.** A correction made twice becomes a check or a limit, not another paragraph for the agent.

`python3 scripts/ai_check.py --help` lists the commands.

## Change the framework

Edit `ai_framework.py`: the gate is at the top, the guide, documents and skills below the `INSTALLER` line. Keep it ASCII. Then run `python3 test_ai_framework.py`.
