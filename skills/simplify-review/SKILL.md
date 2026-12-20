---
name: simplify-review
description: Review a diff or a path for over-engineering and code that can be deleted (unrequested tests, rewrites of working code, scope creep, defensive code, comments, single-use abstractions, duplication) and list concrete deletions and simplifications. Read-only. Use after finishing a task, a feature or a refactor section, or when asked to check AI-written code for bloat.
---

# Simplify review

Find code that can be deleted or simplified without changing behavior. You do not edit files; you produce a list.

## Scope

- By default, the current branch against its base: `git diff $(git merge-base HEAD <base_ref>)`, where `base_ref` is in `.ai/config.ini`.
- If the user names a commit range, files or a directory, review that instead.
- Read `docs/ai/simple-code.md` and `docs/ai/reference.md` first.

## What to flag

For every hunk, ask whether the task needed it. Flag:
1. **Unrequested tests**: tests for behavior the change did not touch, or copies of existing tests.
2. **Rewrites**: working code replaced by a different algorithm or control flow without a reason in the task.
3. **Scope creep**: the same change applied to places the task did not name.
4. **Defensive code**: guards, validation, try/except and logging for situations that cannot happen.
5. **Comments and docs** that repeat the code; commented-out code.
6. **Single-use structure**: new classes, base classes, interfaces, factories, wrappers, settings or parameters with one user; layers that only pass calls through.
7. **Duplication**: code that already exists in the app or in shared code (`git grep` for it).
8. **Rule breaks** from `simple-code.md` and `environment-mk8s.md` that the checks cannot see.

Never suggest adding code (tests, docs, error handling, types) unless it fixes a defect you can point to.

## Output

A numbered list, biggest saving first:

`<n>. <file>:<line> [<category>] <what to delete or simplify> (about <lines> lines)`

Then one line: `Verdict: OK` or `Verdict: simplify before merge (about <total> lines can go)`. Keep the whole answer under 40 lines. If nothing is worth changing, answer `Verdict: OK`.
