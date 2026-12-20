# AI Coding Framework

A small harness that keeps AI-written Python services simple enough for people to read and maintain. It works with Claude Code and Codex CLI in the same repository and targets FastAPI, PostgreSQL and Redis apps deployed on MicroK8s.

Its rules come from what researchers and practitioners reported between October and December 2026 (`docs/research/2026-12-ai-coding-research.md`):

- A review comment made twice becomes a deterministic check, not another paragraph for the agent.
- Agents make the minimal change. The five kinds of unrequested code they add are named and reviewed.
- Agent instructions stay short; details load only when needed.
- Agents copy a reference implementation instead of inventing structure.
- A ratchet grandfathers old code: new code must meet the limits, old code may not get worse.
- Refactors are planned by the strongest model and executed one small, verified task at a time, often by a cheaper model.

## What gets installed into a project

| Path | Purpose |
|---|---|
| `AGENTS.md`, `CLAUDE.md` | The short contract every agent reads. `CLAUDE.md` only imports `AGENTS.md`. |
| `<app>/AGENTS.md`, `<app>/CLAUDE.md` | A few facts per app. |
| `docs/ai/simple-code.md` | What "simple" means here, with good and bad examples. |
| `docs/ai/environment-mk8s.md` | Rules for code that runs on MicroK8s, plus facts about this repository. |
| `docs/ai/architecture.md` | Apps, shared code, data, boundaries, known debt. |
| `docs/ai/reference.md` | The reference implementation agents copy (filled after the first refactor). |
| `.ai/config.ini` | Apps, commands and limits used by the scripts. |
| `.ai/baseline.json` | Violations that existed at installation (the ratchet's memory). |
| `scripts/ai/check.py` | The single quality gate for agents, CI and people. |
| `scripts/ai/ratchet.py`, `measure.py` | Complexity, size, lint and app-boundary ratchet. |
| `scripts/ai/scope_guard.py` | Size and shape of a change: allowed files, frozen files, dependencies. |
| `scripts/ai/plan_lint.py` | Rejects refactor plans that a weaker model could not execute literally. |
| `.claude/settings.json`, `.codex/hooks.json` | Run the gate whenever an agent tries to finish; permissions for Claude Code. |
| `.agents/skills/`, symlinked from `.claude/skills/` | `refactor-plan`, `refactor-step`, `simplify-review`. |

The scripts need only Python 3.8+ and git. Ruff (and ty, if the project has no type checker) are added to the project as dev dependencies.

## Install into a repository

An AI agent installs the framework from inside the target repository.

1. Clone this repository next to the project, for example to `~/Framework`.
2. In the project, start the strongest model you have: `claude --model opus` or `codex -m <strongest model>`.
3. Prompt: `Read ~/Framework/IMPLEMENTATION.md and follow it to install the framework in this repository.`
4. Read the agent's report and review the pull request it prepared.
5. Codex users: run `/hooks` once and trust the repository's hook.

## Daily work

- Agents read `AGENTS.md` and follow `docs/ai/`. They cannot finish while `python3 scripts/ai/check.py` fails: the Stop hook sends them back with the problems and how to fix them. After three failed attempts it lets them stop and saves the problems in `.ai/.state/last-failure.txt`.
- After a feature, run `simplify-review` on the branch and act on what it finds.
- When a reviewer makes the same correction twice, turn it into a check (a limit in `.ai/config.ini`, a ruff rule, a test). Only when that is impossible, add one line to `AGENTS.md`, and remove or merge another line so the file stays under 100 lines.

## Refactor workflow (no human-written code)

People approve plans and review pull requests; models write all code.

1. **Roadmap.** The strongest model runs `refactor-plan` for the whole repository. It measures every app, proposes the order and picks the reference app.
2. **Reference app.** The strongest model plans the reference app (`Executor: strong`) and also executes it with `refactor-step`, one task per session. The plan's last section fills `docs/ai/reference.md`.
3. **The other apps.** For each app, the strongest model runs `refactor-plan` (`Executor: standard`). A mid-tier model runs `refactor-step`, one task per session; every task names the reference file to copy.
4. **After each section.** Run `simplify-review` on the section, open one pull request per section and get it reviewed (a senior reviews sections marked `Review: human`). After the merge run `python3 scripts/ai/check.py --update-baseline` to tighten the ratchet, then `refactor-plan` again to detail the next section.

| Step | Claude Code | Codex CLI |
|---|---|---|
| Plan | `claude --model opus`, then `/refactor-plan apps/orders` | `codex -m gpt-6.1-sol`, then `$refactor-plan apps/orders` |
| Execute | `claude --model sonnet`, then `/refactor-step docs/refactor/<plan-id>/PLAN.md` | `codex -m gpt-6.1-terra`, then `$refactor-step docs/refactor/<plan-id>/PLAN.md` |
| Review | `/simplify-review` | `$simplify-review` |

Why it holds up over weeks: the plan file is the only memory between sessions; at most two sections are detailed at a time, so tasks never go stale; every task has a file list, a line budget, exact verification commands and a stop condition; `plan_lint.py` rejects vague tasks before an executor sees them; `scope_guard.py` rejects changes outside the task.

## How the ratchet works

`check.py --init-baseline` records every violation that exists at installation. From then on, for the files a branch changes:
- a function above a limit must be in the baseline and must not be worse than recorded (moved and renamed functions are recognized);
- files above the size limit may not grow;
- lint findings per file and rule may not increase;
- no new imports between apps or from shared code into apps.

`check.py --update-baseline` records the improvements after a section; it refuses when anything got worse. Nobody edits `.ai/baseline.json` by hand.

## Keeping the framework healthy

- Treat `AGENTS.md`, `docs/ai/` and the skills as code: change them through pull requests.
- Once per sprint, delete instructions the checks already enforce or that newer models no longer need.
- Improve the framework here, then copy the changed files into the projects; `install.sh` never overwrites, so the agent merges them by hand.

## This repository

| Path | Content |
|---|---|
| `IMPLEMENTATION.md` | Step-by-step installation guide for the agent. |
| `install.sh` | Copies `template/` and `skills/` into a project without overwriting anything. |
| `template/` | Files that land in the project at the same paths. |
| `skills/` | The three skills (Agent Skills format, readable by Claude Code and Codex). |
| `snippets/` | Pieces the installing agent merges by hand (ruff configuration, per-app `AGENTS.md`, CI examples) and the Claude Code settings that `install.sh` copies to `.claude/settings.json`. |
| `docs/research/` | The research behind the rules, with sources. |
| `tests/` | Self-tests: `python3 tests/test_framework.py` |
