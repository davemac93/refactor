# Refactor plan: <scope name>

- Plan: <plan-id>
- Scope: `<path>`
- Goal: <one sentence>
- Executor: <standard | strong>
- Reference: <`docs/ai/reference.md` | none>
- Base commit: <short sha>
- Frozen: <`glob of characterization tests` | none>
- Status: active

## Target shape

<At most 15 lines: the modules when the plan is done and what each one holds.>

## Baseline

<Output of `python3 scripts/ai/ratchet.py report <scope>`, trimmed to the summary table and the worst functions.>

## Roadmap

| Section | Title | Status |
|---|---|---|
| S0 | Safety net | todo |
| S1 | <title> | todo |
| S2 | <title> | outline |

## S0: Safety net

- Goal: Pin the current behavior of <public interface> with characterization tests before any change.
- Status: todo
- Review: standard

### S0.T1: <imperative title>

- Status: todo
- Goal: <one sentence>
- Files: `<path>` (new)
- Budget: <lines>
- Steps:
  1. <literal action>
- Do not: <tempting extras>
- Verify: `<command>`
- Done when: <command result or number>
- Stop if: <condition>
- Result:

## S1: <title>

- Goal: <one sentence>
- Status: todo
- Review: <standard | human>

### S1.T1: <imperative title>

- Status: todo
- Goal: <one sentence>
- Files: `<path>`
- Budget: <lines>
- Steps:
  1. <literal action>
- Do not: <tempting extras>
- Verify: `<command>`
- Done when: <command result or number>
- Stop if: <condition>
- Result:

## S2: <title>

- Goal: <one sentence>
- Status: outline
- Review: <standard | human>
