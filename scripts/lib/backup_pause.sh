#!/usr/bin/env bash
# shellcheck shell=bash
# Start paused: the data is back and the panel answers, but the bots and the background jobs wait.
#
# Why: the Telegram bots poll (getUpdates). A server that was just restored from another one still has the OLD server running next to it
# with the same bot tokens; two pollers on one token make Telegram answer 409 and split or lose the messages. The jobs (worker, backup
# scheduler) settle payments and send messages, so they must not act on the copy before the operator looked at it and switched the old
# server off. `melorin restore --start-paused` leaves them down; `melorin resume` starts them.
#
# The state is one file, var/paused (a time and a reason, no secret). Every place that would bring ALL services up (update, apply .env,
# the Services screen, a rollback) goes through bk_up_all / bk_restart so that a paused system stays paused until `melorin resume`.
#
# Sourced by melorin.sh after lib/backup_cli.sh (BK_JOBS, bk_jobs_start, bk_wait_ready, bk_engine, bk_pending_phase, bk_locked). compose, info,
# ok, warn, err, confirm, installed and APP_DIR are melorin.sh's.

bk_paused() { [ -f "$APP_DIR/var/paused" ]; }
bk_pause_field() { # bk_pause_field FIELD -> paused_at | reason
  [ -f "$APP_DIR/var/paused" ] || return 0
  sed -n "s/^$1=//p" "$APP_DIR/var/paused" | tail -n1
}
bk_pause_mark() { # bk_pause_mark REASON
  mkdir -p "$APP_DIR/var" || return 1
  ( umask 022; printf 'paused_at=%s\nreason=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "${1:-restore}" > "$APP_DIR/var/paused" )
}
bk_pause_clear() { rm -f "$APP_DIR/var/paused"; }

bk_is_job() { case " ${BK_JOBS[*]} " in *" $1 "*) return 0 ;; esac; return 1; }

# Every service that is not a job (the ones that only answer): what runs while paused.
bk_front_services() {
  local svc
  while IFS= read -r svc; do
    [ -n "$svc" ] || continue
    bk_is_job "$svc" || printf '%s\n' "$svc"
  done < <(compose config --services 2>/dev/null)
}

# bk_up_all [compose-up flags...]: `compose up -d` for everything, or for the front services only while paused.
bk_up_all() {
  local front=()
  if bk_paused; then
    mapfile -t front < <(bk_front_services)
    [ "${#front[@]}" -gt 0 ] || return 1
    compose up -d "$@" "${front[@]}"
  else
    compose up -d "$@"
  fi
}

# bk_restart [SERVICE]: restart one service, or everything that is meant to run. A paused system does not start a job by a side door.
bk_restart() {
  local front=()
  if [ -n "${1:-}" ]; then
    if bk_paused && bk_is_job "$1"; then
      warn "$1 is held back while the system is paused. Start the bots and jobs with: melorin resume"
      return 1
    fi
    compose restart "$1"; return
  fi
  if bk_paused; then
    mapfile -t front < <(bk_front_services)
    [ "${#front[@]}" -gt 0 ] || return 1
    compose restart "${front[@]}"
  else
    compose restart
  fi
}

bk_jobs_running() { # the job services that are running right now, one per line
  local svc
  for svc in "${BK_JOBS[@]}"; do
    [ -n "$(compose ps --status running --services "$svc" 2>/dev/null)" ] && printf '%s\n' "$svc"
  done
  return 0
}

bk_pause_banner() { # for `melorin status`: nothing unless the system is paused
  bk_paused || return 0
  local at run
  at="$(bk_pause_field paused_at)"
  printf '  %sPAUSED%s     the Telegram bots and background jobs are NOT running (since %s)\n' "${CR:-}${CB:-}" "${C0:-}" "${at:-unknown}"
  printf '             Start them with: melorin resume   (first: switch the old server off and point your DNS here)\n'
  run="$(bk_jobs_running | tr '\n' ' ')"
  [ -z "$run" ] || warn "Marked paused, but these are running: ${run}- 'melorin resume' clears the mark."
}

usage_resume() {
  cat <<'HELP'
melorin resume [--yes] [--keep-previous]
  Start the Telegram bots and the background jobs after 'melorin restore --start-paused'.
  A restore that is still pending (the previous data kept so it could be undone) is accepted once the system is healthy -
  that removes the previous database and uploads. --keep-previous leaves it pending; without --yes (or without a terminal)
  it is only accepted when you answer yes.
HELP
}

do_resume() {
  installed || { err "Not installed yet."; return 1; }
  local yes="${ASSUME_YES:-0}" keep_prev=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --yes|-y) yes=1 ;;
      --keep-previous) keep_prev=1 ;;
      -h|--help) usage_resume; return 0 ;;
      *) err "unknown option: $1"; usage_resume >&2; return 2 ;;
    esac
    shift
  done
  bk_paused || { info "The system is not paused: nothing is held back."; return 0; }
  bk_locked _do_resume "$yes" "$keep_prev"
}

_do_resume() { # _do_resume YES KEEP_PREVIOUS (the host lock is held)
  local yes="$1" keep_prev="$2" phase pending=0
  # waits a little: right after a restart or a domain change the api may still be coming up
  bk_wait_core_ready "${BK_READY_TIMEOUT:-90}" || { err "PostgreSQL or Redis does not answer through the API; the system is not healthy enough to resume. Look at: melorin status"; return 1; }
  phase="$(bk_pending_phase)" || phase=""
  case "$phase" in
    none) ;;
    swapped) pending=1 ;;
    "") err "Could not read the state of the restore (melorin restore --status). Nothing was started."; return 1 ;;
    *) err "A restore is in the middle of its work ($phase). Finish it first: melorin restore --status"; return 1 ;;
  esac
  info "Starting the bots and the background services (${BK_JOBS[*]})..."
  bk_jobs_start || { err "Could not start them; the system stays paused. Look at: melorin status"; return 1; }
  bk_pause_clear
  if ! bk_wait_ready "${BK_JOBS_TIMEOUT:-120}"; then
    warn "The services are started but did not report healthy yet (see: melorin status)."
    [ "$pending" = 1 ] && warn "The restore stays pending: accept it with 'melorin restore --commit' once healthy, or undo it with 'melorin restore --rollback'."
    return 3
  fi
  ok "Resumed: the bots and the background services are running."
  [ "$pending" = 1 ] || return 0
  if [ "$keep_prev" = 1 ]; then
    info "The restore is still pending (previous data kept): 'melorin restore --commit' accepts it, 'melorin restore --rollback' undoes it."
    return 0
  fi
  if [ "$yes" != 1 ]; then
    if [ "${NONINTERACTIVE:-0}" = 1 ]; then
      info "The restore is still pending: accept it with 'melorin restore --commit' (or undo it with --rollback)."; return 0
    fi
    confirm "Accept the restore now? This removes the previous database and uploads, the way back." n \
      || { info "The restore is still pending: 'melorin restore --commit' accepts it, 'melorin restore --rollback' undoes it."; return 0; }
  fi
  if bk_engine restore commit >/dev/null; then
    bk_drop_env_copy
    ok "The restore was accepted; the previous database and uploads were removed."
  else
    warn "Could not accept the restore; it stays pending ('melorin restore --commit' tries again)."
  fi
  return 0
}
