# Plan format

`scripts/ai/plan_lint.py` enforces this format. `example-plan.md` is a complete, valid plan: copy its style.

## File and location

One plan per scope: `docs/refactor/<plan-id>/PLAN.md`, for example `docs/refactor/orders-2027-01/PLAN.md`. The plan is the only shared memory between sessions and models, so everything an executor needs is in it.

## Header

Bullets directly under the title, before the first `##` heading:

| Field | Value |
|---|---|
| `Plan` | the plan id (same as the directory name) |
| `Scope` | the paths the plan may change, in backticks |
| `Goal` | one sentence |
| `Executor` | `strong` (the strongest model executes; used for the reference app) or `standard` (a mid-tier model executes) |
| `Reference` | `docs/ai/reference.md`, or `none` while the reference app does not exist |
| `Base commit` | short SHA the measurements were taken at |
| `Frozen` | globs of files no task may change (the characterization tests), or `none` |
| `Status` | `active`, `done` or `abandoned` |

## Free sections

`## Target shape` (at most 15 lines), `## Baseline` (from `ratchet.py report`), `## Assumptions` (only when the user did not answer the interview), `## Roadmap`. The Roadmap is a table with one row per section: `| S1 | <title> | <status> |`; its status must match the section's.

## Sections

`## S<n>: <title>` with these bullets:

- `Goal:` one sentence.
- `Status:` `todo`, `in-progress`, `done`, `blocked` or `outline`.
- `Review:` `standard` (normal pull request review) or `human` (a senior must review; required for migrations, manifests, auth, CI and for moving code between modules).

An `outline` section has a goal and no tasks. At most two sections may be detailed and not done at the same time; the rest stay `outline` until `refactor-plan` details them with fresh measurements.

## Tasks

`### S<n>.T<m>: <imperative title>`, numbered from 1 inside each section, with all of these bullets:

| Field | Rule |
|---|---|
| `Status:` | `todo`, `in-progress`, `done` or `blocked` (a blocked task also has `- Blocked: <reason>`) |
| `Goal:` | one sentence |
| `Files:` | every file the task may touch, each in backticks; files it creates end with `(new)`. Standard: at most 3. Strong: at most 8. No globs. |
| `Budget:` | maximum changed lines (added + deleted). Standard: at most 80. Strong: at most 200. |
| `Steps:` | a numbered list (at most 12) of literal actions naming files, functions and code |
| `Do not:` | the tempting extras the executor must skip |
| `Verify:` | exact commands in backticks |
| `Done when:` | a measurable end state: a command result or a number |
| `Stop if:` | conditions that make the task unsafe or impossible |
| `Result:` | empty until the executor fills it with numbers before and after |

Sections hold at most 5 tasks (standard) or 8 (strong).

## Words the linter rejects in Steps and Done when

Vague instructions force the executor to make design decisions: `as needed`, `if needed`, `if necessary`, `where appropriate`, `appropriately`, `if possible`, `clean up`, `tidy`, `improve`, `properly`, `better`, `etc`, `and so on`, `TBD`, `TODO`, `maybe`, `consider`, `optionally`, `various`, `as you see fit`, `refactor`. Text inside backticks is not checked.

Replace them with the operation: delete, inline, extract (with the new name and signature), move (from where to where), replace (old text → new text), merge, rename (old → new).

## A bad task and its fix

Bad:

```
### S2.T1: Clean up the service
- Steps:
  1. Refactor InvoiceService to be simpler and improve naming as needed.
```

The executor must decide what "simpler" means, which names to change and when to stop.

Good: see `S2.T1` in `example-plan.md`: one method moved to one named function, the exact call site to change, what not to touch, and a `git grep` that proves it is done.
