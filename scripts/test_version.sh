#!/usr/bin/env bash
# The version shown in the menu and the ref `melorin update` moves to, against real git repositories in a temp folder.
# shellcheck disable=SC2034  # REPO_REF and PINNED are read by the sourced lib/version.sh
set -euo pipefail
SRC="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
fail() { echo "FAIL: $*"; exit 1; }
n=0; ok() { n=$((n + 1)); echo "ok $n $*"; }
eq() { [ "$1" = "$2" ] || fail "$3: got '$1', expected '$2'"; ok "$3"; }
g() { git -c user.name=t -c user.email=t@example.com -c init.defaultBranch=main -c advice.detachedHead=false "$@"; }

g init -q "$T/origin"
commit() { g -C "$T/origin" commit -q --allow-empty -m "$1"; }
commit one; g -C "$T/origin" tag v0.1.0
g clone -q "$T/origin" "$T/app"
APP_DIR="$T/app"; REPO_REF=v0.1.0; PINNED=0
# shellcheck source=lib/version.sh
. "$SRC/scripts/lib/version.sh"
g -C "$APP_DIR" checkout -q v0.1.0

eq "$(ver_current)" v0.1.0 "a release install shows its tag"
eq "$(ver_latest refresh)" v0.1.0 "the latest release is read from the remote"
case "$(ver_line)" in "v0.1.0  -  latest release") ok "up to date" ;; *) fail "up to date: $(ver_line)" ;; esac

commit two; g -C "$T/origin" tag v0.2.0; g -C "$T/origin" tag v0.3.0-rc1
eq "$(ver_latest)" v0.1.0 "the answer is cached"
eq "$(ver_latest refresh)" v0.2.0 "a release candidate is not a release"
case "$(ver_line)" in *"UPDATE AVAILABLE: v0.2.0"*) ok "a newer release is announced" ;; *) fail "announce: $(ver_line)" ;; esac

# THE regression: an install made from a release tag stayed on that tag for ever
g -C "$APP_DIR" fetch -q --tags origin
eq "$(ver_update_target)" v0.2.0 "a release install moves to the newest release"
PINNED=1; eq "$(ver_update_target)" v0.1.0 "a pinned install stays"; PINNED=0
REPO_REF=main; eq "$(ver_update_target)" v0.2.0 "a main install behind the release takes the release"

commit three; g -C "$APP_DIR" fetch -q --tags origin; g -C "$APP_DIR" checkout -q --detach origin/main
case "$(ver_current)" in "v0.3.0-rc1+1 "*|"v0.2.0+1 "*) ok "a development checkout says how far past a tag it is" ;; *) fail "dev: $(ver_current)" ;; esac
eq "$(ver_update_target)" origin/main "past the newest release the followed branch is kept (no downgrade)"
REPO_REF=v0.2.0; eq "$(ver_update_target)" HEAD "past the newest release without a branch nothing moves"

mkdir -p "$APP_DIR/var"; printf 'EXTERNAL_PROXY=true\nREPO_REF=v0.1.0\nPINNED=0\n' >"$APP_DIR/var/install-mode"
ver_remember v0.2.0
eq "$(sort "$APP_DIR/var/install-mode" | tr '\n' ' ')" "EXTERNAL_PROXY=true PINNED=0 REPO_REF=v0.2.0 " "the new ref and pin state are recorded, the rest is kept"
ver_remember origin/main; grep -qx 'REPO_REF=main' "$APP_DIR/var/install-mode" || fail "branch not recorded"; ok "a branch is recorded without origin/"

g -C "$APP_DIR" remote set-url origin "$T/missing"
eq "$(ver_latest refresh)" v0.2.0 "offline: the last known release is kept"
rm "$APP_DIR/var/latest-release"
case "$(ver_line)" in *"could not check for updates") ok "offline without a cache says so" ;; *) fail "offline: $(ver_line)" ;; esac
# a clone sitting on a release commit whose tag it never fetched must not announce that very release as an update
g -C "$APP_DIR" remote set-url origin "$T/origin"
g -C "$T/origin" tag -a -m four v0.4.0
g -C "$APP_DIR" fetch -q origin main; g -C "$APP_DIR" checkout -q --detach origin/main
g -C "$APP_DIR" tag -d v0.4.0 >/dev/null 2>&1 || true
ver_latest refresh >/dev/null
eq "$(ver_current)" v0.4.0 "an annotated release without a local tag is recognised"
eq "$(ver_line)" "v0.4.0  -  latest release" "no false update warning"
printf '%s v0.4.0\n' "$(date +%s)" >"$APP_DIR/var/latest-release"
eq "$(ver_line)" "v0.4.0  -  latest release" "a cache without the commit is refreshed"
commit five; g -C "$APP_DIR" fetch -q origin main; g -C "$APP_DIR" checkout -q --detach origin/main
case "$(ver_current)" in "v0.4.0+1 "*) ok "commits past an untagged-here release are counted from it" ;; *) fail "past: $(ver_current)" ;; esac

# an update that stopped half way is remembered until one ends well
head="$(g -C "$APP_DIR" rev-parse HEAD)"; prev="$(g -C "$APP_DIR" rev-parse HEAD~1)"
ver_unfinished >/dev/null && fail "nothing was marked yet"; ok "no note on a normal install"
ver_mark_unfinished "$prev" "$head"; eq "$(ver_unfinished)" "$prev" "the note names the code the update started from"
case "$(ver_line)" in *"did not finish"*) ok "the version line says so" ;; *) fail "unfinished: $(ver_line)" ;; esac
ver_mark_unfinished "$head" "$head"; eq "$(ver_unfinished)" "$prev" "a retry keeps the first starting point"
g -C "$APP_DIR" checkout -q --detach "$prev"; ver_unfinished >/dev/null && fail "stale after a rollback"; ok "a rollback by hand makes the note stale"
g -C "$APP_DIR" checkout -q --detach "$head"; ver_finished; ver_unfinished >/dev/null && fail "not cleared"; ok "a finished update clears it"
ver_mark_unfinished "$head" "$head"; [ ! -e "$APP_DIR/var/update-unfinished" ] || fail "noted without a change"; ok "a rebuild of the same code leaves no note"

# get.sh: which installs are pinned
pins() { ( set +u; REPO_REF="$1"; REPO_COMMIT="$2"; unset MELORIN_PINNED; eval "$(sed -n '/^  # --commit, or a ref that is not a release/,/^  fi$/p' "$SRC/get.sh")"; echo "${MELORIN_PINNED:-0}" ); }
eq "$(pins '' '')$(pins main '')$(pins v0.2.0 '')$(pins feat/x '')$(pins v0.2.0 0123)" "00011" "only --commit or a non-release ref pins"
echo "version tests passed"
