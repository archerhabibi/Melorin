#!/usr/bin/env bash
# shellcheck shell=bash
# The transfer file ("kit") that carries an installation to a new server, and `melorin export` which makes it.
#
# One file = the newest backup, the key that opens it, and the settings an operator typed into .env (bot token, alerts, ...), sealed with
# a transfer code that is shown once. Layout inside the seal (flat tar): melorin-<UTC>.mbk.age, age-identity.txt, settings.env, kit.info.
# File format: line 1 "MELORIN-KIT-1", line 2 the HMAC-SHA256 of the rest, then the openssl (AES-256-CBC, PBKDF2) encrypted tar.
#
# Sourced by melorin.sh after lib/backup_cli.sh (bk_path, bk_identity, bk_backup_now, bk_download, bk_is_tty, bk_ssh_addr).
# compose, env_get, env_set, installed, info, ok, warn, err, APP_DIR and confirm are melorin.sh's.

BK_KIT_MAGIC="MELORIN-KIT-1"
# Settings that belong to the OPERATOR and therefore move. Everything that belongs to a SERVER (database and redis passwords, internal
# secrets, domains and URLs, image tags) stays behind: the new server has its own, and the restore handles keys and domains itself.
BK_PORTABLE_KEYS=(
  MELORIN_TELEGRAM_TOKEN MELORIN_MAIN_BOT_TOKEN MELORIN_TELEGRAM_RESELLER_TOKEN MELORIN_RESELLER_BOTS_JSON MELORIN_STORE_SLUG
  MELORIN_GOOGLE_CLIENT_ID MELORIN_TELEGRAM_WEB_LOGIN_TTL_SECONDS MELORIN_TELEGRAM_WEB_LOGIN_NUMBER_MATCH
  MELORIN_BOOTSTRAP_ADMIN_EMAIL MELORIN_BOOTSTRAP_ADMIN_TELEGRAM_ID MELORIN_BOOTSTRAP_MAIN_STORE_NAME
  MELORIN_BACKUP_OFFSITE_URI MELORIN_BACKUP_RETENTION_DAYS MELORIN_BACKUP_S3_ALLOW_PRIVATE_ENDPOINT
  ALERT_TELEGRAM_BOT_TOKEN ALERT_TELEGRAM_CHAT_ID ALERT_SMTP_HOST ALERT_SMTP_FROM ALERT_SMTP_USER ALERT_SMTP_PASSWORD ALERT_EMAIL_TO
  MELORIN_RECEIPT_OCR_ENGINE MELORIN_RECEIPT_OCR_API_KEY MELORIN_RECEIPT_OCR_BASE_URL MELORIN_RECEIPT_OCR_MODEL MELORIN_RECEIPT_OCR_DAILY_CAP
  MELORIN_RESELLER_AUTO_APPROVE MELORIN_RESELLER_AUTO_APPROVE_DEBT_LIMIT MELORIN_RESELLER_AUTO_APPROVE_MIN_ACCOUNT_DAYS
  MELORIN_RESELLER_RECHECK MELORIN_RESELLER_RECHECK_HOURS MELORIN_RESELLER_RECHECK_FAIL_LIMIT MELORIN_RESELLER_RECHECK_SUSPEND
)

bk_settings_export() { # bk_settings_export ENV_FILE -> KEY=value lines of the portable settings that have a value
  local k v
  for k in "${BK_PORTABLE_KEYS[@]}"; do
    v="$(sed -n "s/^$k=//p" "$1" | tail -n1)"
    [ -z "$v" ] || printf '%s=%s\n' "$k" "$v"
  done
}

bk_settings_get() { [ -f "$1" ] && sed -n "s/^$2=//p" "$1" | tail -n1; } # bk_settings_get FILE KEY

# Writes the settings of the old server into this server's .env. The file came from another machine: only the known keys, only one-line
# values. BK_APPLIED is the number of values that changed something.
bk_settings_apply() { # bk_settings_apply FILE
  local line k v known
  BK_APPLIED=0
  [ -f "$1" ] || return 0
  while IFS= read -r line || [ -n "$line" ]; do
    k="${line%%=*}"; v="${line#*=}"; known=0
    for known in "${BK_PORTABLE_KEYS[@]}" ""; do [ "$known" != "$k" ] || break; done
    [ -n "$known" ] && [ "$line" != "$k" ] && [ -n "$v" ] || continue
    [[ "$v" != *$'\r'* ]] && [ "${#v}" -le 4096 ] || { warn "Setting $k was not copied (unexpected value)."; continue; }
    [ "$(env_get "$k")" != "$v" ] || continue
    env_set "$k" "$v" && BK_APPLIED=$((BK_APPLIED + 1))
  done <"$1"
}

# ---------------------------------------------------------------- sealing
bk_kit_code() { # a new transfer code: 20 characters without look-alikes (no 0/o, 1/i/l), about 99 bits
  LC_ALL=C tr -dc 'abcdefghjkmnpqrstuvwxyz23456789' </dev/urandom 2>/dev/null | head -c 20 | sed 's/..../&-/g; s/-$//'
}
bk_kit_norm() { printf '%s' "$1" | tr '[:upper:]' '[:lower:]' | tr -d '[:space:]-'; } # what the operator typed -> the passphrase
bk_kit_mac() { # bk_kit_mac FILE (passphrase in $MELORIN_KIT_PASS, never on a command line)
  python3 -I - "$1" <<'PY'
import hashlib, hmac, os, sys
key = hashlib.pbkdf2_hmac("sha256", os.environ["MELORIN_KIT_PASS"].encode(), b"melorin-kit-mac-v1", 600000)
mac = hmac.new(key, digestmod="sha256")
with open(sys.argv[1], "rb") as fh:
    for block in iter(lambda: fh.read(1 << 20), b""):
        mac.update(block)
print(mac.hexdigest())
PY
}
bk_openssl() { openssl enc -aes-256-cbc -salt -pbkdf2 -iter 600000 -md sha256 -pass env:MELORIN_KIT_PASS "$@"; }

bk_kit_seal() { # bk_kit_seal DIR OUT CODE
  local dir="$1" out="$2" tmp="$2.part" mac rc=0
  local -x MELORIN_KIT_PASS
  MELORIN_KIT_PASS="$(bk_kit_norm "$3")"
  ( umask 077
    set -o pipefail
    tar -C "$dir" -cf - . | bk_openssl -out "$tmp.enc" \
      && mac="$(bk_kit_mac "$tmp.enc")" && [ "${#mac}" = 64 ] \
      && { printf '%s\n%s\n' "$BK_KIT_MAGIC" "$mac"; cat "$tmp.enc"; } >"$tmp" \
      && mv "$tmp" "$out" ) || rc=1
  rm -f "$tmp" "$tmp.enc"
  return "$rc"
}

bk_is_kit() { [ -f "$1" ] && [ "$(head -c ${#BK_KIT_MAGIC} "$1" 2>/dev/null)" = "$BK_KIT_MAGIC" ]; }

bk_kit_open() { # bk_kit_open FILE DIR CODE -> 2: wrong code or damaged file
  local file="$1" dir="$2" want got names entry rc=0
  local -x MELORIN_KIT_PASS
  MELORIN_KIT_PASS="$(bk_kit_norm "$3")"
  bk_is_kit "$file" || { err "Not a Melorin transfer file: $file"; return 1; }
  want="$(sed -n '2{p;q}' "$file")"
  ( umask 077; tail -n +3 "$file" >"$dir/.sealed" ) || return 1
  got="$(bk_kit_mac "$dir/.sealed")" || { rm -f "$dir/.sealed"; return 1; }
  if [ "$got" != "$want" ]; then rm -f "$dir/.sealed"; return 2; fi
  ( umask 077; bk_openssl -d -in "$dir/.sealed" -out "$dir/.tar" 2>/dev/null ) || rc=2
  rm -f "$dir/.sealed"
  [ "$rc" = 0 ] || { rm -f "$dir/.tar"; return 2; }
  # nothing but the four expected plain files may come out of it (no paths, links or directories)
  names="$(tar -tvf "$dir/.tar")" || { rm -f "$dir/.tar"; return 1; }
  while IFS= read -r entry; do
    [[ "$entry" == d*" ./" ]] && continue
    [[ "$entry" == -*" ./"* ]] && [[ "${entry##* ./}" =~ ^(melorin-[0-9]{8}T[0-9]{6}Z(-[0-9]+)?\.mbk\.age|age-identity\.txt|settings\.env|kit\.info)$ ]] \
      || { err "The transfer file holds something unexpected; it was not unpacked."; rm -f "$dir/.tar"; return 1; }
  done <<<"$names"
  tar -C "$dir" --no-same-owner --no-same-permissions -xf "$dir/.tar" || rc=1
  rm -f "$dir/.tar"
  return "$rc"
}

# ---------------------------------------------------------------- melorin export (on the OLD server)
usage_export() {
  cat <<'HELP'
melorin export [--stop|--keep-running] [--identity FILE] [--out FILE]
  Makes ONE encrypted transfer file for moving to a new server: a fresh backup, its key and your settings (bot token, alerts...).
  Shows the transfer code the new server asks for. Then, on the new server:  melorin move /root/THAT-FILE.kit
  --stop           final move: stop this server's store, panel and bots first, so nothing is written after the backup
  --keep-running   rehearsal: leave everything running
  Unattended: the code can be given in MELORIN_KIT_CODE.
HELP
}

do_export() {
  local stop="" idf="" out="" log name code tmp rc=0 host port
  while [ $# -gt 0 ]; do
    case "$1" in
      --stop) stop=1 ;;
      --keep-running) stop=0 ;;
      --identity) shift; idf="${1:-}" ;;
      --out) shift; out="$(bk_path "${1:-}")" ;;
      -h|--help|help) usage_export; return 0 ;;
      *) err "unknown option: $1"; usage_export >&2; return 2 ;;
    esac
    shift
  done
  installed || { err "Not installed yet: there is nothing to export."; return 1; }
  command -v python3 >/dev/null 2>&1 || { err "python3 is needed (apt-get install python3)."; return 1; }
  idf="$(bk_identity "$idf")" || return 1
  if [ -z "$stop" ]; then
    if [ "${NONINTERACTIVE:-0}" = 1 ]; then stop=0
    else
      echo "Is this the FINAL move? 'y' stops this server's store, panel and bots first, so that nothing is written after the backup."
      echo "Just Enter is a rehearsal: this server keeps running."
      if confirm "Stop this server now?" n; then stop=1; else stop=0; fi
      [ "${UI_CANCELLED:-0}" != 1 ] || return 0
    fi
  fi
  if [ "$stop" = 1 ]; then
    info "Stopping the bots, background jobs and panel..."
    compose stop telegram_main telegram_reseller worker backup api >/dev/null 2>&1 || { err "Could not stop the services; nothing was exported."; return 1; }
  fi
  info "Making a fresh backup..."
  log="$(bk_backup_now manual move 2>&1)" || rc=$?
  name="$(printf '%s\n' "$log" | sed -n 's/.*backup succeeded: \(melorin-[0-9TZ-]*\.mbk\.age\).*/\1/p' | head -n1)"
  if { [ "$rc" != 0 ] && [ "$rc" != 3 ]; } || [ -z "$name" ]; then
    printf '%s\n' "$log" | tail -n 12 >&2; err "The backup failed; nothing was exported."; bk_export_restart_hint "$stop"; return 1
  fi
  [ -n "$out" ] || out="${BK_EXPORT_DIR:-/root}/melorin-transfer-$(date -u +%Y%m%dT%H%M%SZ).kit"
  tmp="$(mktemp -d)" || return 1
  code="${MELORIN_KIT_CODE:-$(bk_kit_code)}"
  if bk_download "$name" "$tmp" >/dev/null && [ -f "$tmp/$name" ] \
     && rm -f "$tmp/$name.sha256" "$tmp/$name.meta.json" \
     && ( umask 077; cp "$idf" "$tmp/age-identity.txt" && bk_settings_export "$APP_DIR/.env" >"$tmp/settings.env" \
          && printf 'format=1\nversion=%s\ndomain=%s\nadmin_domain=%s\n' "$(ver_current 2>/dev/null)" "$(env_get MELORIN_DOMAIN)" "$(env_get MELORIN_ADMIN_DOMAIN)" >"$tmp/kit.info" ) \
     && bk_kit_seal "$tmp" "$out" "$code"; then rc=0; else rc=1; fi
  rm -rf "$tmp"
  [ "$rc" = 0 ] || { err "Could not build the transfer file."; bk_export_restart_hint "$stop"; return 1; }
  read -r host port <<<"$(bk_ssh_addr)"
  [[ "$host" != *:* ]] || host="[$host]"
  echo
  ok "Transfer file ready: $out"
  echo
  printf '    TRANSFER CODE:   %s%s%s\n' "${CB:-}" "$code" "${C0:-}"
  echo "    Write it down now: it is shown only once, and the file cannot be opened without it."
  echo
  echo "Now, on the NEW server:"
  echo "  1) Copy the file there:"
  echo "       scp $([ "$port" = 22 ] || printf -- '-P %s ' "$port")root@$host:$out /root/"
  echo "  2) Move in (it installs Melorin first when it is not there yet):"
  echo "       bash <(curl -fsSL https://github.com/archerhabibi/Melorin/releases/latest/download/get.sh) move /root/$(basename "$out")"
  echo
  echo "Delete the file on both servers once the new one works: rm $out"
  bk_export_restart_hint "$stop"
}

bk_export_restart_hint() {
  [ "$1" = 1 ] || return 0
  echo
  warn "This server is stopped now. To bring it back: cd $APP_DIR && docker compose start api worker backup telegram_main telegram_reseller"
}
