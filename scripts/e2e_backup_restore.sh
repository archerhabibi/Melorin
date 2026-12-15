#!/usr/bin/env bash
# End-to-end proof that `melorin backup now` + `melorin restore` really bring data back on the REAL docker compose stack
# (the unit and PostgreSQL tests cover the engine, scripts/test_backup_cli.sh covers the orchestration with a fake compose).
#
#   bash scripts/e2e_backup_restore.sh          (or: make e2e-restore)
#
# What it does, in a throw-away COPY of the checkout with its own compose project and a generated .env / age key:
#   1. builds the images and starts the core services, seeds one table row and one uploaded file
#   2. takes a backup with `melorin backup now`
#   3. damages the data (changes the row, adds a table and a file, deletes the uploaded file)
#   4. runs `melorin restore latest --yes`
#   5. checks that the row, the file and the schema are exactly as in step 1 and that no temporary copies are left
# Needs docker + docker compose + openssl + age-keygen + rsync + python3 (cryptography) on the host, free ports 80/443 (the restore
# starts the whole front, caddy included) and about 4 GB of RAM / 10 minutes for the image builds. Nothing outside the temp directory
# and its own compose project is touched.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
for tool in docker openssl age-keygen python3 rsync; do command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 2; }; done

WORK="$(mktemp -d /tmp/melorin-e2e.XXXXXX)"
export COMPOSE_PROJECT_NAME="melorin-e2e-$$"
cleanup() {
  local rc=$?
  # melorin.sh starts the profile services (caddy: COMPOSE_PROFILES from .env); a plain `down` would leave them running
  (cd "$WORK" 2>/dev/null && docker compose --profile "*" down -v --remove-orphans >/dev/null 2>&1) || true
  rm -rf "$WORK"
  [ "$rc" = 0 ] || echo "E2E FAILED (exit $rc)" >&2
  exit "$rc"
}
trap cleanup EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }
step() { echo ">> $*"; }

step "copying the checkout to $WORK"
rsync -a --exclude .git --exclude node_modules --exclude .hypothesis --exclude .env --exclude var "$ROOT/" "$WORK/"
# a restrictive umask on the host would make infra files unreadable for the non-root users inside the images (alertmanager runs as nobody)
chmod -R go+rX "$WORK"
cd "$WORK"

step "generating a throw-away .env and age key"
PW="$(openssl rand -hex 16)"
FERNET="$(python3 -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())' 2>/dev/null || true)"
[ -n "$FERNET" ] || fail "python3 needs the 'cryptography' package to make a Fernet key"
cp .env.example .env
sed -i \
  -e "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$PW|" \
  -e "s|replace-with-a-long-random-password@postgres|$PW@postgres|" \
  -e "s|^MELORIN_JWT_SECRET=.*|MELORIN_JWT_SECRET=$(openssl rand -hex 32)|" \
  -e "s|^MELORIN_ENCRYPTION_KEY=.*|MELORIN_ENCRYPTION_KEY=$FERNET|" \
  -e "s|^MELORIN_BOT_SERVICE_SECRET=.*|MELORIN_BOT_SERVICE_SECRET=$(openssl rand -hex 16)|" \
  -e "s|^MELORIN_METRICS_TOKEN=.*|MELORIN_METRICS_TOKEN=$(openssl rand -hex 16)|" \
  -e "s|^MELORIN_HEALTH_TOKEN=.*|MELORIN_HEALTH_TOKEN=$(openssl rand -hex 16)|" \
  -e "s|^MELORIN_BOOTSTRAP_ADMIN_PASSWORD=.*|MELORIN_BOOTSTRAP_ADMIN_PASSWORD=$(openssl rand -hex 12)Aa1|" .env
# the compose network has a FIXED subnet: use another one so the test can run next to a real stack (override with E2E_SUBNET on a clash)
sed -i "s|^MELORIN_SUBNET=.*|MELORIN_SUBNET=${E2E_SUBNET:-172.31.250.0/24}|" .env
grep -q '^MELORIN_SUBNET=' .env || echo "MELORIN_SUBNET=${E2E_SUBNET:-172.31.250.0/24}" >> .env
chmod 600 .env
mkdir -p secrets/backup
age-keygen -o secrets/backup/age-identity.txt >/dev/null 2>&1
sed -n 's/^# public key: //p' secrets/backup/age-identity.txt > secrets/backup/recipients.txt
chmod 644 secrets/backup/recipients.txt
docker compose config >/dev/null || fail "docker compose config is invalid"

step "building the images (the restore starts the whole front, so every image it needs is built up front)"
docker compose build api admin_web store_web >/dev/null
step "starting the core services"
docker compose up -d --wait postgres redis secrets_init migrate api backup >/dev/null

psql() { docker compose exec -T postgres psql -U melorin -d melorin -tA "$@"; }
api() { docker compose exec -T api sh -c "$1"; }

step "seeding a row and an uploaded file"
psql -c "create table e2e_marker(v text); insert into e2e_marker values ('before-backup');" >/dev/null
api 'mkdir -p /app/var/storage/m && echo KEEP-ME > /app/var/storage/m/marker.txt'

export NONINTERACTIVE=1
step "melorin backup now"
out="$(bash ./melorin.sh backup now 2>&1)" || { echo "$out" >&2; fail "melorin backup now failed"; }
echo "$out" | tail -n 3
case "$out" in *"backup succeeded"*) ;; *) fail "the backup did not report success" ;; esac

step "damaging the data"
psql -c "update e2e_marker set v='AFTER-CORRUPTION'; create table e2e_junk(x int);" >/dev/null
api 'rm /app/var/storage/m/marker.txt; echo junk > /app/var/storage/junk.txt'

step "melorin restore latest --yes"
BK_READY_TIMEOUT="${BK_READY_TIMEOUT:-300}" bash ./melorin.sh restore latest --yes 2>&1 | sed 's/\x1b\[[0-9;]*m//g' | tail -n 15

step "checking the result"
[ "$(psql -c 'select v from e2e_marker')" = "before-backup" ] || fail "the seeded row did not come back"
[ "$(psql -c "select count(*) from pg_tables where tablename='e2e_junk'")" = "0" ] || fail "a table created after the backup survived"
[ "$(api 'cat /app/var/storage/m/marker.txt')" = "KEEP-ME" ] || fail "the uploaded file did not come back"
api 'test ! -e /app/var/storage/junk.txt' || fail "a file created after the backup survived"
[ "$(psql -c "select count(*) from pg_database where datname <> all(array['melorin','postgres','template0','template1'])")" = "0" ] \
  || fail "a temporary database was left behind"
api 'ls -d /app/var/storage.* /app/var/.restore-* /app/var/backups/.restore-state.json 2>/dev/null | wc -l' | grep -qx 0 \
  || fail "a temporary storage directory or the restore state file was left behind"
[ ! -e var/env.before-restore ] || fail "the .env copy of the restore was not removed"

echo "E2E OK: backup -> damage -> restore brought the data back"
