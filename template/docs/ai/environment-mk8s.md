# Deployment environment: MicroK8s

Every app in this repository runs on MicroK8s. Code that works on a laptop can still fail there, so check every change against these rules. Facts about this repository are at the end.

## Rules

1. **Any replica may handle any request.** Apps run with several replicas, or may soon. Keep nothing in process memory that must be shared or survive a restart: no in-memory sessions, consistent caches, counters or queues. Use PostgreSQL or Redis.
2. **Background and scheduled work runs once.** A CronJob or worker can start twice (retries, overlapping schedules, two replicas). Make jobs idempotent and take a lock: a Redis lock with a TTL (`SET key value NX EX <seconds>`), a PostgreSQL advisory lock, or `SELECT ... FOR UPDATE SKIP LOCKED`. CronJobs use `concurrencyPolicy: Forbid`.
3. **Every network call has a timeout**: HTTP clients, database statements, Redis. Retry only idempotent operations, with backoff and a limit.
4. **Shut down cleanly.** Kubernetes sends SIGTERM and kills the pod after the grace period. Stop taking new work, finish or return in-flight work, close connections. Long jobs check a stop flag between items.
5. **Probes stay cheap.** Liveness reports that the process is alive and never calls the database. Readiness reports that the app can serve and may do one cheap check of PostgreSQL and Redis.
6. **Configuration comes from the environment.** ConfigMaps and Secrets become environment variables read by the settings class. Secrets never appear in code, images, logs or error messages.
7. **Database connections are a shared budget.** Pool size × replicas × apps stays below PostgreSQL's `max_connections`. Do not raise a pool size without checking the budget.
8. **Migrations stay backward compatible.** During a rolling deploy the old and the new version run at the same time. Expand first (new tables, nullable columns), deploy code that works with both, contract later (drop old columns) in a separate release. Migrations run once per deploy, never at every pod start.
9. **Respect memory limits.** Stream or paginate large data; never load whole tables or files into memory.
10. **Logs go to stdout as JSON** and carry a request or job id. No log files.
11. **Time is UTC**, with timezone-aware datetimes.
12. **Agents never touch production.** Deploys and manual tests happen on DEV first, run by people or CI.

## This repository

The installing agent fills this in, one line per fact, `UNKNOWN` where the code does not tell.

- Environments and namespaces:
- How each app runs (Deployment and replicas, CronJob and schedule, worker):
- Where the manifests or charts live:
- How and where migrations run:
- PostgreSQL (one database or one per app; connection budget):
- Redis (what it is used for):
- Deviations from the rules above (each also listed under "Known debt" in `architecture.md`):
