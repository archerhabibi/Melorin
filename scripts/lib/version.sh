#!/usr/bin/env bash
# shellcheck shell=bash
# The installed version, the newest published release, and the ref `melorin update` moves to.
# Sourced by melorin.sh. Needs APP_DIR; reads REPO_REF and PINNED (load_mode).

ver_git() { git -C "$APP_DIR" "$@"; }
ver_only_releases() { grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' || true; }   # v1.0.0-rc1 is not a release
ver_is_release() { [[ "$1" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]; }
ver_newer() { [ "$1" != "$2" ] && [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | tail -n1)" = "$1" ]; }   # ver_newer A B : A > B
ver_newest_local() { ver_git tag --list 'v[0-9]*' | ver_only_releases | sort -V | tail -n1; }
# The last release HEAD contains. A clone can sit on a release commit without having its tag (never fetched), so the newest
# release seen on the remote (cached with its commit) counts too when HEAD contains that commit.
ver_base() {
  local local_tag tag sha
  local_tag="$(ver_git describe --tags --abbrev=0 --match 'v[0-9]*' HEAD 2>/dev/null)" || local_tag=""
  read -r tag sha <<<"$(ver_cached_release)"
  if [ -n "$sha" ] && { [ -z "$local_tag" ] || ver_newer "$tag" "$local_tag"; } && ver_git merge-base --is-ancestor "$sha" HEAD 2>/dev/null; then
    echo "$tag"; return 0
  fi
  [ -n "$local_tag" ] && echo "$local_tag"
}
ver_cached_release() { # "<tag> <commit>" of the newest release as last seen on the remote, or nothing
  local ts tag="" sha=""
  [ -f "$APP_DIR/var/latest-release" ] || return 0
  read -r ts tag sha <"$APP_DIR/var/latest-release" || true
  if ver_is_release "$tag" && [[ "$sha" =~ ^[0-9a-f]{40,64}$ ]]; then echo "$tag $sha"; fi
}

ver_current() { # v0.2.0 | v0.2.0+3 (abc1234) | abc1234
  local base n sha ref tag commit
  sha="$(ver_git rev-parse --short HEAD 2>/dev/null)" || { echo unknown; return 0; }
  base="$(ver_base)" || { echo "$sha"; return 0; }
  ref="$base"
  read -r tag commit <<<"$(ver_cached_release)"
  [ "$tag" != "$base" ] || ref="$commit"
  n="$(ver_git rev-list --count "$ref..HEAD")"
  if [ "$n" = 0 ]; then echo "$base"; else echo "$base+$n ($sha)"; fi
}

# The newest release published on the remote, "" when unknown. Cached in var/latest-release ("<epoch> <tag> <commit>") so that the menu does
# not wait for the network on every redraw; a failed check is retried after 5 minutes and keeps the last known answer.
# shellcheck disable=SC2120  # the argument is optional
ver_latest() { # ver_latest [refresh]
  local f="$APP_DIR/var/latest-release" ttl="${MELORIN_VERSION_TTL:-3600}" now ts=0 tag="" sha="" out
  now="$(date +%s)"
  if [ -f "$f" ]; then read -r ts tag sha <"$f" || true; fi
  [[ "$ts" =~ ^[0-9]+$ ]] || ts=0
  ver_is_release "$tag" || tag=""
  # a cache written by an older version has no commit: ask again instead of trusting it
  if [ "${1:-}" != refresh ] && [ $((now - ts)) -lt "$ttl" ] && { [ -z "$tag" ] || [ -n "$sha" ]; }; then echo "$tag"; return 0; fi
  if out="$(GIT_TERMINAL_PROMPT=0 timeout "${MELORIN_VERSION_TIMEOUT:-5}" git -C "$APP_DIR" ls-remote --tags origin 'v[0-9]*' 2>/dev/null)"; then
    tag="$(printf '%s\n' "$out" | sed 's#.*refs/tags/##;s#\^{}$##' | ver_only_releases | sort -V | tail -n1)"
    # the commit behind the tag: an annotated tag lists it on its "^{}" line, a lightweight tag on the plain one
    sha="$(printf '%s\n' "$out" | awk -v r="refs/tags/$tag" '$2 == r {a = $1} $2 == r "^{}" {b = $1} END {print (b != "" ? b : a)}')"
    ts="$now"
  else
    ts=$((now - ttl + 300))
  fi
  mkdir -p "$APP_DIR/var" 2>/dev/null && printf '%s %s %s\n' "$ts" "$tag" "$sha" >"$f" 2>/dev/null
  echo "$tag"
}

ver_line() { # one line: what runs here and whether something newer exists
  local cur base latest note
  latest="$(ver_latest)"; cur="$(ver_current)"; base="$(ver_base)"
  if [ -z "$latest" ]; then note="could not check for updates"
  elif [ -z "$base" ] || ver_newer "$latest" "$base"; then note="UPDATE AVAILABLE: $latest  (melorin update)"
  elif [ "$cur" = "$latest" ]; then note="latest release"
  else note="newer than the latest release $latest"
  fi
  if ver_unfinished >/dev/null; then note="the last update did not finish (melorin update)"; fi
  [ "${PINNED:-0}" != 1 ] || note="$note; pinned to $REPO_REF"
  echo "$cur  -  $note"
}

# What `melorin update` checks out (tags must have been fetched). Releases move forward only, never back:
#   pinned install (get.sh --ref/--commit)  -> the pinned ref
#   HEAD already past the newest release    -> the followed branch, else stay
#   everything else                         -> the newest release (also an install made from an older release tag)
ver_update_target() {
  local newest head tip
  if [ "${PINNED:-0}" = 1 ]; then
    if ver_git rev-parse --verify --quiet "origin/${REPO_REF}^{commit}" >/dev/null; then echo "origin/$REPO_REF"; else echo "$REPO_REF"; fi
    return 0
  fi
  newest="$(ver_newest_local)"
  head="$(ver_git rev-parse HEAD)"
  if [ -n "$newest" ]; then
    tip="$(ver_git rev-parse "refs/tags/$newest^{commit}")"
    if [ "$head" = "$tip" ] || ! ver_git merge-base --is-ancestor "$tip" "$head"; then echo "$newest"; return 0; fi
  fi
  if ver_git rev-parse --verify --quiet "origin/${REPO_REF}^{commit}" >/dev/null; then echo "origin/$REPO_REF"; else echo HEAD; fi
}

ver_remember() { # ver_remember TARGET : record the ref in var/install-mode so the next update starts from the truth
  local ref="${1#origin/}" f="$APP_DIR/var/install-mode"
  [ "$ref" != HEAD ] || return 0
  REPO_REF="$ref"
  mkdir -p "$APP_DIR/var" || return 1
  { grep -vE '^(REPO_REF|PINNED)=' "$f" 2>/dev/null || true; printf 'REPO_REF=%s\nPINNED=%s\n' "$ref" "${PINNED:-0}"; } >"$f.tmp" && mv "$f.tmp" "$f"
}

# An update that stops after its checkout leaves the new code on disk while the containers may still run the old one, and git
# alone would call that "up to date". var/update-unfinished holds "<from> <to>" (full commits) until an update, a repair or a
# deploy ends well. A checkout moved by hand since then (a rollback) makes the note stale, so it is ignored.
ver_unfinished() { # prints the commit the unfinished update started from; fails when there is none
  local from="" to=""
  [ -f "$APP_DIR/var/update-unfinished" ] || return 1
  read -r from to <"$APP_DIR/var/update-unfinished" || true
  [ -n "$from" ] && [ "$to" = "$(ver_git rev-parse HEAD 2>/dev/null)" ] || return 1
  echo "$from"
}

ver_mark_unfinished() { # ver_mark_unfinished BEFORE AFTER (full commits) : call right after the checkout
  local f="$APP_DIR/var/update-unfinished" from="" to=""
  if [ -f "$f" ]; then read -r from to <"$f" || true; fi
  if [ -z "$from" ] || [ "$to" != "$1" ]; then from="$1"; fi   # a retry keeps the commit the first attempt started from
  if [ "$from" = "$2" ]; then rm -f "$f"; return 0; fi          # the code did not change: nothing can be half done
  mkdir -p "$APP_DIR/var" && printf '%s %s\n' "$from" "$2" >"$f"
}

ver_finished() { rm -f "$APP_DIR/var/update-unfinished"; }
