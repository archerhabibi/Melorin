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
# E2E_FULL=1 continues with the paths that keep the previous data: `restore --keep-previous` then `--commit`, and `--keep-previous`
# then `--rollback` (the system must come back exactly as it was damaged), a corrupted bundle and a bundle signed by a key this
# installation does not trust (both refused, nothing changed) and the new-server case: its own age and signing keys, empty backup folder,
# another MELORIN_ENCRYPTION_KEY / MELORIN_JWT_SECRET, bundle given with --from and the operator's old identity (the backup's key must
# land in MELORIN_ENCRYPTION_KEY_PREVIOUS, the signing secret must come back, the undo point must open with the new identity). About 15 more minutes: every restore restarts the whole front.
# Needs docker + docker compose + openssl + age-keygen + rsync + python3 (cryptography) on the host, free ports 80/443 (the restore
# starts the whole front, caddy included) and about 4 GB of RAM / 10 minutes for the image builds.
# E2E_EXTERNAL_PROXY=1 runs the same scenarios in the external-proxy install mode instead (no caddy; api/store_web/admin_web are published on
# 127.0.0.1:18000/18080/18081), so the test can run next to a live stack that owns 80/443. Use COMPOSE_PARALLEL_LIMIT=1 on a small host.
# Nothing outside the temp directory and its own compose project is touched.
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
if [ "${E2E_EXTERNAL_PROXY:-0}" = 1 ]; then
  # melorin.sh reads the install mode from $APP_DIR/var (not copied above): external proxy = no caddy, no 80/443
  mkdir -p var
  printf 'EXTERNAL_PROXY=true\n' > var/install-mode
fi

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
# the same function an installation runs (needs root: the signing key must belong to the container user)
# shellcheck source=lib/backup_keys.sh
. ./scripts/lib/backup_keys.sh
bk_ensure_signing_key secrets/backup || fail "could not set up the backup signing key (run this test as root)"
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
BK1="$(printf '%s\n' "$out" | sed -n 's/.*backup succeeded: \(melorin-[^ ]*\.mbk\.age\).*/\1/p' | head -n1)"
[ -n "$BK1" ] || fail "could not read the name of the new backup from: $out"

step "damaging the data"
psql -c "update e2e_marker set v='AFTER-CORRUPTION'; create table e2e_junk(x int);" >/dev/null
api 'rm /app/var/storage/m/marker.txt; echo junk > /app/var/storage/junk.txt'

step "melorin restore latest --yes"
BK_READY_TIMEOUT="${BK_READY_TIMEOUT:-300}" bash ./melorin.sh restore latest --yes 2>&1 | sed 's/\x1b\[[0-9;]*m//g' | tail -n 15

# --- assertions shared by the scenarios
expect_restored() { # the data of backup BK1 is live
  [ "$(psql -c 'select v from e2e_marker')" = "before-backup" ] || fail "$1: the seeded row did not come back"
  [ "$(psql -c "select count(*) from pg_tables where tablename in ('e2e_junk','e2e_junk2')")" = "0" ] || fail "$1: a table created after the backup survived"
  [ "$(api 'cat /app/var/storage/m/marker.txt')" = "KEEP-ME" ] || fail "$1: the uploaded file did not come back"
  api 'test ! -e /app/var/storage/junk.txt && test ! -e /app/var/storage/junk2.txt' || fail "$1: a file created after the backup survived"
}
expect_no_leftovers() { # nothing of an unfinished or finished restore is lying around
  [ "$(psql -c "select count(*) from pg_database where datname <> all(array['melorin','postgres','template0','template1'])")" = "0" ] \
    || fail "$1: a temporary or previous database was left behind"
  api 'ls -d /app/var/storage.* /app/var/.restore-* /app/var/backups/.restore-state.json 2>/dev/null | wc -l' | grep -qx 0 \
    || fail "$1: a temporary storage directory or the restore state file was left behind"
  [ ! -e var/env.before-restore ] || fail "$1: the .env copy of the restore was not removed"
}
wait_api() { for _ in $(seq 40); do api true >/dev/null 2>&1 && return 0; sleep 3; done; fail "the api container did not come back"; }
mel() { BK_READY_TIMEOUT="${BK_READY_TIMEOUT:-300}" bash ./melorin.sh "$@" 2>&1 | sed 's/\x1b\[[0-9;]*m//g' | tail -n 12; }

step "checking the result"
expect_restored "restore"
expect_no_leftovers "restore"
echo "E2E OK: backup -> damage -> restore brought the data back"

[ "${E2E_FULL:-0}" = 1 ] || { echo "(E2E_FULL=1 also runs the --keep-previous, --commit and --rollback paths)"; exit 0; }

damage() { # damage NAME: change the row, add a table and a file, delete the uploaded file (idempotent: a --rollback leaves the previous damage in place)
  psql -c "update e2e_marker set v='$1'; create table if not exists e2e_junk2(x int);" >/dev/null
  api 'rm -f /app/var/storage/m/marker.txt; echo junk > /app/var/storage/junk2.txt'
}

step "restore --keep-previous keeps the way back open; --commit then drops it"
damage DAMAGE-A
mel restore "$BK1" --yes --keep-previous
expect_restored "restore --keep-previous"
# capture first: under pipefail `cmd | grep -q` fails with SIGPIPE when grep closes the pipe before cmd has finished writing, even on a match
pend_status="$(bash ./melorin.sh restore --status 2>&1)" || true
case "$pend_status" in *'"phase": "swapped"'*) ;; *) fail "--keep-previous: the restore is not reported as pending (swapped); --status said: $pend_status" ;; esac
[ "$(psql -c "select count(*) from pg_database where datname like 'melorin\_pre\_restore\_%'")" = "1" ] || fail "--keep-previous: the previous database was not kept"
api 'ls -d /app/var/storage.pre-restore-* >/dev/null 2>&1' || fail "--keep-previous: the previous uploads were not kept"
mel restore --commit
expect_restored "restore --commit"
expect_no_leftovers "restore --commit"

step "restore --keep-previous, then --rollback puts the damaged system back exactly as it was"
damage DAMAGE-B
mel restore "$BK1" --yes --keep-previous
expect_restored "restore --keep-previous (2)"
mel restore --rollback
wait_api
[ "$(psql -c 'select v from e2e_marker')" = "DAMAGE-B" ] || fail "--rollback: the row of the previous state did not come back"
[ "$(psql -c "select count(*) from pg_tables where tablename='e2e_junk2'")" = "1" ] || fail "--rollback: the table of the previous state did not come back"
api 'test ! -e /app/var/storage/m/marker.txt && test -e /app/var/storage/junk2.txt' || fail "--rollback: the uploads of the previous state did not come back"
expect_no_leftovers "restore --rollback"

step "a damaged bundle is refused and changes nothing"
OFFSITE="$WORK/offsite"; mkdir -p "$OFFSITE"
mel backup download "$BK1" "$OFFSITE"
[ -s "$OFFSITE/$BK1" ] || fail "melorin backup download did not copy the bundle out"
cp "$OFFSITE/$BK1" "$OFFSITE/corrupt.mbk.age"
python3 - "$OFFSITE/corrupt.mbk.age" <<'FLIP'
import sys
path = sys.argv[1]
data = bytearray(open(path, "rb").read())
data[len(data) // 2] ^= 0xFF  # one flipped byte in the middle: age's authentication must notice
open(path, "wb").write(data)
FLIP
if mel restore --from "$OFFSITE/corrupt.mbk.age" --yes >/dev/null; then fail "a corrupted bundle was accepted"; fi
[ "$(psql -c 'select v from e2e_marker')" = "DAMAGE-B" ] || fail "a refused restore changed the data"
api 'test ! -e /app/var/backups/.incoming.part' || fail "the refused import left its temporary copy behind"
expect_no_leftovers "refused restore"

step "a backup signed with a key this installation does not trust is refused and changes nothing (design D10)"
mv secrets/backup/signing-key.pem "$OFFSITE/real-signing-key.pem"
openssl genpkey -algorithm ed25519 -out secrets/backup/signing-key.pem 2>/dev/null
chown 10001:10001 secrets/backup/signing-key.pem
out="$(bash ./melorin.sh backup now 2>&1)" || { echo "$out" >&2; fail "could not make the foreign-signed backup"; }
FORGED="$(printf '%s\n' "$out" | sed -n 's/.*backup succeeded: \(melorin-[^ ]*\.mbk\.age\).*/\1/p' | head -n1)"
[ -n "$FORGED" ] || fail "could not read the name of the foreign-signed backup from: $out"
mv -f "$OFFSITE/real-signing-key.pem" secrets/backup/signing-key.pem
if out="$(mel restore "$FORGED" --yes)"; then fail "a backup signed by an unknown key was accepted"; fi
case "$out" in *"signed by another key"*) ;; *) fail "refused for the wrong reason: $out" ;; esac
[ "$(psql -c 'select v from e2e_marker')" = "DAMAGE-B" ] || fail "a refused restore changed the data"
expect_no_leftovers "refused foreign-signed restore"

step "restore on a 'new server': its own age and signing keys, empty backup folder, other encryption key and signing secret"
cp secrets/backup/age-identity.txt "$OFFSITE/old-identity.txt" # the operator's off-server copy
rm -f secrets/backup/signing-key.pem secrets/backup/age-identity.txt
age-keygen -o secrets/backup/age-identity.txt >/dev/null 2>&1
sed -n 's/^# public key: //p' secrets/backup/age-identity.txt > secrets/backup/recipients.txt
bk_ensure_signing_key secrets/backup || fail "could not set up the signing key of the new server"
api 'rm -f /app/var/backups/melorin-*'
OLD_JWT="$(sed -n 's/^MELORIN_JWT_SECRET=//p' .env)"
NEWKEY="$(python3 -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')"
sed -i -e "s|^MELORIN_ENCRYPTION_KEY=.*|MELORIN_ENCRYPTION_KEY=$NEWKEY|" -e "s|^MELORIN_JWT_SECRET=.*|MELORIN_JWT_SECRET=$(openssl rand -hex 32)|" .env
damage DAMAGE-C
mel restore --from "$OFFSITE/$BK1" --identity "$OFFSITE/old-identity.txt" --yes
wait_api
expect_restored "restore --from on a new server"
expect_no_leftovers "restore --from on a new server"
[ "$(sed -n 's/^MELORIN_ENCRYPTION_KEY=//p' .env)" = "$NEWKEY" ] || fail "the server's own encryption key was changed"
[ "$(sed -n 's/^MELORIN_ENCRYPTION_KEY_PREVIOUS=//p' .env)" = "$FERNET" ] || fail "the backup's key was not added to MELORIN_ENCRYPTION_KEY_PREVIOUS"
[ "$(sed -n 's/^MELORIN_JWT_SECRET=//p' .env)" = "$OLD_JWT" ] || fail "the signing secret of the backup was not put back"

# Both checks go by NAME: `latest` skips undo points and is whatever else is newest - the imported bundle (made by the OLD server's key) or
# a backup that the new server's own scheduler made meanwhile - and each of those opens with a different identity.
listing() { bash ./melorin.sh backup list 2>/dev/null | sed 's/\x1b\[[0-9;]*m//g'; }
echo ">> backups on the new server: $(listing | awk '{print $1 " (" $4 ")"}' | tr '\n' ' ')"
# the undo point was made by the new server: it must open and verify with the new server's own identity
UNDO="$(listing | awk '$4 == "pre-restore" { print $1; exit }')"
[ -n "$UNDO" ] || fail "the new server did not keep the backup it made before the restore (backup list: $(listing | tr '\n' '|'))"
mel backup verify "$UNDO" --deep >/dev/null || fail "the backup the new server made before the restore does not verify with its own identity"
# the imported bundle (adopted under the name it was made with) opens with the operator's own copy of the OLD identity, signature included
mel backup verify "$BK1" --deep --identity "$OFFSITE/old-identity.txt" >/dev/null || fail "the imported bundle does not verify with the old identity"

echo "E2E FULL OK: --keep-previous, --commit, --rollback, refused bundles (damaged, foreign-signed) and a restore on a new server behave on the real stack"
