# Agent handoff progress log

Public repository: no security details here. Private notes live on the server, outside the repository.

Taken over on 2027-01-02 01:25 UTC. One agent at a time should write to this checkout and this file.

### [H0-001] Git state — 2027-01-02
- Status: VERIFIED
- Baseline commit: 40752e86
- Changed files: none
- Evidence / commands: git status, rev-parse, branch -avv, remote -v, ls-remote
- Tests and results: see BASELINE.md
- Risks / rollback: none (read only)
- Next task: H0-002

### [H0-002] Runtime baseline — 2027-01-02
- Status: VERIFIED
- Baseline commit: 40752e86
- Changed files: none
- Evidence / commands: docker ps, compose logs, health endpoints, read-only SQL, file checksums
- Tests and results: 12 services healthy; container code equals the commit
- Risks / rollback: none (read only)
- Next task: H0-003

### [H0-003] Audit reconciliation — 2027-01-02
- Status: INVESTIGATING
- Baseline commit: 40752e86
- Changed files: none in the repository
- Evidence / commands: code inspection of the P0 set and the priority areas; results kept privately on the server
- Tests and results: no reproduction tests yet; audit IDs outside the priority areas are not revalidated
- Risks / rollback: none (read only)
- Next task: H0-004

### [H0-004] Module map — 2027-01-02
- Status: VERIFIED
- Baseline commit: 40752e86
- Changed files: docs/agent-handoff/BASELINE.md
- Evidence / commands: AST import scan of apps/api/melorin
- Tests and results: no mutual module imports
- Risks / rollback: none
- Next task: H0-005

### [H0-005] Test baseline — 2027-01-02
- Status: VERIFIED for the gates listed as passed in BASELINE.md; the local PostgreSQL lane has no result (CI on the same commit passed)
- Baseline commit: 40752e86
- Changed files: docs/agent-handoff/BASELINE.md
- Evidence / commands: CI gates mirrored in throwaway containers (logs on the server: /root/melorin-work/h0-20270102); GitHub check-runs
- Tests and results: see BASELINE.md
- Risks / rollback: none
- Commit: this file's own commit (branch docs/agent-handoff-20270102)
- Push / branch: docs/agent-handoff-20270102
- Next task: H1-001 (backup configuration), then H1-002..H1-004 (verified backup and isolated restore drill). No migration before that.

### [H1-001] Backup configuration — 2027-01-02
- Status: VERIFIED
- Baseline commit: 40752e86
- Changed files: none
- Evidence / commands: backup CLI help and list, compose config (names only); daily scheduled backups present, retention 30 days
- Tests and results: latest scheduled backup listed at schema head
- Risks / rollback: storage and key placement notes are in the private notes on the server
- Next task: H1-002

### [H1-002 / H1-003] Fresh backup — 2027-01-02
- Status: VERIFIED
- Baseline commit: 40752e86
- Changed files: none (one backup file and its history row created)
- Evidence / commands: `python -m melorin.worker.backup_run --kind manual`; `melorin backup verify <name> --deep`
- Tests and results: checksum OK; decrypted, signature valid, 13 files and dump match the manifest (1715 rows)
- Backup reference: melorin-20270102T013218Z.mbk.age, 1720936 bytes, 2027-01-02T01:32:21Z, SHA-256 0ec0a05b7b2a1c56d4c45a32c771f3005f3e2532220d52136363c608f1f66bb1, retention 30 days
- Risks / rollback: none
- Next task: H1-004

### [H1-004] Isolated restore drill — 2027-01-02
- Status: VERIFIED
- Baseline commit: 40752e86
- Changed files: none
- Evidence / commands: `melorin backup verify melorin-20270102T013218Z.mbk.age --drill`
- Tests and results: passed; 86 tables, 1715 rows, revision 0012_ticket_author_kind; scratch database and temporary containers removed
- Risks / rollback: same PostgreSQL server; uploaded files not restored by the drill (see RECOVERY-RUNBOOK.md)
- Next task: H1-005

### [H1-005] Recovery runbook — 2027-01-02
- Status: FIXED_UNVERIFIED (written from the tool help and script headers; restore and rollback commands not rehearsed)
- Baseline commit: 40752e86
- Changed files: docs/agent-handoff/RECOVERY-RUNBOOK.md
- Commit: this file's own commit
- Push / branch: docs/agent-handoff-20270102
- Risks / rollback: rehearse a full restore on a separate machine before real data exists
- Next task: H2-001 (map user -> API -> adapter -> destination panel -> result). H1 gate for migrations is open only with a fresh backup and drill taken at that time.

### [H2-001] Order-to-panel map - 2027-01-02 (session start)
- Status: INVESTIGATING
- Taken over at 2027-01-02 01:47 UTC (last write by the previous session: 01:33 UTC; no running build, test or git process seen).
- Baseline commit: 40752e86
- Scope: H2-001 to H2-006. Read the code, document the real flow and ownership, write proposed ADRs. Documentation only.
- Tests: guards for docs and secrets, import-linter, targeted tests in throwaway containers if a claim needs proof.
- Risks / rollback: none for code or data (no code change, no migration, no service change). Docs can be reverted by commit.

### [H2-001..H2-006] Takeover - 2027-01-02
- Status: INVESTIGATING
- Taken over at 02:02 UTC from the session started at 01:47 (its last file write seen: 01:52 UTC; no running test, build or git process since).
- Its drafts (kept outside the repository) are re-checked against the code before they are committed.
- Risks / rollback: documentation only. No code, migration or service change.

### [H2-001 / H2-002 / H2-005] Mediation map, ownership, dependencies - 2027-01-02
- Status: VERIFIED by reading the code (write ownership is a heuristic scan; nothing was run against a live panel)
- Baseline commit: 40752e86
- Changed files: docs/architecture/MEDIATION-MAP.md, docs/00-DOCUMENTATION-INDEX.md
- Evidence / commands: code reading, AST scan (previous session), re-check of cadences, retry settings, import sites and capability declarations
- Tests and results: lint-imports 9 kept, 0 broken
- Risks / rollback: documentation only
- Next task: H2-003

### [H2-003] Adapters and capability contract - 2027-01-02
- Status: VERIFIED for declarations in the code; behaviour against live PasarGuard / Sanaei is NOT tested (H5-007)
- Baseline commit: 40752e86
- Changed files: docs/architecture/MEDIATION-MAP.md section 3
- Risks / rollback: documentation only
- Next task: H2-004

### [H2-004 / H2-006] Panel boundary and structural ADRs - 2027-01-02
- Status: INVESTIGATING (ADR-002, ADR-003 and ADR-004 are proposed and wait for the owner's decision; no code changed)
- Baseline commit: 40752e86
- Changed files: docs/architecture/decisions/ADR-002, ADR-003, ADR-004
- Tests and results: secret check, docs guard, docs canonical-set and release-guard tests passed (19 tests) in a throwaway container
- Commit: this file's own commit
- Push / branch: docs/agent-handoff-20270102
- Risks / rollback: revert this commit
- Next task: H3 (start with H3-002, then H3-004). Read the private notes on the server first: they list what was found and what needs the owner's go-ahead.

### Notes for the next agent - 2027-01-02
- One session at a time. Check PROGRESS.md and recent file times before writing.
- A server call that waited 300 s failed at the MCP endpoint, and so did the next one. Run long work in the background and poll it.
- Throwaway container h2-py (sleeps 2 h from 01:46 UTC, then stops) and the stopped h0-node can be removed.
- A fresh backup and restore drill (H1) is still required right before the first migration.
