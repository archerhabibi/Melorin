# Recovery and rollback runbook (H1-005)

Commands run as root in `/opt/melorin`. Background: `docs/18-OPERATIONS-DEPLOYMENT-DR.md`, `melorin backup` help, header of `scripts/deploy.sh`.

## Before any migration or destructive step

1. `melorin backup now "<task id>"` - note the file name it prints.
2. `melorin backup verify <NAME> --deep` - decrypts and checks every file.
3. `melorin backup verify <NAME> --drill` - restores into a scratch database, compares every row count, drops the scratch database.
4. Record name, size, timestamp and SHA-256 in `PROGRESS.md`. Never print or commit the key files.

Do not continue if any step fails.

## Undo a bad code deploy

`scripts/deploy.sh --ref <previous-good-sha>`

It rolls the code back by itself when a deploy fails its health check. The database schema is NOT downgraded.
`--db-downgrade` is opt-in and some downgrades do nothing, so do not rely on it. To get the old schema and data back, restore a backup.

## Restore data

1. Decide which backup: `melorin backup list`. Data written after that backup will be lost.
2. Check it: `melorin backup verify <NAME> --drill`.
3. `melorin restore <NAME>` - needs the age identity (`--identity FILE` when it is not on this server).
   Add `--start-paused` if another server may still be running the same bots.
4. Check `/health/ready`, sign-in, and one read of orders and wallet.
5. `melorin restore --commit` to keep it, or `melorin restore --rollback` to go back. Check with `melorin restore --status`.

## Lost server

A backup is useful only with a copy of the backup file AND the age identity kept away from this server
(`melorin backup download <NAME> <DIR>`, `melorin backup key`). On the new server use `melorin restore --from FILE --identity FILE`.

## Limits of what has been proven

- The drill of 2027-01-02 restored the database into a scratch database on the same PostgreSQL server. It did not prove a restore onto an empty machine or put the uploaded files back.
- The weekly GitHub workflow `restore-drill.yml` last succeeded on 2026-12-31 (commit `759e1bb6`).
- Recovery time and recovery point targets are not set yet (H10-007). The scheduled backup runs once a day.
