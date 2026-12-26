# shellcheck shell=bash
# shellcheck disable=SC2034  # UI_CANCELLED is read by ui_result in lib/ui.sh
# The screens of the interactive menu: what is listed, the status header, and which action each entry runs. SOURCE this file,
# never run it. It only navigates: the actions live in melorin.sh and the other libraries, the drawing and the keys in ui.sh.

MENU_BG=""       # pid of the release check running behind the menu
MENU_RELOAD=0    # 1: an update replaced the files on disk, start the new menu
MENU_SERVICE=""  # the service picked last ("" = all of them)
UPDATE_BACKUP_TAKEN=0  # set by do_update once its backup is complete

# ---------------------------------------------------------------- status header
menu_refresh_version() { # the release check runs behind the menu: drawing a screen never waits for the network
  if [ -n "$MENU_BG" ] && kill -0 "$MENU_BG" 2>/dev/null; then return 0; fi
  ( ver_latest >/dev/null ) </dev/null >/dev/null 2>&1 &
  MENU_BG=$!
}
menu_wait_bg() { [ -z "$MENU_BG" ] || wait "$MENU_BG" 2>/dev/null || true; MENU_BG=""; }

menu_state() { # running | degraded | stopped | paused | unknown (docker does not answer)
  local out svc state health up=0 bad=0 api=0
  out="$(compose ps -a --format '{{.Service}}|{{.State}}|{{.Health}}' 2>/dev/null)" || { echo unknown; return 0; }
  while IFS='|' read -r svc state health; do
    case "$svc" in "" | migrate | secrets_init) continue ;; esac   # one-shot jobs: "exited" is how they succeed
    if [ "$state" = running ] && [ "$health" != unhealthy ]; then
      up=$((up + 1)); [ "$svc" != api ] || api=1
    elif ! { bk_paused && bk_is_job "$svc"; }; then
      bad=$((bad + 1))
    fi
  done <<<"$out"
  if [ "$up" = 0 ]; then echo stopped
  elif [ "$bad" -gt 0 ] || [ "$api" = 0 ]; then echo degraded
  elif bk_paused; then echo paused
  else echo running; fi
}

menu_backup_age() { # "backup 3h ago" | "no backup yet" | nothing when it cannot be told. Asked at most once a minute.
  local f="$APP_DIR/var/menu-backup" now ts=0 name="" out d age
  now="$(date +%s)"
  if [ -f "$f" ]; then read -r ts name <"$f" || true; fi
  [[ "$ts" =~ ^[0-9]+$ ]] || ts=0
  if [ $((now - ts)) -ge 60 ]; then
    if out="$(compose exec -T backup sh -c 'ls /app/var/backups' </dev/null 2>/dev/null)"; then
      name="$(grep -E '^melorin-[0-9]{8}T[0-9]{6}Z[0-9-]*\.mbk\.age$' <<<"$out" | sort | tail -n1)"; name="${name:-none}"
    else name=unknown; fi
    mkdir -p "$APP_DIR/var" 2>/dev/null && printf '%s %s\n' "$now" "$name" >"$f" 2>/dev/null
  fi
  case "$name" in
    none) echo "no backup yet" ;;
    melorin-*)
      d="${name#melorin-}"
      d="$(date -u -d "${d:0:4}-${d:4:2}-${d:6:2} ${d:9:2}:${d:11:2}:${d:13:2}" +%s 2>/dev/null)" || return 0
      age=$((now - d)); [ "$age" -ge 0 ] || age=0
      if [ "$age" -lt 3600 ]; then echo "backup $((age / 60))m ago"
      elif [ "$age" -lt 172800 ]; then echo "backup $((age / 3600))h ago"
      else echo "backup $((age / 86400))d ago"; fi ;;
  esac
}
menu_forget_backup_age() { rm -f "$APP_DIR/var/menu-backup"; }

menu_header() {
  local cur base tag="" note="" note_colour="$CD" state colour dom adm age line
  cur="$(ver_current)"; base="$(ver_base)"
  read -r tag _ <<<"$(ver_cached_release)"   # what the last check saw: never asks the network here
  if [ -n "$tag" ]; then
    if [ -z "$base" ] || ver_newer "$tag" "$base"; then note="update: $tag" note_colour="$CY"
    elif [ "$cur" = "$tag" ] && ! ver_unfinished >/dev/null; then note="up to date"; fi
  fi
  ui_head_clear
  if ! installed; then
    ui_head "$CB" "Melorin $cur" "$CY" "   $UI_DOT not installed" "$note_colour" "   $note"
    ui_head "$CD" "Install here, or move your Melorin from another server."
    return 0
  fi
  state="$(menu_state)"
  case "$state" in running) colour="$CG" ;; degraded | paused) colour="$CY" ;; *) colour="$CR" ;; esac
  ui_head "$CB" "Melorin $cur" "$colour" "   $UI_DOT $state" "$note_colour" "   $note"
  dom="$(env_get MELORIN_DOMAIN)"; adm="$(env_get MELORIN_ADMIN_DOMAIN)"; age="$(menu_backup_age)"
  line="store $dom $UI_SEP admin $adm${age:+ $UI_SEP $age}"
  if [ "${#line}" -le $((UI_COLS - 2)) ]; then ui_head "$CD" "$line"
  else
    ui_head "$CD" "store $dom"
    ui_head "$CD" "admin $adm"
    [ -z "$age" ] || ui_head "$CD" "$age"
  fi
  ! bk_paused || ui_head "$CY" "PAUSED: bots and background jobs are not running."
  ! ver_unfinished >/dev/null || ui_head "$CY" "UPDATE UNFINISHED: run Update again."
}

menu_title() { # menu_title TITLE [SUBTITLE] : the header of a sub-screen
  ui_head_clear
  ui_head "$CB" "$1"
  [ -z "${2:-}" ] || ui_head "$CD" "$2"
}

# ---------------------------------------------------------------- running an action
menu_run() { # menu_run NEXT-STEP COMMAND... : run one action, say how it ended, wait. An empty NEXT-STEP keeps the default.
  local next="$1" rc=0
  shift
  UI_CANCELLED=0
  "$@" || rc=$?
  ui_result "$rc" "$next"
  pause
}
menu_show() { # menu_show COMMAND... : a report (status, doctor) states its own result
  UI_CANCELLED=0
  "$@" || true
  echo
  pause
}

menu_install() { # like menu_run, but which entry tries again depends on how far the installer got
  local rc=0 next="Fix the reason above, then choose Install again."
  UI_CANCELLED=0
  do_install || rc=$?
  # once .env is written the main menu no longer lists Install
  ! installed || next="Fix the reason above, then choose Services -> Repair."
  ui_result "$rc" "$next"
  pause
}

# ---------------------------------------------------------------- logs
menu_pick_service() { # menu_pick_service ID TITLE SUBTITLE -> MENU_SERVICE ("" = all). Status 1 = back.
  local keys=123456789bcefghimnoprstuvwxyz names=() items=("a|All services||") i before
  mapfile -t names < <(compose config --services 2>/dev/null | grep -vxE 'migrate|secrets_init')
  for i in "${!names[@]}"; do
    [ "$i" -lt "${#keys}" ] || break
    items+=("${keys:i:1}|${names[i]}||")
  done
  menu_title "$2" "$3"
  ui_menu "$1" Back "${items[@]}" || return 1
  MENU_SERVICE=""
  [ "$UI_CHOICE" != a ] || return 0
  before="${keys%%"$UI_CHOICE"*}"
  MENU_SERVICE="${names[${#before}]}"
}
logs_menu() {
  while menu_pick_service logs "Logs" "Ctrl-C stops following."; do
    compose logs --tail=150 -f ${MENU_SERVICE:+"$MENU_SERVICE"} || true
    echo
    pause
  done
}

# ---------------------------------------------------------------- services
menu_stop() {
  echo "Stopping takes the store, the admin panel and the bots offline until you choose Start. No data is removed."
  echo
  ui_type_to_confirm STOP || return 0
  compose stop
}
menu_restart() { # menu_restart SERVICE ("" = all)
  bk_locked bk_restart "$1"
}
service_menu() {
  local state colour
  while true; do
    state="$(menu_state)"
    case "$state" in running) colour="$CG" ;; degraded | paused) colour="$CY" ;; *) colour="$CR" ;; esac
    menu_title "Services"
    ui_head "$colour" "$UI_DOT $state"
    ui_menu services Back \
      "1|Containers|state of each service|Look" \
      "2|Start / apply|start, and apply .env changes|Run" \
      "3|Restart|all services, or one|" \
      "4|Stop|take the store offline|Careful" \
      "5|Repair|re-run the installer, settings kept|" || return 0
    case "$UI_CHOICE" in
      1) menu_show ps_table ;;
      2) menu_run "" bk_locked bk_up_all ;;
      3) ! menu_pick_service restart "Restart" "A restart does not apply .env changes: use Start / apply for that." \
           || menu_run "See what it printed: Logs in the main menu." menu_restart "$MENU_SERVICE" ;;
      4) menu_run "" menu_stop ;;
      5) menu_run "Fix the reason above, then choose Repair again." do_install ;;
    esac
  done
}

# ---------------------------------------------------------------- settings
settings_menu() {
  local tok tg
  while true; do
    tok="not set"; [ -z "$(env_get MELORIN_TELEGRAM_TOKEN)" ] || tok="set"
    tg="$(env_get MELORIN_BOOTSTRAP_ADMIN_TELEGRAM_ID)"
    menu_title "Settings"
    ui_head "$CD" "store     $(env_get MELORIN_DOMAIN)"
    ui_head "$CD" "admin     $(env_get MELORIN_ADMIN_DOMAIN)"
    ui_head "$CD" "bot token $tok"
    ui_head "$CD" "admin ID  ${tg:-not set}"
    ui_menu settings Back \
      "1|Bot token|the main Telegram bot|Telegram" \
      "2|Admin Telegram ID|where admin alerts go|" \
      "3|Store domain|the sales site|Domains" \
      "4|Admin domain|the admin panel|" \
      "5|Edit .env file|open it in an editor|Advanced" || return 0
    case "$UI_CHOICE" in
      1) menu_run "" set_bot_token ;;
      2) menu_run "Is the stack running? See Services." set_admin_tg ;;
      3) menu_run "" set_domain store ;;
      4) menu_run "" set_domain admin ;;
      5) menu_run "" edit_env_file ;;
    esac
  done
}

# ---------------------------------------------------------------- web panel
web_panel() {
  installed || { err "Not installed yet."; return 1; }
  while true; do
    menu_title "Web panel"
    ui_head "$CD" "store https://$(env_get MELORIN_DOMAIN)"
    ui_head "$CD" "admin https://$(env_get MELORIN_ADMIN_DOMAIN)"
    ui_head "$CD" "login $(env_get MELORIN_BOOTSTRAP_ADMIN_EMAIL)"
    ui_menu web Back \
      "1|Health check|database, redis, worker|" \
      "2|Reset password|new password for the first admin|" \
      "3|IP allowlist off|if it locked you out|" || return 0
    case "$UI_CHOICE" in
      1) menu_run "Is the stack running? See Services." health_check ;;
      2) menu_run "Is the stack running? See Services." reset_admin_password ;;
      3) menu_run "Is the stack running? See Services." disable_ip_allowlist ;;
    esac
  done
}

# ---------------------------------------------------------------- backups
menu_key_line() { # in one line: could the backups still be opened if this server were lost?
  case "$(bk_key_state)" in
    saved) ui_head "$CG" "key: your off-server copy is confirmed" ;;
    stale) ui_head "$CY" "key: changed since you saved it, copy it again" ;;
    unconfirmed) ui_head "$CY" "key: no off-server copy confirmed" ;;
    removed) ui_head "$CD" "key: removed from this server" ;;
    *) ui_head "$CR" "key: MISSING" ;;
  esac
}
backup_menu() {
  local age
  while true; do
    menu_title "Backups"
    age="$(menu_backup_age)"
    [ -z "$age" ] || ui_head "$CD" "$age"
    menu_key_line
    ui_menu backups Back \
      "1|Back up now|encrypted, kept on this server|Make" \
      "2|List backups|what is there|Look" \
      "3|Verify latest|decrypt and check everything|" \
      "4|Restore|replaces all current data|Careful" \
      "5|Backup key|the only way to open them|Key" || return 0
    case "$UI_CHOICE" in
      1) menu_run "" do_backup now; menu_forget_backup_age ;;
      2) menu_run "" do_backup list ;;
      3) menu_run "Do not rely on that backup: make a new one and verify it." do_backup verify latest --deep ;;
      4) menu_run "Read the messages above before trying again." bk_menu_restore; menu_forget_backup_age ;;
      5) key_menu ;;
    esac
  done
}
key_menu() {
  while true; do
    menu_title "Backup key" "The only thing that can open your backups."
    menu_key_line
    ui_menu key Back \
      "1|How to copy it|the steps, and the signing line|" \
      "2|I saved a copy|confirm it with its sha256|" \
      "3|Show it here|for a password manager|Careful" \
      "4|Remove from server|only after a confirmed copy|" || return 0
    case "$UI_CHOICE" in
      1) menu_show bk_key_guide ;;
      2) menu_run "" bk_key_saved ;;
      3) menu_run "" bk_key_show ;;
      4) menu_run "" bk_key_remove ;;
    esac
  done
}

# ---------------------------------------------------------------- update
menu_update() {
  installed || { err "Not installed yet."; return 1; }
  local cur latest base
  info "Looking for a newer release..."
  latest="$(ver_latest refresh)"; cur="$(ver_current)"; base="$(ver_base)"
  echo "  Installed : $cur"
  echo "  Available : ${latest:-unknown (could not reach the repository)}"
  [ "$PINNED" != 1 ] || echo "  Pinned to : $REPO_REF  (to follow releases again: melorin update --latest)"
  echo "  An update takes an encrypted backup, rebuilds, migrates the database and restarts. .env is kept."
  echo
  if ver_unfinished >/dev/null; then
    confirm "The last update did not finish. Run it again now (a backup is taken first)?" y \
      || { UI_CANCELLED=1; info "Nothing was changed."; return 0; }
  elif [ "$PINNED" != 1 ] && [ -n "$latest" ] && [ -n "$base" ] && ! ver_newer "$latest" "$base"; then
    local ask="Nothing newer to install. Rebuild the current version anyway?"
    # past the release, do_update follows the branch: that can bring in newer commits, so do not call it a rebuild
    if [ "$cur" != "$latest" ] && ver_git rev-parse --verify --quiet "origin/${REPO_REF}^{commit}" >/dev/null; then
      ask="No newer release. This install is ahead of it: rebuild from the newest commit of '$REPO_REF'?"
    fi
    confirm "$ask" n || { UI_CANCELLED=1; info "Nothing was changed."; return 0; }
  else
    confirm "Update now (a backup is taken first)?" y || { UI_CANCELLED=1; info "Nothing was changed."; return 0; }
  fi
  menu_forget_backup_age
  bk_locked do_update && MENU_RELOAD=1
}

menu_run_update() { # like menu_run, but a failed update may have stopped before its backup was taken
  local rc=0 next="No pre-update backup was taken."
  UI_CANCELLED=0
  UPDATE_BACKUP_TAKEN=0
  menu_update || rc=$?
  [ "$UPDATE_BACKUP_TAKEN" != 1 ] || next="The pre-update backup is in Backups."
  ui_result "$rc" "$next Fix the reason above, then choose Update again."
  pause
}

# ---------------------------------------------------------------- move server
move_menu() {
  while true; do
    menu_title "Move server" "Everything travels in one encrypted file."
    ui_menu move Back "1|Move away|on the OLD server: make the transfer file|" "2|Move here|on the NEW server: bring it over|" || return 0
    case "$UI_CHOICE" in
      1) menu_run "" do_export ;;
      2) menu_forget_backup_age; menu_run "" do_move ;;
    esac
  done
}

# ---------------------------------------------------------------- danger zone
danger_menu() {
  while true; do
    ui_head_clear
    ui_head "$CR" "Danger zone"
    ui_head "$CD" "Nothing here can be undone."
    ui_menu danger Back "1|Uninstall Melorin|containers, database, this folder|" || return 0
    menu_wait_bg   # the release check must not write into a folder that is being removed
    menu_run "" do_uninstall
  done
}

# ---------------------------------------------------------------- main menu
main_menu() {
  local items
  while true; do
    menu_refresh_version
    menu_header
    if installed; then
      items=(
        "1|Status & health|containers, API, disk|Overview"
        "2|Logs|follow what a service prints|"
        "3|Services|start, stop, restart|Manage"
        "4|Settings|bot token, domains, admin ID|"
        "5|Web panel|addresses, health, password|"
        "6|Update|newest release, backup first|Protect"
        "7|Backups|back up, verify, restore, key|"
        "8|Move server|to or from another server|"
        "9|Doctor|find problems, changes nothing|Help"
        "d|Danger zone|remove Melorin|"
      )
      ! bk_paused || items=("r|Resume|start the bots and jobs again|Paused" "${items[@]}")
    else
      items=(
        "1|Install|new installation, a few questions|Start"
        "8|Move here|bring Melorin from another server|"
        "9|Doctor|is this server ready?|Help"
        "d|Danger zone|remove these files|"
      )
    fi
    ui_menu main Quit "${items[@]}" || return 0
    case "$UI_CHOICE" in
      r) menu_run "" do_resume ;;
      1) if installed; then menu_show do_status; else menu_install; fi ;;
      2) logs_menu ;;
      3) service_menu ;;
      4) settings_menu ;;
      5) web_panel ;;
      6)
        menu_run_update
        # the files on disk changed: start the new menu
        if [ "$MENU_RELOAD" = 1 ]; then menu_wait_bg; unset MELORIN_REPO_REF; exec bash "$SELF"; fi ;;
      7) backup_menu ;;
      8) if installed; then move_menu; else menu_run "" do_move; fi ;;
      9) menu_show do_doctor ;;
      d) danger_menu ;;
    esac
  done
}
