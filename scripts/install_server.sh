#!/usr/bin/env bash
# Melorin server installer (Ubuntu/Debian). Run as root on the target server:
#   DOMAIN=shop.example.com ADMIN_DOMAIN=admin.example.com ADMIN_EMAIL=you@example.com \
#   bash scripts/install_server.sh
# Optional: MAIN_BOT_TOKEN (otherwise you are asked for it), ADMIN_TELEGRAM_ID (numeric Telegram ID of the main admin:
# the very important alerts - panel/node failures, failed provisioning, customer payments - are delivered to it by the main bot),
# MAIN_STORE_NAME (the name customers see on your store; empty = a neutral default, and the admin panel renames it any time.
# It is never assumed to be "Melorin", which is only the platform's name), REPO_URL, REPO_REF, APP_DIR,
# SKIP_BOT_PROMPT=1 (never ask for the token / Telegram ID; used by the melorin menu, which asks them itself),
# EXTERNAL_PROXY=true when ports 80/443 are already owned by a host proxy.
# MELORIN_FORCE=1 downgrades RAM/disk/OS-version failures to warnings; MELORIN_PREFLIGHT_DONE=1 skips the server check (melorin.sh did it).
# Idempotent: an existing .env is never overwritten. New environments are
# assembled in .env.tmp and atomically renamed only after validation succeeds.
# Default mode uses the bundled Caddy. EXTERNAL_PROXY=true uses loopback
# bindings and leaves TLS/routing to the existing host proxy.
set -euo pipefail
# A dropped SSH session / closed terminal must not kill the install halfway: the first admin password would be lost.
# (melorin.sh already runs this script in its own session with a log file; this protects direct runs too.)
trap '' HUP
# shellcheck source=lib/common.sh
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/lib/common.sh"
fail() { printf '!! %s\n' "$*" >&2; exit 1; }
# Hosts hardened with umask 077 clone files as 0600/0700; containers running as non-root users (alertmanager,
# prometheus = 'nobody') then cannot read their bind-mounted config. Secrets are chmod-ed explicitly later.
umask 022

REPO_URL="${REPO_URL:-https://github.com/archerhabibi/melorin-py.git}"
# Default ref: the newest release tag (vX.Y.Z), or `main` while no tag exists - the same rule as get.sh. Never a hidden commit pin.
if [ -z "${REPO_REF:-}" ]; then
  REPO_REF="$(git ls-remote --tags --refs "$REPO_URL" 'v[0-9]*' 2>/dev/null | sed 's#.*refs/tags/##' | { grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' || true; } | sort -V | tail -n1)"
  REPO_REF="${REPO_REF:-main}"
fi
APP_DIR="${APP_DIR:-/opt/melorin}"
DOMAIN="${DOMAIN:?set DOMAIN, e.g. shop.example.com}"
ADMIN_DOMAIN="${ADMIN_DOMAIN:?set ADMIN_DOMAIN, e.g. admin.example.com}"
ADMIN_EMAIL="${ADMIN_EMAIL:?set ADMIN_EMAIL}"
EXTERNAL_PROXY="${EXTERNAL_PROXY:-false}"

compose_files=(-f docker-compose.yml)
if [ "$EXTERNAL_PROXY" = "true" ]; then
  compose_files+=(-f docker-compose.external.yml)
else
  export COMPOSE_PROFILES="${COMPOSE_PROFILES:-local-proxy}"
fi
# </dev/null: nothing here is interactive, and a docker command must never swallow the terminal / the rest of a piped script.
compose() { docker compose "${compose_files[@]}" "$@" </dev/null; }

[ "$(id -u)" -eq 0 ] || fail "Run as root."
valid_domain "$DOMAIN"       || fail "DOMAIN '$DOMAIN' is not a valid domain name (example: shop.example.com)."
valid_domain "$ADMIN_DOMAIN" || fail "ADMIN_DOMAIN '$ADMIN_DOMAIN' is not a valid domain name (example: admin.example.com)."
[ "$DOMAIN" != "$ADMIN_DOMAIN" ] || fail "ADMIN_DOMAIN must differ from DOMAIN."
valid_email "$ADMIN_EMAIL"   || fail "ADMIN_EMAIL '$ADMIN_EMAIL' is not usable (.test/.local/.invalid/.onion domains are refused by the app's login validator)."

# Is this server fit? (melorin.sh runs the same gate before it asks its questions and then sets MELORIN_PREFLIGHT_DONE.)
if [ -z "${MELORIN_PREFLIGHT_DONE:-}" ]; then
  echo ">> Checking this server"
  PF_FAIL=0; preflight_system
  [ "$PF_FAIL" -eq 0 ] || fail "This server does not meet the minimum requirements (see above). Fix that, or accept the risk with MELORIN_FORCE=1."
fi

# Only bundled-proxy installs require public ports to be free; say WHO holds them.
if [ "$EXTERNAL_PROXY" != "true" ] && [ ! -f "$APP_DIR/.env" ]; then
  for p in 80 443; do
    if owner="$(port_owner "$p")"; then
      fail "Port ${p} is already in use by ${owner}; free it (e.g. systemctl disable --now nginx apache2) or install with EXTERNAL_PROXY=true."
    fi
  done
fi

# git/openssl/iproute2 normally come from get.sh; this keeps a direct `bash scripts/install_server.sh` working too.
pkgs=(); for t in git openssl; do command -v "$t" >/dev/null 2>&1 || pkgs+=("$t"); done
command -v ss >/dev/null 2>&1 || pkgs+=(iproute2)
[ "${#pkgs[@]}" -eq 0 ] || apt_install "${pkgs[@]}" || fail "Could not install ${pkgs[*]}."
# Docker Engine + the Compose v2 plugin (new enough) + a running daemon; installs whatever is missing.
ensure_docker || exit 1

if [ ! -d "$APP_DIR/.git" ]; then
  retry 4 5 git clone --quiet "$REPO_URL" "$APP_DIR" || fail "git clone of $REPO_URL failed (network?)."
fi
cd "$APP_DIR"
# Permissions are managed here (chmod below); without this git reports every changed mode bit as a local edit.
git config core.fileMode false
# Never deploy an unreviewed moving branch. Fetch EVERYTHING (the old `fetch origin main` missed any other branch) and check out the ref.
retry 4 5 git fetch --quiet --tags origin || fail "git fetch failed (network?)."
# A branch name (e.g. main) means "latest of that branch"; tags/commits are used as given.
if git rev-parse --verify --quiet "origin/${REPO_REF}^{commit}" >/dev/null; then
  git checkout --quiet --detach "origin/${REPO_REF}"
else
  git checkout --quiet --detach "$REPO_REF"
fi
# Remember how this server was installed so `melorin` (melorin.sh) can update it the same way.
mkdir -p var
# One installer at a time (a second run would race the first on .env and the database).
exec 9>var/install.lock
flock -n 9 || fail "Another installation is already running (var/install.lock). Follow it: tail -f ${MELORIN_LOG_FILE}"
printf 'EXTERNAL_PROXY=%s\nREPO_REF=%s\n' "$EXTERNAL_PROXY" "$REPO_REF" > var/install-mode
chmod +x melorin.sh get.sh 2>/dev/null || true
# A checkout made earlier under umask 077 (manual git clone) leaves bind-mounted config unreadable for the non-root
# containers (alertmanager/prometheus run as nobody). Re-apply readable perms on everything except secrets and .git.
find . -path ./.git -prune -o -path ./secrets -prune -o -path ./.env -prune -o -type d -exec chmod go+rx {} + 2>/dev/null || true
find . -path ./.git -prune -o -path ./secrets -prune -o -path ./.env -prune -o -type f -exec chmod go+r {} + 2>/dev/null || true
ln -sf "$APP_DIR/melorin.sh" /usr/local/bin/melorin 2>/dev/null || true

rand() { openssl rand -hex 32; }
fernet() { head -c 32 /dev/urandom | base64 | tr '+/' '-_'; }

set_kv() { # set_kv KEY VALUE  (replace line or append)
  local k="$1" v="$2" file="${ENV_FILE:-.env}"
  if grep -qE "^${k}=" "$file"; then
    local esc="${v//\\/\\\\}"; esc="${esc//&/\\&}"; esc="${esc//|/\\|}"
    sed -i "s|^${k}=.*|${k}=${esc}|" "$file"
  else
    echo "${k}=${v}" >> "$file"
  fi
}

# V-024: the bundled Compose network defaults to 172.28.0.0/16, which can overlap a provider/VPN route on the host. Pick the first
# candidate that overlaps no existing IPv4 route; fall back to the default when python3/ip are unavailable.
pick_subnet() {
  command -v python3 >/dev/null 2>&1 && command -v ip >/dev/null 2>&1 || { printf '172.28.0.0/16'; return 0; }
  ip -4 route show 2>/dev/null | python3 -c '
import ipaddress, sys
used = []
for line in sys.stdin:
    tok = line.split()
    if tok and "/" in tok[0]:
        try:
            used.append(ipaddress.ip_network(tok[0], strict=False))
        except ValueError:
            pass
for cand in ("172.28.0.0/16", "172.29.0.0/16", "172.30.0.0/16", "172.31.0.0/16", "10.213.0.0/16", "10.214.0.0/16"):
    net = ipaddress.ip_network(cand)
    if not any(net.overlaps(u) for u in used):
        print(cand, end="")
        break
else:
    print("172.28.0.0/16", end="")
'
}

# Numeric Telegram ID of the main admin (not the @username). Digits only, 5-15 long; Persian and Arabic-Indic digits are folded.
normalize_tg_id() { # normalize_tg_id VALUE -> prints ASCII digits or nothing
  local v="$1"
  v="$(printf '%s' "$v" | sed 's/۰/0/g;s/۱/1/g;s/۲/2/g;s/۳/3/g;s/۴/4/g;s/۵/5/g;s/۶/6/g;s/۷/7/g;s/۸/8/g;s/۹/9/g;s/٠/0/g;s/١/1/g;s/٢/2/g;s/٣/3/g;s/٤/4/g;s/٥/5/g;s/٦/6/g;s/٧/7/g;s/٨/8/g;s/٩/9/g' | tr -d '[:space:]')"
  [[ "$v" =~ ^[1-9][0-9]{4,14}$ ]] && printf '%s' "$v"
  return 0
}

# Name of the main store: the brand customers see. One line, without the characters Compose's .env syntax would reinterpret
# (\$ interpolation, # comments, quotes, backticks, backslashes), at most 200 bytes (the API limit is 200 characters).
normalize_store_name() { # normalize_store_name VALUE -> prints the cleaned name or nothing
  local v="${1:-}" c
  v="${v//$'\r'/ }"; v="${v//$'\n'/ }"; v="${v//$'\t'/ }"
  for c in '"' "'" '`' '$' '#' '\'; do v="${v//"$c"/}"; done
  printf '%s' "$v" | tr -s ' ' | sed 's/^ //; s/ $//' | cut -b1-200 | { iconv -c -f UTF-8 -t UTF-8 2>/dev/null || cat; }
  return 0
}

if [ ! -f .env ]; then
  # --- numeric Telegram ID of the main admin: where the very important admin alerts are delivered ---
  ADMIN_TG="$(normalize_tg_id "${ADMIN_TELEGRAM_ID:-}")"
  if [ -z "$ADMIN_TG" ] && [ -t 0 ] && [ -z "${SKIP_BOT_PROMPT:-}" ]; then
    read -r -p "Numeric Telegram ID of the main admin (from @userinfobot, Enter to skip): " RAW_TG || RAW_TG=""
    ADMIN_TG="$(normalize_tg_id "$RAW_TG")"
    [ -n "$RAW_TG" ] && [ -z "$ADMIN_TG" ] && echo "That is not a numeric Telegram ID; skipping it (set it later in Admin or with: melorin -> Edit .env)." >&2
  elif [ -n "${ADMIN_TELEGRAM_ID:-}" ] && [ -z "$ADMIN_TG" ]; then
    echo "ADMIN_TELEGRAM_ID is not a numeric Telegram ID; skipping it (set it later in Admin or with: melorin -> Edit .env)." >&2
  fi

  # --- the main store's name: what customers see (not the product name; rename it later in the admin panel) ---
  STORE_NAME="$(normalize_store_name "${MAIN_STORE_NAME:-}")"
  if [ -z "$STORE_NAME" ] && [ -t 0 ] && [ -z "${SKIP_BOT_PROMPT:-}" ]; then
    read -r -p "Name of your store as customers will see it (Enter for the default; changeable later in the admin panel): " RAW_NAME || RAW_NAME=""
    STORE_NAME="$(normalize_store_name "$RAW_NAME")"
  fi

  # --- main Telegram bot token: the only bot configured at install time ---
  BOT="${MAIN_BOT_TOKEN:-}"
  unset MAIN_BOT_TOKEN   # do not leak it into the environment of every child process (docker, compose, ...)
  if [ -z "$BOT" ] && [ -t 0 ] && [ -z "${SKIP_BOT_PROMPT:-}" ]; then
    read -r -s -p "Main Telegram bot token (from @BotFather, Enter to skip): " BOT; echo
  fi
  if [ -n "$BOT" ] && ! [[ "$BOT" =~ ^[0-9]+:[A-Za-z0-9_-]{30,}$ ]]; then
    echo "That does not look like a Telegram bot token; skipping it (add MELORIN_TELEGRAM_TOKEN to .env later)." >&2
    BOT=""
  fi

  # Never expose a half-written production environment to Compose or a retry.
  ENV_FILE=.env.tmp
  export ENV_FILE
  rm -f "$ENV_FILE"
  cp .env.example "$ENV_FILE"
  PGPASS="$(rand)"
  set_kv MELORIN_ENV production
  SUBNET="$(pick_subnet)"
  set_kv MELORIN_SUBNET "$SUBNET"
  set_kv MELORIN_TRUSTED_PROXY_IPS "[\"127.0.0.1\",\"::1\",\"${SUBNET}\"]"
  set_kv POSTGRES_PASSWORD "$PGPASS"
  set_kv MELORIN_DATABASE_URL "postgresql+asyncpg://melorin:${PGPASS}@postgres:5432/melorin"
  set_kv MELORIN_JWT_SECRET "$(rand)"
  set_kv MELORIN_ENCRYPTION_KEY "$(fernet)"
  set_kv MELORIN_BOT_SERVICE_SECRET "$(rand)"
  # Least-privilege runner secrets (docs/16): the main runner can only open sessions in the main store, the reseller runner
  # only in reseller stores (and only it may read the reseller bots list). The shared secret above stays as a fallback.
  set_kv MELORIN_MAIN_BOT_SECRET "$(rand)"
  set_kv MELORIN_RESELLER_BOT_SECRET "$(rand)"
  set_kv MELORIN_METRICS_TOKEN "$(rand)"
  set_kv MELORIN_HEALTH_TOKEN "$(rand)"
  set_kv MELORIN_BOOTSTRAP_ADMIN_EMAIL "$ADMIN_EMAIL"
  set_kv MELORIN_BOOTSTRAP_ADMIN_PASSWORD "$(openssl rand -base64 24 | tr -d '/+=')"
  # RFC 6238 secrets must be RFC 4648 base32, not hexadecimal text.
  # 20 random bytes = 160 bits = exactly 32 base32 characters (no padding, no filler).
  BOOTSTRAP_TOTP="$(head -c 20 /dev/urandom | base32 | tr -d '=\n')"
  set_kv MELORIN_BOOTSTRAP_ADMIN_TOTP_SECRET "$BOOTSTRAP_TOTP"
  # Not a secret: kept in .env so a repair run of the installer re-links it. Empty = the admin sets it later in the panel.
  set_kv MELORIN_BOOTSTRAP_ADMIN_TELEGRAM_ID "$ADMIN_TG"
  # Not a secret. Only the FIRST bootstrap reads it (an existing main store is never renamed); empty = the neutral default.
  set_kv MELORIN_BOOTSTRAP_MAIN_STORE_NAME "$STORE_NAME"
  set_kv MELORIN_DOMAIN "$DOMAIN"
  set_kv MELORIN_ADMIN_DOMAIN "$ADMIN_DOMAIN"
  set_kv MELORIN_STORE_WEB_URL "https://${DOMAIN}"
  set_kv MELORIN_PUBLIC_API_URL "https://${DOMAIN}"
  set_kv MELORIN_CORS_ORIGINS "[\"https://${DOMAIN}\",\"https://${ADMIN_DOMAIN}\"]"
  set_kv MELORIN_SEED_DEMO_DATA false
  set_kv MELORIN_ALLOW_MOCK_PROVIDERS false
  if [ -n "$BOT" ]; then
    set_kv MELORIN_TELEGRAM_TOKEN "$BOT"
    set_kv MELORIN_MAIN_BOT_TOKEN "$BOT"
    # Alertmanager receiver (T05): without ALERT_TELEGRAM_CHAT_ID the alertmanager container starts with NO receiver and every
    # Prometheus alert is silently dropped. The main bot + the admin's numeric ID are already known here, so wire them up.
    if [ -n "$ADMIN_TG" ]; then
      set_kv ALERT_TELEGRAM_BOT_TOKEN "$BOT"
      set_kv ALERT_TELEGRAM_CHAT_ID "$ADMIN_TG"
    fi
    # Soft check only (Telegram may be unreachable from some networks).
    # The URL carries the token: hand it to curl on stdin (-K -), never as an argument that `ps` shows.
    if printf 'url = "https://api.telegram.org/bot%s/getMe"\n' "$BOT" | curl -fsS -m 10 -K - >/dev/null 2>&1; then
      echo ">> main bot token verified with Telegram."
    else
      echo ">> could not verify the bot token with Telegram (network or wrong token); continuing." >&2
    fi
  else
    echo ">> no bot token set: the main bot stays idle (disabled) until MELORIN_TELEGRAM_TOKEN is added to .env."
  fi
  unset BOT
  mv -f "$ENV_FILE" .env
  unset ENV_FILE
  chmod 600 .env
fi
# The one-time admin password is deleted from .env once the admin exists. Persist it (mode 600) NOW, before anything can fail or
# the connection can drop; the final summary and post_install.sh repeat it, but this copy is the one that cannot be lost.
save_credentials() { # save_credentials PASSWORD TOTP
  local f="${CRED_FILE:-/root/melorin-credentials.txt}"
  ( umask 077
    {
      echo "# Melorin first-login credentials (created $(date -u +%FT%TZ)). Change the password, add the TOTP seed to an authenticator, then DELETE this file."
      echo "admin_url=https://${ADMIN_DOMAIN}"
      echo "admin_email=${ADMIN_EMAIL}"
      if [ -n "${1:-}" ]; then echo "password=${1}"; fi
      if [ -n "${2:-}" ]; then echo "totp_seed=${2}"; fi
    } > "$f" )
  chmod 600 "$f"
  echo ">> first-login credentials saved to $f (mode 600): delete it after the first login"
}
BOOTSTRAP_PASSWORD="$(sed -n 's/^MELORIN_BOOTSTRAP_ADMIN_PASSWORD=//p' .env | tail -n1)"
BOOTSTRAP_TOTP="$(sed -n 's/^MELORIN_BOOTSTRAP_ADMIN_TOTP_SECRET=//p' .env | tail -n1)"
if [ -n "${BOOTSTRAP_PASSWORD}${BOOTSTRAP_TOTP}" ]; then save_credentials "$BOOTSTRAP_PASSWORD" "$BOOTSTRAP_TOTP"; fi

# --- Local encrypted backups (S3 / SMTP are optional and enabled later in Admin) ---
# The worker only receives the PUBLIC age recipient. The private identity stays on the host in secrets/backup/.
mkdir -p secrets/backup
if [ ! -s secrets/backup/recipients.txt ]; then
  command -v age-keygen >/dev/null 2>&1 || apt_install age || fail "Could not install the 'age' package (backup encryption)."
  age-keygen -o secrets/backup/age-identity.txt >/dev/null 2>&1 || fail "age-keygen failed; backups cannot be encrypted without a key."
  chmod 600 secrets/backup/age-identity.txt
  age-keygen -y secrets/backup/age-identity.txt > secrets/backup/recipients.txt
  chmod 644 secrets/backup/recipients.txt
  NEW_BACKUP_KEY=1
fi
chmod 755 secrets/backup
set_kv MELORIN_BACKUP_RECIPIENT_FILE /run/melorin-backup/recipients.txt

# The PRIVATE key that signs every bundle (design D10): without it a bundle forged with the public recipient above would decrypt and
# restore like a real one. Kept apart from recipients.txt; only the 'backup' container (which creates bundles) ever sees it.
if [ ! -s secrets/backup/signing-key.pem ]; then
  openssl genpkey -algorithm ed25519 -out secrets/backup/signing-key.pem 2>/dev/null || fail "openssl genpkey failed; backups cannot be signed without a key."
  NEW_BACKUP_KEY=1
fi
chmod 600 secrets/backup/signing-key.pem
# The matching PUBLIC verify key goes on the host identity file as a comment line (age ignores '#' lines): a restore reads it from
# there automatically. Skipped when the identity is not on this host (a careful operator moves it off); `melorin backup key` then
# prints the same line for the operator's own copy.
if [ -s secrets/backup/age-identity.txt ] && ! grep -q '^# melorin-backup-verify-key:' secrets/backup/age-identity.txt; then
  VERIFY_KEY="$(openssl pkey -in secrets/backup/signing-key.pem -pubout -outform DER 2>/dev/null | tail -c 32 | base64 -w0)"
  [ -n "$VERIFY_KEY" ] || fail "could not derive the backup verify key from the signing key."
  printf '# melorin-backup-verify-key: %s\n' "$VERIFY_KEY" >> secrets/backup/age-identity.txt
fi
set_kv MELORIN_BACKUP_SIGNING_KEY_FILE /run/melorin-backup/signing-key.pem

# Optional bootstrap value for operators who already have an off-site target.
# It is intentionally not required: S3/rclone can be configured later in Admin.
if [ -n "${BACKUP_OFFSITE_URI:-}" ]; then
  set_kv MELORIN_BACKUP_OFFSITE_URI "$BACKUP_OFFSITE_URI"
fi

# Prometheus reads a file secret, not the .env value. The prom/prometheus image runs as "nobody" (65534), so the file must belong to
# that user (mode 0600 stays): a root-only file made the scrape target fail with "unable to read authorization credentials".
# The content is written IN PLACE (same inode) because the file is bind-mounted into the container; ``mv`` would leave Prometheus
# looking at the old file after a token rotation.
mkdir -p secrets
tmp_metrics="$(mktemp secrets/.metrics-token.XXXXXX)"
printf '%s\n' "$(sed -n 's/^MELORIN_METRICS_TOKEN=//p' .env)" > "$tmp_metrics"
chmod 600 "$tmp_metrics"
if [ ! -e secrets/metrics-token ]; then : > secrets/metrics-token; fi
cat "$tmp_metrics" > secrets/metrics-token && rm -f "$tmp_metrics"
chmod 600 secrets/metrics-token
chown 65534:65534 secrets/metrics-token 2>/dev/null || echo ">> warning: could not chown secrets/metrics-token to 65534 (run as root)"

if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
  ufw allow 80/tcp >/dev/null && ufw allow 443/tcp >/dev/null && echo ">> ufw: opened 80/tcp and 443/tcp"
fi

# Build the images. A flaky registry/network is retried; anything else stops with the most likely cause and the fix.
build_images() {
  local out n rc=1
  out="$(mktemp)"
  for n in 1 2 3; do
    # tee: the build streams to the screen/log live (it takes minutes) and is kept for the failure analysis
    if compose build 2>&1 | tee "$out"; then rc=0; break; fi
    if [ "$n" -lt 3 ] && transient_failure "$out"; then
      echo "!! network hiccup while building (attempt $n/3); trying again in $((n * 15))s" >&2; sleep $((n * 15))
    else
      break
    fi
  done
  if [ "$rc" -ne 0 ]; then docker_failure_hint "$out" || echo "!! The image build failed (last lines above)." >&2; rm -f "$out"; return 1; fi
  rm -f "$out"
}
build_images || exit 1
compose run -T --rm api alembic upgrade head
compose up -d
# Migrations do not create the first operator account. Bootstrap is explicit,
# idempotent, and runs only after the database and application image exist.
# The one-time password is deleted from .env after the first success, so a repair re-run of an installed server has nothing to
# bootstrap (it used to die here with "...PASSWORD are required").
if grep -q '^MELORIN_BOOTSTRAP_ADMIN_PASSWORD=' .env; then
  compose run -T --rm api python -m melorin.cli bootstrap
else
  echo ">> first admin already exists (no bootstrap password left in .env): skipping bootstrap"
fi
# The one-time bootstrap TOTP is persisted encrypted in the database; do not
# leave the raw seed in the long-lived environment file.
if grep -q '^MELORIN_BOOTSTRAP_ADMIN_PASSWORD=' .env; then
  sed -i '/^MELORIN_BOOTSTRAP_ADMIN_PASSWORD=/d' .env
  chmod 600 .env
fi
if grep -q '^MELORIN_BOOTSTRAP_ADMIN_TOTP_SECRET=' .env; then
  BOOTSTRAP_TOTP="$(sed -n 's/^MELORIN_BOOTSTRAP_ADMIN_TOTP_SECRET=//p' .env)"
  sed -i '/^MELORIN_BOOTSTRAP_ADMIN_TOTP_SECRET=/d' .env
  chmod 600 .env
fi
bash scripts/install_ops_watch.sh "$APP_DIR" || echo ">> could not install the automatic change recorder (see scripts/install_ops_watch.sh)" >&2
# Host basics (swap, firewall, fail2ban), a saved copy of the one-time credentials and a verification report. Never fatal.
# Opt out with POST_INSTALL=0.
if [ "${POST_INSTALL:-1}" != "0" ]; then
  APP_DIR="$APP_DIR" BOOTSTRAP_PASSWORD="${BOOTSTRAP_PASSWORD:-}" BOOTSTRAP_TOTP="${BOOTSTRAP_TOTP:-}" \
    bash scripts/post_install.sh || echo ">> post-install step failed (non-fatal); run: bash scripts/post_install.sh" >&2
fi

echo
echo "Done."
echo "  Store : https://${DOMAIN}"
echo "  Admin : https://${ADMIN_DOMAIN}   (login: ${ADMIN_EMAIL})"
ADMIN_TG_DONE="$(sed -n 's/^MELORIN_BOOTSTRAP_ADMIN_TELEGRAM_ID=//p' .env | head -1)"
if [ -n "$ADMIN_TG_DONE" ]; then
  echo "  Alerts: Telegram ID ${ADMIN_TG_DONE} receives the very important admin alerts (the rest go to the Telegram group). Open the main bot once and press Start, otherwise Telegram cannot deliver them."
else
  echo "  Alerts: no admin Telegram ID set, so admin alerts stay in the panel only. Add it in Admin -> Manual tasks, or: melorin -> Edit .env."
fi
if [ -n "${BOOTSTRAP_PASSWORD:-}" ]; then
  echo "  Admin password (save now, then it is removed from .env): ${BOOTSTRAP_PASSWORD}"
fi
if [ -n "${BOOTSTRAP_TOTP:-}" ]; then
  echo "  Admin TOTP secret (save once in an authenticator): ${BOOTSTRAP_TOTP}"
fi
echo "  DNS   : both domains must point to this server (certificates are issued automatically on first visit)."
echo "          Reseller store domains: the reseller points an A record at this server; the bundled Caddy then issues the certificate on first visit (only for domains registered in Core)."
if [ "$EXTERNAL_PROXY" = "true" ]; then
  echo "  Proxy : external mode; route the host proxy to 127.0.0.1:18080 (store) and 127.0.0.1:18081 (admin)."
  echo "          Route /api/* and /health/* to 127.0.0.1:18000."
  echo "          Reseller domains: send them to 127.0.0.1:18080 as well (same as the store) and, if your proxy issues certificates on demand,"
  echo "          gate them with GET 127.0.0.1:18000/api/v1/tls/ask?domain=<host> (200 = registered reseller domain, 404 = refuse)."
fi
echo "  SMTP / S3: not required. Enable them later in Admin -> Settings -> Integrations."
echo "  Backups: encrypted, daily 02:00 UTC, stored locally in the api_storage volume (/app/var/backups)."
if [ -z "${BACKUP_OFFSITE_URI:-}" ] && ! grep -q '^MELORIN_BACKUP_OFFSITE_URI=.\+' .env 2>/dev/null; then
  echo "  !! No OFF-SITE backup target is configured: backups live on this same disk, so losing this server loses them too (audit V-027)."
  echo "     Set BACKUP_OFFSITE_URI (an rclone remote, e.g. s3:bucket/melorin) and re-run, or add MELORIN_BACKUP_OFFSITE_URI to .env."
fi
if ! grep -Eq '^ALERT_TELEGRAM_CHAT_ID=.+' .env 2>/dev/null && ! grep -Eq '^ALERT_SMTP_HOST=.+' .env 2>/dev/null; then
  echo "  !! No ALERT RECEIVER is configured: alerts (API down, backup stale, ...) and the host watchdog have nobody to notify (audit V-006)."
  echo "     Set ALERT_TELEGRAM_BOT_TOKEN + ALERT_TELEGRAM_CHAT_ID (or ALERT_SMTP_HOST/ALERT_SMTP_FROM/ALERT_EMAIL_TO) in .env and restart alertmanager."
fi
echo "  Server log: changes made on this server are recorded automatically in ${APP_DIR}/var/ops-log.md (add reasons with scripts/ops_log.sh)."
echo "  Reseller bots: the reseller runner always starts; it stays idle until a reseller registers a bot token in Core."
if [ "${NEW_BACKUP_KEY:-0}" = 1 ]; then
  echo "  !! Copy ${APP_DIR}/secrets/backup/age-identity.txt to a safe place OFF this server."
  echo "     Without it the encrypted backups cannot be restored."
fi
