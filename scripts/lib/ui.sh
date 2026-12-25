# shellcheck shell=bash
# shellcheck disable=SC2034  # colours, symbols and UI_CHOICE are read by the scripts that source this file
# Terminal UI of the Melorin menu: what the terminal can do, colours, the list menu, confirmations. Pure bash, no dependencies:
# it has to work on a bare server and on a recovery console. SOURCE this file, never run it. The caller provides info / ok / warn /
# err and fold_digits.
#   MELORIN_PLAIN=1  numbered list + typed answer (also chosen for TERM=dumb and when there is no terminal)
#   NO_COLOR=1       no colours          MELORIN_ASCII=1  no Unicode symbols (also chosen outside a UTF-8 locale)

declare -A UI_POS=()   # menu id -> highlighted row, so that coming back lands where you were
UI_HEAD=()             # header lines of the next menu (ui_head)
UI_CHOICE=""; UI_KEY=""; UI_OUT=""; UI_FRAME=""; UI_COLS=80; UI_ROWS=24; UI_CANCELLED=0; UI_STTY=""; UI_HIDDEN=0; UI_ANSWER=""

ui_init() {
  local loc="${LC_ALL:-${LC_CTYPE:-${LANG:-}}}" probe='●'
  UI_STTY=""; [ ! -t 0 ] || UI_STTY="$(stty -g 2>/dev/null)" || UI_STTY=""
  UI_PLAIN=0
  if [ "${MELORIN_PLAIN:-0}" = 1 ] || [ "${TERM:-dumb}" = dumb ] || [ ! -t 0 ] || [ ! -t 1 ]; then UI_PLAIN=1; fi
  # a UTF-8 locale name that is not generated here (ssh forwards it) leaves bash counting bytes: widths would be wrong
  if [ "${MELORIN_ASCII:-0}" = 1 ] || [[ ! "${loc,,}" =~ utf-?8 ]] || [ "${#probe}" != 1 ]; then
    UI_DOT='*' UI_CUR='>' UI_SEP='-' UI_MORE='..' UI_ARROWS='Up/Down'
  else
    UI_DOT='●' UI_CUR='›' UI_SEP='·' UI_MORE='…' UI_ARROWS='↑↓'
  fi
  if [ -n "${NO_COLOR:-}" ] || [ "${TERM:-dumb}" = dumb ] || [ ! -t 1 ]; then
    C0="" CB="" CD="" CG="" CR="" CY="" CC=""
  else
    C0=$'\033[0m' CB=$'\033[1m' CD=$'\033[2m' CG=$'\033[1;32m' CR=$'\033[1;31m' CY=$'\033[1;33m' CC=$'\033[1;36m'
  fi
}

ui_restore() { # the terminal as it was found: for the EXIT trap of the caller (also reached after a kill or a lost session)
  if [ "$UI_HIDDEN" = 1 ]; then printf '\033[?25h' 2>/dev/null; UI_HIDDEN=0; fi
  [ -z "$UI_STTY" ] || stty "$UI_STTY" 2>/dev/null || true
}

ui_size() { # UI_COLS / UI_ROWS of the window right now
  local r="" c=""
  read -r r c < <(stty size 2>/dev/null) || true
  [[ "$c" =~ ^[1-9][0-9]*$ ]] || c="${COLUMNS:-80}"
  [[ "$r" =~ ^[1-9][0-9]*$ ]] || r="${LINES:-24}"
  UI_COLS="$c" UI_ROWS="$r"
}

ui_fit() { # ui_fit TEXT WIDTH -> UI_OUT: TEXT cut to WIDTH columns (plain text only, no escape codes)
  UI_OUT="$1"
  if [ "${#1}" -gt "$2" ]; then
    if [ "$2" -gt "${#UI_MORE}" ]; then UI_OUT="${1:0:$2-${#UI_MORE}}$UI_MORE"; else UI_OUT=""; fi
  fi
}

ui_head_clear() { ui_size; UI_HEAD=(); }
ui_head() { # ui_head COLOUR TEXT [COLOUR TEXT]... : one header line, cut to the width of the window
  local line=" " left
  left=$((UI_COLS - 2))
  while [ $# -ge 2 ] && [ "$left" -gt 0 ]; do
    ui_fit "$2" "$left"; line+="$1$UI_OUT$C0"; left=$((left - ${#UI_OUT})); shift 2
  done
  UI_HEAD+=("$line")
}

# ---------------------------------------------------------------- keys
ui_read_escape() { # after ESC: an arrow key, another special key, or ESC itself
  local k=""
  if ! IFS= read -rsn1 -d '' -t 0.1 k; then UI_KEY=esc; return 0; fi
  UI_KEY=other
  [ "$k" = '[' ] || [ "$k" = O ] || return 0
  while IFS= read -rsn1 -d '' -t 0.1 k; do
    case "$k" in A) UI_KEY=up; return 0 ;; B) UI_KEY=down; return 0 ;; [0-9] | ';') ;; *) return 0 ;; esac
  done
}

ui_read_key() { # UI_KEY: up | down | enter | esc | eof | other | one character (Persian and Arabic digits become 0-9)
  local k="" more="" n=0 rc=0 extra=0 LC_ALL=C   # bytes: the same in a C locale (sudo, rescue consoles) as in UTF-8
  IFS= read -rsn1 -d '' k || rc=$?
  if [ "$rc" != 0 ]; then
    if [ "$rc" -gt 128 ]; then UI_KEY=other; else UI_KEY=eof; fi   # > 128: a signal (Ctrl-C), not the end of input
    return 0
  fi
  case "$k" in
    $'\n' | $'\r') UI_KEY=enter; return 0 ;;
    $'\033') ui_read_escape; return 0 ;;
    "" | [[:cntrl:]]) UI_KEY=other; return 0 ;;   # NUL, Tab, Ctrl-L...: not a choice, not worth a message
  esac
  printf -v n '%d' "'$k"; [ "$n" -ge 0 ] || n=$((n + 256))
  if [ "$n" -ge 240 ]; then extra=3; elif [ "$n" -ge 224 ]; then extra=2; elif [ "$n" -ge 192 ]; then extra=1; fi
  while [ "$extra" -gt 0 ] && IFS= read -rsn1 -d '' -t 0.1 more; do k+="$more"; extra=$((extra - 1)); done
  if [ "$n" -ge 128 ]; then k="$(fold_digits "$k")"; fi
  UI_KEY="$k"
}

ui_drain() { # forget what was typed before this screen: a stray Enter must not pick its first entry
  local k
  while IFS= read -rsn1 -d '' -t 0.01 k; do :; done
}

# ---------------------------------------------------------------- the list menu
# ui_find, ui_list and ui_menu_plain work on the `items` ("key|label|hint|group") of their caller, ui_menu.
ui_find() { # ui_find KEY -> UI_CHOICE, UI_AT
  local i key
  for i in "${!items[@]}"; do
    key="${items[i]%%|*}"
    if [ "$key" = "$1" ]; then UI_CHOICE="$key" UI_AT="$i"; return 0; fi
  done
  return 1
}

ui_list() { # ui_list SELECTED -> UI_FRAME: the entries as lines; SELECTED is -1 in plain mode
  local i key label hint group seen="" gutter=0 headings=0 mark colour row shown left=0 groups=0
  [ "$UI_COLS" -lt 60 ] || gutter=11
  if [ "$gutter" = 0 ]; then   # a narrow window: group names become their own lines, if there is room for them
    for i in "${!items[@]}"; do
      IFS='|' read -r _ _ _ group <<<"${items[i]}"
      if [ -n "$group" ] && [ "$group" != "$seen" ]; then groups=$((groups + 1)); seen="$group"; fi
    done
    [ $((${#UI_HEAD[@]} + ${#items[@]} + groups + 5)) -gt "$UI_ROWS" ] || headings=1
    seen=""
  fi
  UI_FRAME=""
  for i in "${!items[@]}"; do
    IFS='|' read -r key label hint group <<<"${items[i]}"
    mark=" " colour=""
    if [ "$i" = "$1" ]; then mark="$UI_CUR" colour="$CC"; fi
    shown=""
    if [ -n "$group" ] && [ "$group" != "$seen" ]; then shown="$group"; seen="$group"; fi
    if [ "$gutter" -gt 0 ]; then
      printf -v row ' %-*s' "$gutter" "$shown"
      UI_FRAME+="$CD$row$C0"
      printf -v row '%s %s  %-18s' "$mark" "$key" "$label"
      left=$((UI_COLS - gutter - 2 - ${#row} - 1))
    else
      if [ "$headings" = 1 ] && [ -n "$shown" ]; then UI_FRAME+=" $CD$shown$C0"$'\n'; fi
      printf -v row ' %s %s  %s' "$mark" "$key" "$label"
      ui_fit "$row" $((UI_COLS - 1)); row="$UI_OUT"
    fi
    UI_FRAME+="$colour$row$C0"
    if [ -n "$hint" ] && [ "$left" -gt 8 ]; then ui_fit "$hint" "$left"; UI_FRAME+=" $CD$UI_OUT$C0"; fi
    UI_FRAME+=$'\n'
  done
}

ui_paint() { # ui_paint TEXT FIRST : draw over the previous frame without flicker
  local eol=$'\033[K\n'
  if [ "$2" = 1 ]; then printf '\033[H\033[2J'; else printf '\033[H'; fi
  printf '%s\033[K\033[J' "${1//$'\n'/$eol}"
}

ui_menu_plain() {
  local c
  while true; do
    echo
    [ "${#UI_HEAD[@]}" = 0 ] || printf '%s\n' "${UI_HEAD[@]}"
    echo
    ui_list -1
    printf '%s' "$UI_FRAME"
    read -r -p "Select: " c || { UI_CHOICE=q; return 1; }
    c="$(fold_digits "$c")"; c="${c,,}"
    [ -n "$c" ] || continue
    [ "$c" != 0 ] || c=q
    if ui_find "$c"; then [ "$c" != q ]; return; fi
    warn "Invalid choice: $c"
  done
}

# ui_menu ID Back|Quit "key|label|hint|group"... : show a list under the header lines and wait for a choice.
# Sets UI_CHOICE to the key. Status 1 = back / quit (q, Esc, 0 or end of input).
ui_menu() {
  local id="$1" leave="$2"; shift 2
  local items=("$@" "q|$leave||")
  local sel n first=1 notice="" frame line key lines foot
  ui_size
  if [ "$UI_PLAIN" = 1 ]; then ui_menu_plain; return; fi
  n="${#items[@]}" sel="${UI_POS[$id]:-0}"
  [ "$sel" -lt "$n" ] || sel=0
  ui_drain
  printf '\033[?25l'; UI_HIDDEN=1
  while true; do
    ui_size   # follows a resized window
    ui_list "$sel"
    frame=""
    for line in "${UI_HEAD[@]}"; do frame+="$line"$'\n'; done
    frame+=$'\n'"$UI_FRAME"$'\n'
    if [ -n "$notice" ]; then ui_fit " $notice" $((UI_COLS - 1)); frame+="$CY$UI_OUT$C0"$'\n'; fi
    foot=" $UI_ARROWS move $UI_SEP Enter select $UI_SEP or press the key $UI_SEP q ${leave,,}"
    [ "${#foot}" -lt "$UI_COLS" ] || foot=" $UI_ARROWS move $UI_SEP Enter select $UI_SEP q ${leave,,}"
    [ "${#foot}" -lt "$UI_COLS" ] || foot=" q ${leave,,}"   # how to leave is never cut off
    ui_fit "$foot" $((UI_COLS - 1))
    frame+="$CD$UI_OUT$C0"
    lines="${frame//[!$'\n']/}"
    [ $((${#lines} + 1)) -lt "$UI_ROWS" ] || first=1   # taller than the window: it scrolls, so start over each time
    ui_paint "$frame" "$first"; first=0
    notice=""
    ui_read_key
    case "$UI_KEY" in
      up | k) sel=$(((sel + n - 1) % n)) ;;
      down | j) sel=$(((sel + 1) % n)) ;;
      enter) UI_CHOICE="${items[sel]%%|*}"; break ;;
      esc | eof) UI_CHOICE=q; break ;;
      other) ;;
      *) key="${UI_KEY,,}"; [ "$key" != 0 ] || key=q
         if ui_find "$key"; then sel="$UI_AT"; break; fi
         notice="'$UI_KEY' is not a choice here" ;;
    esac
  done
  [ "$UI_CHOICE" = q ] || UI_POS[$id]="$sel"
  printf '\033[?25h\033[H\033[2J'; UI_HIDDEN=0   # the action that follows writes on a clean screen
  [ "$UI_CHOICE" != q ]
}

# ---------------------------------------------------------------- typed answers, confirmations and results
ui_ask() { # ui_ask PROMPT [secret] -> UI_ANSWER. Status > 128: Ctrl-C; 1: end of input.
  local rc=0 secret=()
  [ "${2:-}" != secret ] || secret=(-s)
  UI_ANSWER=""
  set -o posix   # only around this read: Ctrl-C then interrupts it; with the INT trap of the caller it would just start again
  read -r "${secret[@]}" -p "$1" UI_ANSWER || rc=$?
  set +o posix
  [ "${2:-}" != secret ] || echo
  return "$rc"
}

ui_type_to_confirm() { # ui_type_to_confirm WORD : true only when the operator types WORD
  ui_ask "Type $1 to continue (Enter cancels): " || { UI_ANSWER=""; echo; }
  [ "$UI_ANSWER" != "$1" ] || return 0
  UI_CANCELLED=1
  info "Cancelled; nothing was changed."
  return 1
}

ui_result() { # ui_result STATUS [NEXT STEP when it failed] : say how the action ended
  if [ "$UI_CANCELLED" = 1 ]; then UI_CANCELLED=0; return 0; fi
  echo
  if [ "$1" = 0 ]; then ok "Finished."
  else err "FAILED (code $1). ${2:-Read the messages above; 'Doctor' in the main menu finds common causes.}"; fi
}
