#!/usr/bin/env bash
# shellcheck shell=bash
# `melorin domain set`: change the store and/or admin domain without the menu.
#
# The menu (Edit .env -> Store domain / Admin domain) and this command write the same things through write_domain: the domain itself, for
# the store the URLs that follow from it, and the CORS list that is built from both. Unlike the menu this command checks DNS BEFORE it
# writes anything (a record that does not point here makes Caddy's certificate request fail, and a failed request burns one of Let's
# Encrypt's 5 certificates a week), so a refusal leaves .env as it was.
#
# Sourced by melorin.sh after lib/common.sh (norm_domain, valid_domain) and lib/backup_pause.sh (bk_up_all, bk_locked). env_get, env_set,
# set_cors, check_dns, confirm, apply_env, installed, info, ok, warn, err, NONINTERACTIVE and OPT_SKIP_DNS are melorin.sh's.

write_domain() { # write_domain store|admin DOMAIN
  local was=""
  case "$1" in
    store) was="$(env_get MELORIN_DOMAIN)"
      env_set MELORIN_DOMAIN "$2" && env_set MELORIN_STORE_WEB_URL "https://$2" && env_set MELORIN_PUBLIC_API_URL "https://$2" || return 1 ;;
    admin) env_set MELORIN_ADMIN_DOMAIN "$2" || return 1 ;;
    *) return 2 ;;
  esac
  set_cors || return 1
  # PasarGuard panels were given the old public API address when live events were connected; nothing re-writes it by itself
  [ -z "$was" ] || [ "$was" = "$2" ] \
    || info "New store address: reconnect the live events of each PasarGuard panel that uses them (admin panel -> the panel -> live events -> rotate secret), and update whatever knows the old address (payment gateway, Google / Telegram login)."
}

usage_domain() {
  cat <<'HELP'
melorin domain show
melorin domain set [--store DOMAIN] [--admin DOMAIN] [--skip-dns-check] [--yes] [--no-apply]
  Change the store and/or the admin domain (the menu does the same: melorin -> 3) Edit .env).
  DNS is checked first; a domain that does not point at this server is refused (a wrong record burns Let's Encrypt's limit of
  5 certificates a week). --skip-dns-check waives that when a CDN or proxy sits in front of the domain.
  The change takes effect when the services are recreated: asked on a terminal, at once with --yes, never with --no-apply (then: melorin restart).
HELP
}

do_domain() {
  installed || { err "Not installed yet."; return 1; }
  local sub="${1:-}"; [ $# -gt 0 ] && shift
  case "$sub" in
    show) echo "  store: $(env_get MELORIN_DOMAIN)"; echo "  admin: $(env_get MELORIN_ADMIN_DOMAIN)"; return 0 ;;
    set) ;;
    ""|-h|--help|help) usage_domain; return 0 ;;
    *) usage_domain >&2; return 2 ;;
  esac
  local store="" admin="" yes="${ASSUME_YES:-0}" apply=1 skip=0 todo=() d
  while [ $# -gt 0 ]; do
    case "$1" in
      --store) shift; store="$(norm_domain "${1:-}")" ;;
      --admin) shift; admin="$(norm_domain "${1:-}")" ;;
      --skip-dns-check) skip=1 ;;
      --yes|-y) yes=1 ;;
      --no-apply) apply=0 ;;
      -h|--help) usage_domain; return 0 ;;
      *) err "unknown option: $1"; usage_domain >&2; return 2 ;;
    esac
    shift
  done
  if [ -z "$store" ] && [ -z "$admin" ]; then err "Give --store DOMAIN and/or --admin DOMAIN."; usage_domain >&2; return 2; fi
  for d in "$store" "$admin"; do
    [ -z "$d" ] || valid_domain "$d" || { err "Not a valid domain: $d (example: shop.example.com)"; return 2; }
  done
  [ -z "$store" ] || [ "$store" != "$(env_get MELORIN_DOMAIN)" ] || { info "The store domain is already $store."; store=""; }
  [ -z "$admin" ] || [ "$admin" != "$(env_get MELORIN_ADMIN_DOMAIN)" ] || { info "The admin domain is already $admin."; admin=""; }
  if [ -z "$store" ] && [ -z "$admin" ]; then info "Nothing to change."; return 0; fi
  [ -z "$store" ] || todo+=("$store")
  [ -z "$admin" ] || todo+=("$admin")
  # shellcheck disable=SC2034  # read by check_dns in melorin.sh
  OPT_SKIP_DNS="$skip"
  check_dns "${todo[@]}" || { err "Nothing was changed."; return 1; }
  if [ -n "$store" ]; then write_domain store "$store" || { err "Could not write the store domain to .env."; return 1; }; fi
  if [ -n "$admin" ]; then write_domain admin "$admin" || { err "Could not write the admin domain to .env."; return 1; }; fi
  ok "Saved in .env: store $(env_get MELORIN_DOMAIN), admin $(env_get MELORIN_ADMIN_DOMAIN) (the store URLs and the allowed origins follow)."
  if [ "$apply" = 0 ]; then warn "Not applied yet: run 'melorin restart' (or recreate the services) to use them."; return 0; fi
  if [ "$yes" = 1 ]; then
    bk_locked bk_up_all --force-recreate && ok "Applied." || { err "Applying failed; look at: melorin status"; return 1; }
  elif [ "${NONINTERACTIVE:-0}" = 1 ]; then
    warn "Not applied: there is no terminal to ask on. Add --yes to recreate the services now, or run: melorin restart"
  else
    apply_env
  fi
}
