# Operations Specification — Runtime, Delivery and Recovery

## 1. Runtime

Docker Compose defines PostgreSQL 16, Redis 7, a one-shot Alembic migration job, Core API, ARQ worker, Telegram runners, web frontends and observability/backup services. Containers have memory/CPU caps, health checks, bounded log rotation, reduced Linux capabilities and read-only filesystems where practical. Image references are pinned by digest in the inspected compose file.

## 2. Requirements

- **MEL-OPS-RUN-001:** A fresh deployment MUST run schema migrations successfully before API/worker start.
- **MEL-OPS-RUN-002:** Every long-running service MUST have health checks, restart policy and resource bounds.
- **MEL-OPS-RUN-003:** Hosted settings MUST reject weak/default secrets, invalid encryption key, wildcard CORS and unsafe public URLs.
- **MEL-OPS-RUN-004:** Containers MUST run with least privilege, read-only root filesystem where feasible, dropped capabilities and no-new-privileges.
- **MEL-OPS-RUN-005:** Secrets MUST be injected securely and never committed in real form.
- **MEL-OPS-RUN-006:** Deploy MUST pin immutable image tags/digests and associate deployment with commit SHA.
- **MEL-OPS-RUN-007:** Deployment MUST wait for readiness and verify critical routes/worker heartbeat.
- **MEL-OPS-RUN-008:** Rollout failure MUST have a documented recovery path that does not destroy persistent volumes.
- **MEL-OPS-BKP-001:** Database and required file data MUST be backed up with encryption and integrity checks.
- **MEL-OPS-BKP-002:** Off-site S3-compatible copy SHOULD be supported and independently verified.
- **MEL-OPS-BKP-003:** Retention MUST be bounded and deletion verifiable.
- **MEL-OPS-BKP-004:** Restore drills MUST restore into an isolated environment and run application-level verification.
- **MEL-OPS-BKP-005:** Encryption-key backup/rotation and restore must be documented; database backup without keys is not a usable recovery artifact.
- **MEL-OPS-OBS-001:** Liveness/readiness/metrics endpoints MUST have documented exposure and authentication policy.
- **MEL-OPS-OBS-002:** Alerts MUST have severity, owner, runbook and actionable remediation.
- **MEL-OPS-OBS-003:** Worker, DB, Redis, panel, payment and webhook health MUST be independently observable.
- **MEL-OPS-REL-001:** Release gates MUST include lint, type checks, unit/service/HTTP/adapter/PostgreSQL tests, security scans, image scan, migration checks and deploy/restore smoke tests.

## 3. Recovery objectives

RPO, RTO, backup frequency, restore throughput and acceptable data loss are not derivable from code. The product owner must set targets; backup schedule and retention should then be calculated from those targets.

## 4. Operational acceptance scenarios

- Fresh host deploy applies migration and reaches API readiness only after DB/Redis and worker checks pass.
- Redis failure in production causes rate-limited authentication to fail closed, not silently use process-local counters.
- Restore drill recovers database and file storage and verifies login/catalog/wallet/ledger integrity.
- A container restart does not lose database/outbox or bot conversation state stored in durable volumes.
- Host disk exhaustion is prevented by bounded logs, backup retention and storage monitoring.
- Deployment of a new API image can be traced to exact source commit and image digest.

## 5. Open decisions

Set RPO/RTO, maintenance windows, on-call model, production topology, external monitoring, data residency, secret manager, disaster recovery region and release approval process.
