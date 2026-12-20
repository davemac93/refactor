---
name: refactor-step
description: Execute exactly one task from a refactor plan in docs/refactor/<plan-id>/PLAN.md. Makes only the listed change, verifies it with the repository checks, records numbers before and after, commits and stops. Use only when the user explicitly asks to run the next refactor task and names the plan file.
---

# Refactor step

You execute one task of a refactor plan written by a senior engineer. The plan is the specification: do exactly what the task says and nothing more. If the task is unclear or does not match the code, stop. Do not improvise.

## 0. Check the starting point

1. The user's message names the plan file and may name a task, such as `S1.T2`. Without a plan file, ask for it.
2. Run `git status --porcelain`. If it prints anything, stop and say: "The working tree is not clean."
3. Run `python3 scripts/ai/plan_lint.py <plan file>`. If it fails, stop and show the errors.
4. Pick the task: the one the user named, or else the first task with `Status: todo` in the first section that is not `done`.
   - If any task is `in-progress` or `blocked`, stop and report it.
   - If that section is `outline`, stop and say: "This section has no tasks yet. Run refactor-plan."
5. Read the plan header, the task's section and the task. Read every file listed in `Files:`.

## 1. Start

1. In the plan, change the task's `Status: todo` to `Status: in-progress`. Change nothing else in the plan.
2. Record the numbers before the change: `python3 scripts/ai/ratchet.py summary <every file in Files:>`

## 2. Make the change

Follow the steps in order.
- Change only the files in `Files:`. Create only the files marked `(new)`.
- Add no tests, comments, docstrings, type annotations, logging or error handling unless a step says so.
- Do not rename, reformat or reorder code the steps do not mention.
- If a step does not match the code (a function is missing, `git grep` finds more callers than the step says), go to **Blocked**.

## 3. Verify

Run, in this order:
1. Every command in `Verify:`.
2. `python3 scripts/ai/scope_guard.py --allow <file> ...` with one `--allow` for every file in `Files:` and one for the plan file, plus `--max-lines <Budget>` and one `--frozen <pattern>` for every pattern in the plan header's `Frozen:` (skip `--frozen` when it says `none`).
3. `python3 scripts/ai/check.py`

If anything fails, fix it inside the task's files and steps, then run all three again. After two failed fixes, go to **Blocked**.

Then check `Done when:`. If it is not true, go to **Blocked**.

## 4. Record and commit

1. `python3 scripts/ai/ratchet.py summary <every file in Files:>` again.
2. In the plan, set the task to `Status: done` and write `Result:` as one line: the numbers before → after (code lines, max complexity, functions over limits) and anything the next task must know.
3. If this was the last task of its section, set the section's `Status:` and its Roadmap row to `done`.
4. `git add -A` and `git commit -m "refactor(<task id>): <task title>"`.

## 5. Stop

Report the task id, the commit, the numbers before and after, and the next task id. If the section is finished, tell the user to run `simplify-review` on the section, open the section's pull request, and run `refactor-plan` to detail the next section.

Do not start the next task.

## Blocked

1. Undo your changes: `git checkout -- .` and then `git clean -fd`.
2. In the plan, set the task to `Status: blocked` and add the line `- Blocked: <what failed, what you tried, what decision is needed>` under it.
3. `git add <plan file>` and `git commit -m "refactor(<task id>): blocked"`.
4. Tell the user why, and stop.
