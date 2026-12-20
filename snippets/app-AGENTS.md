# <App name>

<One sentence: the process this app automates and who depends on it.>

- Entry points: `<path/to/main.py>` (FastAPI app), `<path/to/job.py>` (CronJob)
- Runs on mk8s as: <Deployment with N replicas | CronJob "<schedule>" | worker>
- Data: PostgreSQL <database or schema>; Redis keys `<prefix>:*`
- External systems: <names, or none>
- Tests: `<command>`
- Rules that differ from the root AGENTS.md: <delete this line if there are none>
