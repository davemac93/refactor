# Architecture

The installing agent fills this in from the code. Keep it under 80 lines and update it in the same pull request as any structural change.

## Apps

| App | Path | Entry points | Runs as on mk8s | Data it owns | Redis prefix | External systems |
|---|---|---|---|---|---|---|
| <name> | `<path>` | `<module:object>` | <Deployment ×N, CronJob, worker> | <tables or schema> | `<prefix>:` | <systems> |

## Shared code

| Path | What it provides | Used by |
|---|---|---|
| `<path>` | <one line> | <apps> |

## Data

- PostgreSQL: <one database or one per app>; migrations: <tool, location, how they run>.
- Redis: <what for>.

## Boundaries

- Apps do not import each other, and shared code does not import apps (checked by `scripts/ai/ratchet.py`).
- <Other rules that hold in this repository.>

## Known debt

- <One line per known problem, with its path. Refactor plans in `docs/refactor/` track the work.>
