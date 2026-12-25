#!/usr/bin/env bash
# shellcheck disable=SC2034  # UI_CANCELLED is read by ui_result in lib/ui.sh
# shellcheck shell=bash
# Which domains a restore leaves the system on.
#
# A backup remembers the store and admin domain of the server it was made on. Restored on a server that uses other ones, the system either
# KEEPS this server's (the default: they already point here, so TLS works at once) or takes the BACKUP's. The backup's are offered only
# when they point at this server too: a record that does not is refused by the certificate request and burns Let's Encrypt's limit of
# 5 certificates a week (the reason melorin.sh checks DNS before it accepts a domain).
#
# Sourced by melorin.sh after lib/common.sh (server_ip, domain_ip) and lib/backup_cli.sh (bk_json_get). env_get, env_set and set_cors are
# melorin.sh's. The engine does the comparing and the writing of the value (`melorin.backup restore plan|apply --domain keep|backup`); this
# file is what the operator sees and decides, and what has to follow in .env when a domain changes.

BK_DOMAIN=keep   # the decision of bk_domain_plan: keep | backup

# bk_mark good|bad: a check mark where the terminal speaks UTF-8, plain words where it may not
bk_mark() {
  case "${LC_ALL:-${LC_CTYPE:-${LANG:-}}}" in
    *[Uu][Tt][Ff]-8*|*[Uu][Tt][Ff]8*) if [ "$1" = good ]; then printf '✓'; else printf '✗'; fi ;;
    *) if [ "$1" = good ]; then printf 'ok'; else printf 'NO'; fi ;;
  esac
}

# bk_dns_here SERVER_IP DOMAIN: does DOMAIN point at this server? Prints: ok | none | unknown | other IP
bk_dns_here() {
  local dip
  [ -n "$1" ] || { printf 'unknown'; return 0; }   # this server's own address could not be found: nothing can be compared
  dip="$(domain_ip "$2")"
  if [ -z "$dip" ]; then printf 'none'
  elif [ "$dip" = "$1" ]; then printf 'ok'
  else printf 'other %s' "$dip"; fi
}

# bk_dns_text SERVER_IP STATE [IP]: the state of bk_dns_here in words
bk_dns_text() {
  local sip="$1"; shift
  case "$1" in
    ok) printf '%s points to this server' "$(bk_mark good)" ;;
    none) printf '%s does not resolve' "$(bk_mark bad)" ;;
    unknown) printf '? could not check (this server'"'"'s address is unknown)' ;;
    other) printf '%s points to %s (this server is %s)' "$(bk_mark bad)" "$2" "$sip" ;;
  esac
}

# bk_domain_plan PLAN WANT SKIP_DNS INTERACTIVE
#   PLAN         the engine's plan (json, as bk_json_get reads it)
#   WANT         --domain as given: keep | backup, or "" when it was not given
#   SKIP_DNS     1 = do not insist that the backup's domains point here (a CDN or proxy sits in front)
#   INTERACTIVE  1 = a person is there to be asked
# Prints the domain part of the restore summary and sets BK_DOMAIN (what the engine is then asked to apply). Returns 1 only to refuse an
# explicit `--domain backup` that cannot work; nothing has been changed at that point.
bk_domain_plan() {
  local plan="$1" want="$2" skip="$3" interactive="$4" action sip key name b s st sst can=1 ans
  local -a wb=() ws=()
  BK_DOMAIN="${want:-keep}"
  action="$(printf '%s' "$plan" | bk_json_get domain_action)"
  case "$action" in
    same) echo "  Domains       the same as this server's"; return 0 ;;
    keep|backup) ;;
    *)   # the backup records none (an older one) or this server has none: nothing to compare, so nothing to ask
      [ "$want" != backup ] || warn "--domain backup: there is nothing to compare (the backup records no domain, or this server has none); .env keeps its domains"
      return 0 ;;
  esac
  sip="$(server_ip)" || sip=""
  echo "  Domains       the backup comes from a server with other domains:"
  for key in domain admin_domain; do
    b="$(printf '%s' "$plan" | bk_json_get "backup_$key")"; s="$(printf '%s' "$plan" | bk_json_get "server_$key")"
    { [ -n "$b" ] && [ -n "$s" ] && [ "$b" != "$s" ]; } || continue   # only the name that differs is shown, and only it would change
    name='store'; [ "$key" = admin_domain ] && name='admin'
    st="$(bk_dns_here "$sip" "$b")"; sst="$(bk_dns_here "$sip" "$s")"
    # shellcheck disable=SC2086  # a state is one word, or "other IP": it is meant to split
    printf '                %-6s this server  %-28s %s\n' "$name" "$s" "$(bk_dns_text "$sip" $sst)"
    # shellcheck disable=SC2086
    printf '                %-6s the backup   %-28s %s\n' "" "$b" "$(bk_dns_text "$sip" $st)"
    wb+=("$b"); ws+=("$s")
    [ "$st" = ok ] || can=0
  done
  [ "$skip" = 1 ] && can=1
  if [ -n "$want" ]; then
    if [ "$want" = backup ] && [ "$can" = 0 ]; then
      err "--domain backup: the backup's domains are not shown to point at this server (see above), so a certificate may not be issued for them."
      err "  Move the DNS records here first, or add --skip-dns-check when a CDN or proxy sits in front of them. Nothing was changed."
      return 1
    fi
  elif [ "$interactive" = 1 ] && [ "$can" = 1 ]; then
    echo "  Which domains should the system use after the restore?"
    echo "    1) this server's: ${ws[*]}   (default)"
    echo "    2) the backup's:  ${wb[*]}"
    local arc=0
    bk_ask "  Select [1]: " ans || arc=$?
    [ "$arc" -le 128 ] || { info "Cancelled; nothing changed."; return 1; }
    [ "$arc" = 0 ] || { ans=""; UI_CANCELLED=0; }   # no more input: the default stands
    case "$ans" in 2|backup) BK_DOMAIN=backup ;; esac
  elif [ "$can" = 0 ]; then
    echo "  The backup's domains are not shown to point at this server (yet), so this server's stay. Once the DNS records point here, change them with:"
    echo "    melorin  ->  Settings  ->  Store domain / Admin domain      (or restore again with --domain backup)"
  fi
  if [ "$BK_DOMAIN" = backup ]; then echo "  Domains       after the restore: the backup's (${wb[*]})"
  else echo "  Domains       after the restore: this server's (${ws[*]})"; fi
  return 0
}

# bk_domain_after ENGINE_OUTPUT: what has to follow in .env when the engine wrote a domain. The same settings the domain menu of melorin.sh
# derives from it (Edit .env): the store's own URLs, and the CORS list, which is built from both domains.
bk_domain_after() {
  local d
  if grep -q '^ENV MELORIN_DOMAIN=' <<<"$1"; then
    d="$(env_get MELORIN_DOMAIN)"
    env_set MELORIN_STORE_WEB_URL "https://$d" && env_set MELORIN_PUBLIC_API_URL "https://$d" || return 1
  fi
  if grep -qE '^ENV MELORIN_(ADMIN_)?DOMAIN=' <<<"$1"; then
    set_cors || return 1
    info "Updated the store URLs and the allowed origins (CORS) in .env to match the domains"
  fi
  return 0
}
