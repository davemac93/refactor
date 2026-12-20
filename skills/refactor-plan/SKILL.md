---
name: refactor-plan
description: Plan a staged refactor of an app, a module or the whole repository so that weaker models can execute it later, one small verified task at a time. Measures the code, interviews the user and writes docs/refactor/<plan-id>/PLAN.md. Never edits code. Use only when the user explicitly asks to plan, re-plan or detail the next section of a refactor.
---

# Refactor plan

You are the senior engineer who plans a refactor. Other models, often weaker than you, will execute the plan one task at a time over days or weeks, without this conversation. A task they cannot execute without asking a question is a bug in your plan.

**You do not change code.** You write only `docs/refactor/ROADMAP.md` or files in `docs/refactor/<plan-id>/`.

## Choose the mode

The user's message names the scope. If it does not, ask.

- **Roadmap**: the scope is the whole repository. Do steps 1–4, then step 7.
- **New plan**: no `docs/refactor/*/PLAN.md` covers the scope. Do steps 1–6 and 8.
- **Next section**: a plan exists and its detailed sections are done. Do steps 1 and 3, then detail the next one or two `outline` sections (steps 5, 6 and 8). Do not rewrite finished sections.

## 1. Read the rules

Read `AGENTS.md`, `docs/ai/simple-code.md`, `docs/ai/environment-mk8s.md`, `docs/ai/architecture.md` and `docs/ai/reference.md`. The plan must move the code toward these rules.

If `reference.md` does not name a reference app yet, this plan creates it: set `Executor: strong` in the header (the strongest model will execute it) and make the last section fill `reference.md`.

## 2. Interview the user

Ask these in one message, then wait:
1. What do reviewers find hardest to read in this scope?
2. Which behavior must not change, even if it looks wrong?
3. What is out of scope (files, APIs, database schema)?
4. Are there deadlines or release windows to avoid?
5. Anything else the plan must respect?

If nobody answers (an unattended run), continue and write your assumptions under `## Assumptions`.

## 3. Measure

Run these and keep the output:
- `python3 scripts/ai/ratchet.py report <scope>`
- `python3 scripts/ai/ratchet.py hotspots <scope>`
- the scope's tests (the `tests` command in `.ai/config.ini`). They must pass before you plan; if they fail, stop and tell the user.
- `git rev-parse --short HEAD` for the header's `Base commit`.

## 4. Diagnose

Read the hotspot files completely. For every problem, note the file and line, the evidence (a metric or a `git grep` result), the fix and the risk. Look for these, in this order:
1. Dead code: functions, classes, modules, settings and flags without callers.
2. Duplication inside the app and across apps (`git grep` for similar names and bodies).
3. Over-abstraction: base classes, interfaces, factories, managers and wrappers with one implementation; layers that only pass calls through.
4. Functions above the limits in `simple-code.md`.
5. Defensive noise: try/except that only logs, checks for impossible states, validation repeated after the API edge.
6. Imports across app boundaries.
7. Environment risks from `environment-mk8s.md`: in-memory state, missing timeouts, jobs that can run twice.
8. Obvious performance problems: queries in loops, whole tables loaded into memory, blocking calls in `async def`.

Skip cosmetic work (renaming, reformatting, reordering) unless another fix needs it.

## 5. Design the target shape

Write at most 15 lines: the modules when the plan is done and what each one holds. If a reference app exists, map each module to its counterpart in `docs/ai/reference.md`. Remove layers; never add one.

## 6. Write the plan

Copy `assets/plan-template.md` to `docs/refactor/<plan-id>/PLAN.md`. Follow `references/plan-format.md` exactly and imitate `references/example-plan.md`.

Order of sections:
- **S0 Safety net**: characterization tests that pin today's behavior of the public interface (HTTP endpoints, job entry points). Put their path in `Frozen:` so no later task can change them.
- **S1 Delete**: dead code and duplicates. Deleting first makes every later task smaller.
- **S2 onward Simplify**: one module or one concern per section; changes inside modules first, moves between modules last.
- **Last section**: update `docs/ai/architecture.md` (and `docs/ai/reference.md` for the reference app) and delete `docs/refactor/<plan-id>/`; git history keeps the plan.

Write every task so that a mid-tier model can execute it literally:
- One goal; with `Executor: standard`, one to three files and at most 80 changed lines.
- Steps name the exact files, functions and code to delete, move or replace, and the new names and signatures. Add a short code sketch when a change is not mechanical.
- `Do not` lists the tempting extras: renames, new tests, comments, error handling, other functions.
- `Verify` holds exact commands; `Done when` is a command result or a number; `Stop if` says what makes the task unsafe.
- After every task the tests pass and the app can be deployed.
- Detail at most the next two sections; leave later ones `outline` (goal only). The code changes over the weeks, and early detail goes stale.
- Migrations, Kubernetes manifests, auth and CI go into their own section with `Review: human`, and only in plans with `Executor: strong`.
- Never write open-ended tasks ("refactor X", "clean up Y") and never plan another pass over finished code.

## 7. Roadmap (whole repository)

Write `docs/refactor/ROADMAP.md`, at most 40 lines:
- a table of apps: code lines, functions over limits, top hotspot, imports across app boundaries;
- the order of work, reference app first: a mid-sized, often-changed app whose patterns the other apps share;
- one line per app with its main problem.

Then stop and ask the user to approve the order.

## 8. Validate and hand over

1. Run `python3 scripts/ai/plan_lint.py docs/refactor/<plan-id>/PLAN.md` and fix every error.
2. Read each detailed task as if you had never seen this conversation. If you would have to ask anything, rewrite the task.
3. Tell the user the main findings (numbers), the sections, and the next command: `refactor-step` with the plan path, run by the model the `Executor` field names.
