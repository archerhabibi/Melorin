#!/usr/bin/env python3
"""Drive melorin.sh through a pseudo-terminal. Run only by scripts/test_menu.sh, inside its sandbox container."""

import fcntl
import hashlib
import os
import pty
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import termios
import time

if os.environ.get("MELORIN_MENU_SANDBOX") != "1" or not os.path.exists("/.dockerenv"):
    sys.exit("refusing to run outside the sandbox container (use scripts/test_menu.sh)")
if os.path.exists("/var/run/docker.sock") or shutil.which("docker"):
    sys.exit("refusing to run: a real docker is reachable")

APP = "/tmp/app"
HARNESS = "/tmp/ui_harness.sh"
CALLS = "/tmp/docker.calls"
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b[()][A-Z0-9]|\x1b[=>78]")

FAKE_DOCKER = """#!/usr/bin/env bash
printf '%s\\n' "$*" >>/tmp/docker.calls
if [ -s /tmp/fail ] && [[ "$*" == *"$(cat /tmp/fail)"* ]]; then exit 1; fi
case "$*" in
  *"ps --status running --services"*) cat /tmp/running 2>/dev/null ;;
  *"config --services"*) printf 'postgres\\nmigrate\\napi\\nworker\\ncaddy\\n' ;;
  *" logs "*) [ ! -e /tmp/follow ] || { echo FOLLOWING; exec sleep 30; } ;;
  *"restore status"*) printf '{\\n  "phase": "none"\\n}\\n' ;;
  *"restore plan"*) printf '{\\n  "backup": "melorin-20261201T020000Z.mbk.age",\\n  "rows_total": 5\\n}\\n' ;;
  *"ps -a --format"*) cat /tmp/states 2>/dev/null ;;
  *"melorin.backup list"*) cat /tmp/list 2>/dev/null ;;
  *"exec -T backup sh -c"*) cat /tmp/backups 2>/dev/null ;;
  *"config --format json"*) printf '{\\n  "name": "melorin"\\n}\\n' ;;
  *"exec -T api python -") cat >/dev/null; printf 'HTTP 200\\n{"database": "ok", "redis": "ok"}\\n' ;;
  *" ps"*) printf 'SERVICE STATE\\napi running\\n' ;;
esac
exit 0
"""
FAKE_CURL = """#!/usr/bin/env bash
exit 7
"""


# ui.sh on its own, with the real fold_digits of melorin.sh and the same INT trap
UI_HARNESS = r"""#!/usr/bin/env bash
set -uo pipefail
APP=/tmp/app
info() { printf '>> %s\n' "$*"; }
ok()   { printf ' OK %s\n' "$*"; }
warn() { printf ' !! %s\n' "$*" >&2; }
err()  { printf ' XX %s\n' "$*" >&2; }
eval "$(sed -n '/^fold_digits() {/p' "$APP/melorin.sh")"
. "$APP/scripts/lib/ui.sh"
trap ':' INT
trap ui_restore EXIT
ui_init
case "${1:-menu}" in
  menu)
    while true; do
      ui_head_clear
      ui_head "$CB" "Melorin v0.4.0" "$CG" "   $UI_DOT running"
      ui_head "$CD" "store shop.example.com $UI_SEP admin admin.example.com $UI_SEP backup 3h ago"
      ui_menu main Quit "1|Status & health|what is running|Overview" "2|Logs|follow the logs of a service|" \
        "3|Services|start, stop, restart|Manage" "d|Danger zone|remove Melorin|Help" || break
      echo "PICKED=$UI_CHOICE"
      read -r -p "again> " _ || break
    done
    echo "LEFT=$UI_CHOICE" ;;
  confirm)
    if ui_type_to_confirm DELETE; then rc=0; echo CONFIRMED; else rc=1; echo REFUSED; fi
    ui_result "$rc"; echo END ;;
  result) ui_result 0; ui_result 3; ui_result 4 "Try the Doctor."; echo END ;;
esac
"""


def sh(*args, cwd=None):
    subprocess.run(args, cwd=cwd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def git(*args, cwd=APP):
    sh("git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "init.defaultBranch=main", *args, cwd=cwd)


def setup():
    os.makedirs("/tmp/bin")
    for name, body in (("docker", FAKE_DOCKER), ("curl", FAKE_CURL)):
        with open(f"/tmp/bin/{name}", "w") as f:
            f.write(body)
        os.chmod(f"/tmp/bin/{name}", 0o755)
    with open(HARNESS, "w") as f:
        f.write(UI_HARNESS)
    shutil.copytree("/src", APP, ignore=shutil.ignore_patterns(".git", "node_modules", ".env", "var", "secrets"))
    with open(f"{APP}/.gitignore", "a") as f:
        f.write("\n.env\nvar/\n")
    git("init", "-q")
    git("add", "-A")
    git("commit", "-qm", "release")
    git("tag", "v0.4.0")
    git("clone", "-q", "--bare", APP, "/tmp/origin.git", cwd="/tmp")
    git("remote", "add", "origin", "/tmp/origin.git")


def reset(installed=True, running=("api", "worker", "caddy")):
    for p in (CALLS, f"{APP}/.env", "/tmp/backups", "/tmp/list", "/tmp/fail", "/tmp/follow", f"{APP}/secrets/backup/age-identity.txt"):
        if os.path.exists(p):
            os.remove(p)
    shutil.rmtree(f"{APP}/var", ignore_errors=True)
    with open("/tmp/running", "w") as f:
        f.write("".join(s + "\n" for s in running))
    with open("/tmp/states", "w") as f:  # what `compose ps -a` answers; the one-shot job has exited, as on a real server
        f.write("migrate|exited|\n" + "".join(f"{s}|{'running' if s in running else 'exited'}|\n" for s in ("api", "worker", "caddy")))
    if installed:
        with open(f"{APP}/.env", "w") as f:
            f.write(
                "MELORIN_DOMAIN=shop.example.com\nMELORIN_ADMIN_DOMAIN=admin.example.com\n"
                "MELORIN_BOOTSTRAP_ADMIN_EMAIL=ops@example.com\n"
            )


def calls():
    try:
        with open(CALLS) as f:
            return f.read()
    except FileNotFoundError:
        return ""


class Term:
    def __init__(self, *args, env=None, cols=80, rows=24, script=f"{APP}/melorin.sh"):
        full = {"PATH": "/tmp/bin:" + os.environ["PATH"], "HOME": "/root", "TERM": "xterm", "LANG": "C.UTF-8", **(env or {})}
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            # sized by the child before bash starts, so that the very first frame already sees the window
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
            os.execvpe("bash", ["bash", script, *args], full)
        self.buf = ""
        self.mark = 0
        self.status = None

    def _read(self, timeout):
        if not select.select([self.fd], [], [], timeout)[0]:
            return True
        try:
            data = os.read(self.fd, 65536)
        except OSError:
            return False
        if not data:
            return False
        self.buf += data.decode("utf-8", "replace")
        return True

    def screen(self):
        return ANSI.sub("", self.buf[self.mark :]).replace("\r", "")

    def expect(self, pattern, timeout=15):
        end = time.time() + timeout
        while time.time() < end:
            if re.search(pattern, self.screen()):
                return self.screen()
            if not self._read(0.1):
                break
        if re.search(pattern, self.screen()):
            return self.screen()
        raise AssertionError(f"did not see {pattern!r}; screen was:\n{self.screen()[-2000:]}")

    def send(self, text):
        if text == "\x03":
            time.sleep(0.3)  # a signal that lands between the prompt and read() is noticed late; no human is that fast
        self.mark = len(self.buf)
        os.write(self.fd, text.encode())

    def wait(self, timeout=15):
        end = time.time() + timeout
        while time.time() < end and self._read(0.1):
            pass
        while self.status is None and time.time() < end:
            pid, st = os.waitpid(self.pid, os.WNOHANG)
            if pid:
                self.status = os.waitstatus_to_exitcode(st)
            else:
                time.sleep(0.05)
        if self.status is None:
            os.kill(self.pid, signal.SIGKILL)
            os.waitpid(self.pid, 0)
            raise AssertionError(f"the process did not exit; screen was:\n{self.screen()[-2000:]}")
        return self.status


TESTS = []


def test(fn):
    TESTS.append(fn)
    return fn


# ---------------------------------------------------------------- the menu itself (melorin.sh)
FRAME = r"q (quit|back)"


def put(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def menu(env=None, **kw):
    t = Term(env=env, **kw)
    t.expect(r"Select: " if env and env.get("MELORIN_PLAIN") else FRAME)
    return t


def quit_menu(t, key="q"):
    t.send(key)
    assert t.wait() == 0


def pick(t, key, pattern=FRAME):
    t.send(key)
    return t.expect(pattern)


HOME = r"Status & health[\s\S]*q quit"


@test
def main_menu_renders_and_quits():
    for key in ("q", "0", "\x1b"):
        reset()
        t = menu()
        s = t.screen()
        for label in ("Status & health", "Logs", "Services", "Settings", "Web panel", "Update", "Backups", "Move server", "Doctor", "Danger zone"):
            assert label in s, label
        assert "Uninstall" not in s and "Resume" not in s, s
        assert "● running" in s and "store shop.example.com · admin admin.example.com" in s, s
        quit_menu(t, key)


@test
def main_menu_header_tells_running_degraded_stopped_and_paused():
    for running, want in ((("api", "worker", "caddy"), "running"), (("api", "caddy"), "degraded"), (("worker",), "degraded"), ((), "stopped")):
        reset(running=running)
        t = menu()
        assert f"● {want}" in t.screen(), (running, t.screen())
        quit_menu(t)
    reset()
    put(f"{APP}/var/paused", "paused_at=2026-01-01T00:00:00Z\n")
    t = menu()
    s = t.screen()
    assert "● paused" in s and "PAUSED" in s and "Resume" in s, s
    quit_menu(t)


@test
def main_menu_shows_the_age_of_the_last_backup():
    three_hours_old = time.strftime("melorin-%Y%m%dT%H%M%SZ.mbk.age\n", time.gmtime(time.time() - 3 * 3600))
    for names, want in (("", "no backup yet"), (three_hours_old, "backup 3h ago")):
        reset()
        put("/tmp/backups", names)
        t = menu()
        assert want in t.screen(), (names, t.screen())
        quit_menu(t)


@test
def main_menu_never_waits_for_the_network():
    reset()
    git("remote", "set-url", "origin", "ssh://git@example.invalid/x.git")
    try:
        start = time.time()
        t = menu(env={"GIT_SSH_COMMAND": "sleep 20"})
        assert time.time() - start < 4, time.time() - start
        quit_menu(t)
    finally:
        git("remote", "set-url", "origin", "/tmp/origin.git")


@test
def main_menu_shows_the_update_the_last_check_found():
    reset()
    put(f"{APP}/var/latest-release", f"{int(time.time())} v9.9.9 {'a' * 40}\n")
    t = menu()
    assert "update: v9.9.9" in t.screen(), t.screen()
    quit_menu(t)


@test
def main_menu_when_not_installed():
    reset(installed=False)
    t = menu()
    s = t.screen()
    assert "not installed" in s and "Install" in s and "Move here" in s and "Doctor" in s, s
    assert "Status & health" not in s and "Services" not in s, s
    quit_menu(t)


@test
def main_menu_plain_mode():
    reset()
    t = menu(env={"MELORIN_PLAIN": "1"})
    pick(t, "\n", r"Select: ")
    pick(t, "10\n", r"Invalid choice: 10[\s\S]*Select: ")
    pick(t, "۸\n", r"Move away[\s\S]*Select: ")
    pick(t, "q\n", r"Status & health[\s\S]*Select: ")
    quit_menu(t, "q\n")
    assert "\x1b[H" not in t.buf


@test
def main_menu_fits_a_phone_and_80x24():
    for cols, rows in ((80, 24), (50, 24)):
        reset()
        t = menu(cols=cols, rows=rows)
        s = t.screen()
        lines = s.rstrip("\n").split("\n")
        assert len(lines) <= rows - 1 and max(map(len, lines)) <= cols - 1, (cols, s)
        assert "admin.example.com" in s and "Danger zone" in s and "q quit" in s, (cols, s)
        quit_menu(t)


@test
def status_and_doctor_report_and_come_back():
    for key, title in (("1", "Melorin status"), ("9", "Melorin doctor")):
        reset()
        t = menu()
        s = pick(t, key, r"Press Enter")
        assert title in s and "Finished." not in s, s
        pick(t, "\r", HOME)
        quit_menu(t)


@test
def logs_follows_all_or_one_service():
    reset()
    t = menu()
    s = pick(t, "2")
    assert "All services" in s and "postgres" in s and "migrate" not in s, s
    pick(t, "a", r"Press Enter")
    assert "logs --tail=150 -f\n" in calls(), calls()
    pick(t, "\r")
    pick(t, "1", r"Press Enter")
    assert "logs --tail=150 -f postgres\n" in calls(), calls()
    pick(t, "\r")
    pick(t, "q", HOME)
    quit_menu(t)


def services(t=None):
    t = t or menu()
    pick(t, "3", r"Repair[\s\S]*q back")
    return t


def done(t, back=r"Repair[\s\S]*q back"):
    pick(t, "\r", back)


def leave_services(t):
    pick(t, "q", HOME)
    quit_menu(t)


@test
def stop_needs_the_typed_word_and_default_is_no():
    for typed in ("\n", "y\n", "stop\n", "\x03", "\x04"):
        reset()
        t = services()
        s = pick(t, "4", r"Type STOP to continue")
        assert "offline" in s, s
        s = pick(t, typed, r"Press Enter")
        assert "nothing was changed" in s and "FAILED" not in s and "Finished" not in s, (typed, s)
        assert " stop\n" not in calls(), calls()
        done(t)
        leave_services(t)
    reset()
    t = services()
    pick(t, "4", r"Type STOP to continue")
    s = pick(t, "STOP\n", r"Press Enter")
    assert "Finished." in s and " stop\n" in calls(), (s, calls())
    done(t)
    leave_services(t)


@test
def services_list_start_and_restart():
    reset()
    t = services()
    s = t.screen()
    assert "● running" in s and "Start / apply" in s, s
    s = pick(t, "1", r"Press Enter")
    assert "SERVICE STATE" in s and "ps --format table {{.Service}}" in calls(), (s, calls())
    done(t)
    s = pick(t, "2", r"Press Enter")
    assert "Finished." in s and " up -d\n" in calls(), (s, calls())
    done(t)
    pick(t, "3", r"All services[\s\S]*q back")
    s = pick(t, "a", r"Press Enter")
    assert "Finished." in s and " restart\n" in calls(), (s, calls())
    done(t)
    pick(t, "3", r"All services[\s\S]*q back")
    pick(t, "1", r"Press Enter")
    assert " restart postgres\n" in calls(), calls()
    done(t)
    pick(t, "3", r"All services[\s\S]*q back")
    pick(t, "q", r"Repair[\s\S]*q back")  # back from the picker does nothing
    leave_services(t)


@test
def a_failed_action_says_so_and_the_menu_stays():
    reset()
    put("/tmp/fail", "up -d")
    t = services()
    s = pick(t, "2", r"Press Enter")
    assert "FAILED (code 1)" in s and "Finished" not in s, s
    done(t)
    leave_services(t)


@test
def repair_asks_first():
    reset()
    t = services()
    pick(t, "5", r"Re-run the installer[\s\S]*\[y/N\]")
    s = pick(t, "\n", r"Press Enter")
    assert "FAILED" not in s and "Finished" not in s, s
    assert " up " not in calls(), calls()
    done(t)
    leave_services(t)


def env_file():
    with open(f"{APP}/.env") as f:
        return f.read()


SETTINGS = r"Edit \.env file[\s\S]*q back"
WEB = r"IP allowlist off[\s\S]*q back"


def open_screen(key, frame):
    t = menu()
    pick(t, key, frame)
    return t


def back_home(t):
    pick(t, "q", HOME)
    quit_menu(t)


@test
def settings_shows_the_values_and_every_question_can_be_given_up():
    reset()
    before = env_file()
    t = open_screen("4", SETTINGS)
    s = t.screen()
    for want in ("shop.example.com", "admin.example.com", "bot token not set", "admin ID  not set"):
        assert want in s, (want, s)
    for key, prompt in (("1", "New bot token"), ("2", "Numeric Telegram ID"), ("3", "New store domain"), ("4", "New admin domain")):
        for typed in ("\n", "\x03", "\x04"):
            pick(t, key, prompt)
            s = pick(t, typed, r"Press Enter")
            assert "FAILED" not in s and "Finished" not in s, (key, typed, s)
            pick(t, "\r", SETTINGS)
    assert env_file() == before and " up " not in calls(), calls()
    back_home(t)


@test
def settings_saves_a_bot_token_without_showing_it():
    reset()
    token = "123456789:" + "Ab1" * 12
    t = open_screen("4", SETTINGS)
    pick(t, "1", r"New bot token")
    pick(t, token + "\n", r"Apply now")
    s = pick(t, "n\n", r"Press Enter")
    assert "Not applied yet" in s and "Start / apply" in s, s
    assert token not in t.buf and f"MELORIN_TELEGRAM_TOKEN={token}\n" in env_file(), env_file()
    pick(t, "\r", r"bot token set[\s\S]*" + SETTINGS)
    back_home(t)


@test
def settings_changes_a_domain_and_applies_it():
    reset()
    t = open_screen("4", SETTINGS)
    pick(t, "3", r"New store domain")
    s = pick(t, "admin.example.com\n", r"Press Enter")
    assert "different domains" in s and "FAILED" in s and "MELORIN_DOMAIN=shop.example.com\n" in env_file(), s
    pick(t, "\r", SETTINGS)
    pick(t, "3", r"New store domain")
    pick(t, "new.example.com\n", r"Apply now")
    s = pick(t, "\n", r"Press Enter")
    assert "Applied." in s and "up -d --force-recreate" in calls(), (s, calls())
    assert "MELORIN_DOMAIN=new.example.com\n" in env_file(), env_file()
    pick(t, "\r", r"store     new\.example\.com[\s\S]*" + SETTINGS)
    back_home(t)


@test
def settings_edits_the_env_file_and_asks_only_after_a_change():
    reset()
    t = menu(env={"EDITOR": "true"})
    pick(t, "4", SETTINGS)
    s = pick(t, "5", r"Press Enter")
    assert "was not changed" in s and "Apply now" not in s, s
    pick(t, "\r", SETTINGS)
    back_home(t)


@test
def web_panel_checks_health_and_guards_the_allowlist():
    reset()
    t = open_screen("5", WEB)
    assert "https://shop.example.com" in t.screen() and "ops@example.com" in t.screen(), t.screen()
    s = pick(t, "1", r"Press Enter")
    assert "HTTP 200" in s, s
    pick(t, "\r", WEB)
    pick(t, "3", r"Disable the admin IP allowlist\? \[y/N\]")
    pick(t, "\n", r"Press Enter")
    assert "disable-admin-ip-allowlist" not in calls(), calls()
    pick(t, "\r", WEB)
    pick(t, "3", r"\[y/N\]")
    s = pick(t, "y\n", r"Press Enter")
    assert "Finished." in s and "disable-admin-ip-allowlist" in calls(), (s, calls())
    pick(t, "\r", WEB)
    pick(t, "2", r"Press Enter")
    assert "reset-admin-password ops@example.com" in calls(), calls()
    pick(t, "\r", WEB)
    back_home(t)


@test
def ctrl_c_during_the_install_questions_cancels_the_install():
    reset(installed=False)
    t = menu(env={"MELORIN_FORCE": "1"})
    pick(t, "1", r"1\) Store \(sales site\) domain")
    s = pick(t, "\x03", r"Press Enter")
    assert "FAILED" not in s and "Admin panel domain" not in s, s
    assert not os.path.exists(f"{APP}/.env")
    pick(t, "\r", r"Move here[\s\S]*q quit")
    quit_menu(t)


@test
def a_failed_install_names_the_entry_that_tries_again():
    for wrote_env, entry in ((False, "choose Install again"), (True, "choose Services -> Repair")):
        reset(installed=False)
        copy = f"/tmp/installing-{int(wrote_env)}"
        shutil.rmtree(copy, ignore_errors=True)
        shutil.copytree(APP, copy)
        write = 'echo MELORIN_DOMAIN=shop.example.com >"$APP_DIR/.env"\n' if wrote_env else ""
        put(f"{copy}/scripts/install_server.sh", f"#!/usr/bin/env bash\n{write}exit 1\n")
        t = Term(script=f"{copy}/melorin.sh", env={"MELORIN_FORCE": "1", "MELORIN_LOG_FILE": f"{copy}/install.log"})
        t.expect(FRAME)
        pick(t, "1", r"1\) Store \(sales site\) domain")
        for answer, then in (
            ("shop.example.com", r"2\) Admin panel domain"),
            ("admin.example.com", r"3\) Admin e-mail"),
            ("owner@example.com", r"4\) Telegram bot token"),
            ("", r"5\) Numeric Telegram ID"),
            ("", r"6\) Store name"),
            ("", r"Start the installation\?"),
        ):
            pick(t, answer + "\n", then)
        s = pick(t, "y\n", r"Press Enter")
        assert "FAILED" in s and entry in s, s
        pick(t, "\r", r"q quit")
        quit_menu(t)


BACKUPS = r"Backup key[\s\S]*q back"
KEY_SCREEN = r"Remove from server[\s\S]*q back"
IDENTITY = "AGE-SECRET-KEY-1TEST\n"


@test
def backups_screen_shows_age_and_key_state_and_runs_its_actions():
    reset()
    put("/tmp/backups", "melorin-20261201T020000Z.mbk.age\n")
    t = open_screen("7", BACKUPS)
    s = t.screen()
    assert "key: MISSING" in s and re.search(r"backup \d+[mhd] ago", s), s
    assert "Export" not in s and "Move from" not in s, s  # both live under "Move server"
    pick(t, "2", r"Press Enter")
    assert "melorin.backup list" in calls(), calls()
    pick(t, "\r", BACKUPS)
    back_home(t)


@test
def backup_list_folds_on_a_narrow_terminal_only():
    row = "melorin-20261201T020000Z.mbk.age  2026-12-01 02:00Z  pre-restore  300.3 KiB  rev=0004_store_logos  pinned"
    for cols in (80, 50):
        reset()
        put("/tmp/list", row + "\n")
        t = menu(cols=cols)
        pick(t, "7", r"q back")
        s = pick(t, "2", r"Press Enter")
        shown = [x for x in s.split("\n") if "melorin-" in x or "2026-12-01" in x or "rev=" in x]
        assert "melorin-20261201T020000Z.mbk.age\n" in s and "rev=0004_store_logos pinned" in s, (cols, s)
        assert max(map(len, shown)) < cols, (cols, shown)
        pick(t, "\r", r"q back")
        pick(t, "q", r"q quit")
        quit_menu(t)
    # a pipe (scripts, grep) still gets the engine's own one line per backup
    out = subprocess.run(["bash", f"{APP}/melorin.sh", "backup", "list"], capture_output=True, text=True, timeout=30,
                         env={**os.environ, "PATH": "/tmp/bin:" + os.environ["PATH"]}, start_new_session=True)
    assert out.returncode == 0 and row in out.stdout, (out.returncode, out.stdout, out.stderr)


@test
def containers_table_drops_a_column_on_a_phone():
    for cols, fmt in ((80, r"table {{.Service}}\t{{.State}}\t{{.Status}}"), (50, r"table {{.Service}}\t{{.Status}}")):
        reset()
        t = menu(cols=cols)
        pick(t, "3", r"Repair[\s\S]*q back")
        pick(t, "1", r"Press Enter")
        assert f"ps --format {fmt}\n" in calls(), (cols, calls())
        pick(t, "\r", r"Repair[\s\S]*q back")
        pick(t, "q", r"q quit")
        quit_menu(t)


@test
def restore_is_given_up_with_ctrl_c_ctrl_d_q_or_at_the_typed_word():
    reset()
    put(f"{APP}/secrets/backup/age-identity.txt", IDENTITY)
    t = open_screen("7", BACKUPS)
    for typed in ("\x03", "\x04", "q\n"):
        pick(t, "4", r"or q to cancel")
        s = pick(t, typed, r"Press Enter")
        assert "FAILED" not in s and "Finished" not in s, (typed, s)
        pick(t, "\r", BACKUPS)
    assert "restore" not in calls(), calls()
    for typed in ("\x03", "restore\n"):  # only the exact word goes on
        pick(t, "4", r"or q to cancel")
        pick(t, "\n", r"Type RESTORE to continue")
        s = pick(t, typed, r"Press Enter")
        assert "nothing changed" in s and "FAILED" not in s, (typed, s)
        pick(t, "\r", BACKUPS)
    assert "restore apply" not in calls() and " stop" not in calls(), calls()
    back_home(t)


@test
def backup_key_screen_confirms_a_copy_and_gives_up_cleanly():
    reset()
    put(f"{APP}/secrets/backup/age-identity.txt", IDENTITY)
    sha = hashlib.sha256(IDENTITY.encode()).hexdigest()
    t = open_screen("7", BACKUPS)
    assert "no off-server copy confirmed" in t.screen(), t.screen()
    pick(t, "5", KEY_SCREEN)
    for key, prompt in (("2", r"sha256 of YOUR copy"), ("3", r"Show the key now")):
        pick(t, key, prompt)
        s = pick(t, "\x03", r"Press Enter")
        assert "FAILED" not in s and "AGE-SECRET-KEY" not in s, s
        pick(t, "\r", KEY_SCREEN)
    pick(t, "4", r"Press Enter")  # not confirmed yet: the key stays
    assert os.path.exists(f"{APP}/secrets/backup/age-identity.txt")
    pick(t, "\r", KEY_SCREEN)
    pick(t, "2", r"sha256 of YOUR copy")
    s = pick(t, sha[:8] + "\n", r"Press Enter")
    assert "Recorded" in s, s
    pick(t, "\r", r"copy is confirmed[\s\S]*" + KEY_SCREEN)
    pick(t, "q", BACKUPS)
    back_home(t)


@test
def update_is_not_started_by_ctrl_c_or_ctrl_d():
    for key in ("\x03", "\x04"):
        reset()
        git("remote", "set-url", "origin", "/tmp/nowhere.git")  # nothing newer is known: the question defaults to yes
        try:
            t = menu()
            pick(t, "6", r"Update now .*\[Y/n\]")
            s = pick(t, key, r"Press Enter")
            assert "Finished" not in s and "FAILED" not in s, s
            assert " build" not in calls() and "alembic" not in calls(), calls()
            pick(t, "\r", HOME)
            quit_menu(t)
        finally:
            git("remote", "set-url", "origin", "/tmp/origin.git")


@test
def uninstall_is_in_the_danger_zone_and_needs_the_word():
    for typed in ("\n", "delete\n", "y\n", "\x03", "\x04"):
        reset()
        t = menu()
        pick(t, "d")
        pick(t, "1", r"Type DELETE to continue")
        s = pick(t, typed, r"Press Enter")
        assert "nothing was changed" in s and "FAILED" not in s and "Finished" not in s, (typed, s)
        assert " down " not in calls() and os.path.exists(f"{APP}/melorin.sh"), calls()
        pick(t, "\r")
        pick(t, "q", HOME)
        quit_menu(t)


@test
def uninstall_removes_the_install_and_keeps_the_certificates():  # with the fake docker, on a throw-away copy
    reset()
    copy = "/tmp/doomed"
    shutil.copytree(APP, copy)
    t = Term(script=f"{copy}/melorin.sh")
    t.expect(FRAME)
    pick(t, "d")
    s = pick(t, "1", r"Type DELETE to continue")
    assert "This removes Melorin" in s and "TLS certificates are KEPT" in s, s
    t.send("DELETE\n")
    assert t.wait() == 0
    assert not os.path.exists(copy)
    assert "down --rmi local --remove-orphans" in calls() and "volume ls" in calls(), calls()


# ---------------------------------------------------------------- actions run from the screens
MOVE = r"Move here[\s\S]*q back"


def throwaway_copy(name):  # for actions that change the checkout itself
    path = f"/tmp/{name}"
    shutil.rmtree(path, ignore_errors=True)
    shutil.copytree(APP, path)
    return path


@test
def logs_stops_following_on_ctrl_c_and_the_menu_stays():
    reset()
    put("/tmp/follow", "")
    t = menu()
    pick(t, "2")
    pick(t, "a", r"FOLLOWING")
    pick(t, "\x03", r"Press Enter")
    pick(t, "\r")
    pick(t, "q", HOME)
    quit_menu(t)


@test
def resume_from_the_menu_starts_the_held_jobs():
    reset(running=("api", "caddy"))
    put(f"{APP}/var/paused", "paused_at=2026-01-01T00:00:00Z\n")
    t = menu()
    s = pick(t, "r", r"Press Enter")
    assert "Resumed" in s and "Finished." in s, s
    assert "up -d --remove-orphans" in calls() and not os.path.exists(f"{APP}/var/paused"), calls()
    s = pick(t, "\r", HOME)
    assert "PAUSED" not in s, s
    quit_menu(t)


@test
def update_ahead_of_the_release_says_it_follows_the_branch():
    reset()
    copy = throwaway_copy("ahead")
    git("commit", "-q", "--allow-empty", "-m", "past the release", cwd=copy)
    git("update-ref", "refs/remotes/origin/main", "HEAD", cwd=copy)
    t = Term(script=f"{copy}/melorin.sh")
    t.expect(FRAME)
    s = pick(t, "6", r"\[y/N\]")
    assert "newest commit of 'main'" in s and "Rebuild the current version" not in s, s
    pick(t, "\n", r"Press Enter")
    assert " build" not in calls(), calls()
    pick(t, "\r", HOME)
    quit_menu(t)


def copy_with_a_newer_release(name):  # a throw-away checkout whose remote has published v0.4.1
    copy, origin, rel = throwaway_copy(name), "/tmp/newer.git", "/tmp/release"
    for path in (origin, rel):
        shutil.rmtree(path, ignore_errors=True)
    shutil.copytree("/tmp/origin.git", origin)
    git("clone", "-q", origin, rel, cwd="/tmp")
    with open(f"{rel}/scripts/lib/menu.sh", encoding="utf-8") as f:
        body = f.read()
    put(f"{rel}/scripts/lib/menu.sh", body.replace("containers, API, disk", "from the new release"))
    git("commit", "-qam", "next", cwd=rel)
    git("tag", "v0.4.1", cwd=rel)
    git("push", "-q", "origin", "HEAD", "v0.4.1", cwd=rel)
    git("remote", "set-url", "origin", origin, cwd=copy)
    return copy


@test
def update_from_the_menu_starts_the_menu_of_the_new_release():
    reset()
    copy = copy_with_a_newer_release("upgrading")
    t = Term(script=f"{copy}/melorin.sh", env={"MELORIN_SKIP_PRE_UPDATE_BACKUP": "1"})
    t.expect(FRAME)
    s = pick(t, "6", r"\[Y/n\]")
    assert "v0.4.1" in s, s
    s = pick(t, "\n", r"Press Enter")
    assert "Updated to v0.4.1" in s and "Finished." in s, s
    s = pick(t, "\r", r"from the new release[\s\S]*q quit")
    assert "Melorin v0.4.1" in s, s
    quit_menu(t)


@test
def a_failed_update_claims_a_backup_only_when_one_was_taken():
    # do_update builds first and takes the backup after: a failed build leaves no fresh restore point
    for fail, skip, taken in (("build", "0", False), ("backup_run", "0", False), ("alembic", "0", True), ("alembic", "1", False)):
        reset()
        copy = throwaway_copy("failing-update")
        put("/tmp/fail", fail)
        t = Term(script=f"{copy}/melorin.sh", env={"MELORIN_SKIP_PRE_UPDATE_BACKUP": skip})
        t.expect(FRAME)
        pick(t, "6", r"\[y/N\]")
        s = pick(t, "y\n", r"Press Enter")
        assert "FAILED" in s and "choose Update again" in s, s
        assert ("pre-update backup is in Backups" in s) == taken, (fail, skip, s)
        assert ("No pre-update backup was taken" in s) != taken, (fail, skip, s)
        pick(t, "\r", HOME)
        quit_menu(t)


@test
def a_failed_update_is_not_called_up_to_date_and_is_offered_again():
    reset()
    copy = copy_with_a_newer_release("unfinished")
    old = subprocess.check_output(["git", "-C", copy, "rev-parse", "HEAD"], text=True).strip()[:9]
    note = f"{copy}/var/update-unfinished"
    put("/tmp/fail", "alembic")
    t = Term(script=f"{copy}/melorin.sh", env={"MELORIN_SKIP_PRE_UPDATE_BACKUP": "1"}, cols=50)
    t.expect(FRAME)
    pick(t, "6", r"\[Y/n\]")
    s = pick(t, "\n", r"Press Enter")
    assert "FAILED" in s and old in s and os.path.exists(note), s
    s = pick(t, "\r", HOME)
    assert "UPDATE UNFINISHED" in s and "up to date" not in s, s
    # a second failure must still name the code the containers run, not the commit of the first attempt
    s = pick(t, "6", r"did not finish[\s\S]*\[Y/n\]")
    s = pick(t, "\n", r"Press Enter")
    assert f"checkout --detach {old}" in s, s
    pick(t, "\r", HOME)
    status, out = run("version", script=f"{copy}/melorin.sh", fresh=False)
    assert status == 0 and "did not finish" in out, out
    os.remove("/tmp/fail")
    pick(t, "6", r"did not finish[\s\S]*\[Y/n\]")
    s = pick(t, "\n", r"Press Enter")
    assert "Updated to v0.4.1" in s and not os.path.exists(note), s
    s = pick(t, "\r", r"Melorin v0\.4\.1[\s\S]*q quit")
    assert "up to date" in s and "UNFINISHED" not in s, s
    quit_menu(t)


@test
def repair_runs_the_installer_again_on_yes():
    reset()
    copy = throwaway_copy("repairing")
    put(f"{copy}/scripts/install_server.sh", "#!/usr/bin/env bash\necho STUB-INSTALLER-RAN\n")
    t = Term(script=f"{copy}/melorin.sh")
    t.expect(FRAME)
    pick(t, "3", r"Repair[\s\S]*q back")
    pick(t, "5", r"Re-run the installer[\s\S]*\[y/N\]")
    s = pick(t, "y\n", r"Press Enter")
    assert "STUB-INSTALLER-RAN" in s and "Finished." in s, s
    done(t)
    leave_services(t)


@test
def backups_screen_makes_and_verifies_a_backup():
    reset()
    put(f"{APP}/secrets/backup/age-identity.txt", IDENTITY)
    t = open_screen("7", BACKUPS)
    s = pick(t, "1", r"Press Enter")
    assert "Finished." in s and "melorin.worker.backup_run --kind manual" in calls(), (s, calls())
    pick(t, "\r", BACKUPS)
    s = pick(t, "3", r"Press Enter")
    assert "Finished." in s and "melorin.backup verify latest --identity -" in calls(), (s, calls())
    pick(t, "\r", BACKUPS)
    back_home(t)


@test
def backup_key_is_shown_only_on_yes_and_removed_only_with_its_sha256():
    reset()
    key = f"{APP}/secrets/backup/age-identity.txt"
    put(key, IDENTITY)
    sha = hashlib.sha256(IDENTITY.encode()).hexdigest()
    t = open_screen("7", BACKUPS)
    pick(t, "5", KEY_SCREEN)
    pick(t, "2", r"sha256 of YOUR copy")
    s = pick(t, "\n", r"Press Enter")  # Enter gives up
    assert "FAILED" not in s and "Finished" not in s, s
    pick(t, "\r", KEY_SCREEN)
    pick(t, "3", r"Show the key now")
    s = pick(t, "y\n", r"Press Enter")
    assert IDENTITY.strip() in s, s
    pick(t, "\r", KEY_SCREEN)
    pick(t, "2", r"sha256 of YOUR copy")
    pick(t, sha[:8] + "\n", r"Press Enter")
    pick(t, "\r", KEY_SCREEN)
    pick(t, "4", r"To delete it")
    s = pick(t, "\n", r"Press Enter")
    assert os.path.exists(key) and "FAILED" not in s, s
    pick(t, "\r", KEY_SCREEN)
    pick(t, "4", r"To delete it")
    s = pick(t, sha[:8] + "\n", r"Press Enter")
    assert not os.path.exists(key) and "Finished." in s, s
    pick(t, "\r", r"removed from this server[\s\S]*" + KEY_SCREEN)
    pick(t, "q", BACKUPS)
    back_home(t)


@test
def settings_saves_the_admin_id_typed_in_persian_digits_and_the_admin_domain():
    reset()
    t = open_screen("4", SETTINGS)
    pick(t, "2", r"Numeric Telegram ID")
    s = pick(t, "۱۲۳۴۵۶۷۸۹\n", r"Press Enter")
    assert "Finished." in s and "set-admin-telegram ops@example.com 123456789" in calls(), (s, calls())
    assert "MELORIN_BOOTSTRAP_ADMIN_TELEGRAM_ID=123456789\n" in env_file(), env_file()
    pick(t, "\r", r"admin ID  123456789[\s\S]*" + SETTINGS)
    pick(t, "4", r"New admin domain")
    pick(t, "panel.example.com\n", r"Apply now")
    pick(t, "n\n", r"Press Enter")
    assert "MELORIN_ADMIN_DOMAIN=panel.example.com\n" in env_file(), env_file()
    pick(t, "\r", r"admin     panel\.example\.com[\s\S]*" + SETTINGS)
    back_home(t)


@test
def settings_offers_to_apply_after_the_env_file_was_edited():
    reset()
    put("/tmp/bin/fake-editor", '#!/usr/bin/env bash\necho EXTRA=1 >>"$1"\n')
    os.chmod("/tmp/bin/fake-editor", 0o755)
    t = menu(env={"EDITOR": "/tmp/bin/fake-editor"})
    pick(t, "4", SETTINGS)
    pick(t, "5", r"Apply now")
    s = pick(t, "\n", r"Press Enter")
    assert "Applied." in s and "up -d --force-recreate" in calls(), (s, calls())
    pick(t, "\r", SETTINGS)
    back_home(t)


@test
def move_questions_can_be_given_up_without_a_result():
    reset()
    put(f"{APP}/secrets/backup/age-identity.txt", IDENTITY)
    t = open_screen("8", MOVE)
    for key, prompt, answers in (("2", r"q = stop\): ", ("q\n", "\x03", "\x04")), ("1", r"Stop this server now\? \[y/N\]", ("\x03", "\x04"))):
        for typed in answers:
            pick(t, key, prompt)
            s = pick(t, typed, r"Press Enter")
            assert "FAILED" not in s and "Finished" not in s, (key, typed, s)
            pick(t, "\r", MOVE)
    # a bare backup file without its key: the key question can be given up too
    put("/tmp/lone/melorin-20261201T020000Z.mbk.age", "x\n")
    os.remove(f"{APP}/secrets/backup/age-identity.txt")
    pick(t, "2", r"q = stop\): ")
    pick(t, "/tmp/lone/melorin-20261201T020000Z.mbk.age\n", r"old key file \(q = stop\): ")
    s = pick(t, "q\n", r"Press Enter")
    assert "FAILED" not in s and "Finished" not in s, s
    pick(t, "\r", MOVE)
    assert " stop " not in calls() and "backup_run" not in calls(), calls()
    back_home(t)


# ---------------------------------------------------------------- the commands (melorin <command>)
def run(*args, installed=True, env=None, script=f"{APP}/melorin.sh", fresh=True):
    """One command on a terminal -> (exit status, everything it printed)."""
    if fresh:
        reset(installed=installed)
    t = Term(*args, env=env, cols=200, script=script)
    status = t.wait(60)
    return status, t.screen()


def commands_of_the_dispatch():
    with open(f"{APP}/melorin.sh", encoding="utf-8") as f:
        body = f.read().split('case "$cmd" in\n', 1)[1]
    return [m.group(1) for m in re.finditer(r"^  ([a-z]+)[)|]", body, re.M)]


@test
def cli_help_lists_every_command_and_fits_80_columns():
    commands = commands_of_the_dispatch()
    assert {"menu", "install", "apply", "restart", "logs", "help"} <= set(commands), commands
    for arg in ("help", "-h", "--help"):
        status, out = run(arg)
        assert status == 0, (arg, out)
        for command in commands:
            if command not in ("menu", "help"):
                assert f"melorin {command}" in out, (command, out)
        assert max(len(line) for line in out.split("\n")) <= 80, out


@test
def cli_unknown_command_shows_the_help_and_fails():
    status, out = run("frobnicate")
    assert status == 2 and "Unknown command: frobnicate" in out and "melorin apply" in out, out


@test
def cli_version_asks_docker_nothing():
    for arg in ("version", "--version", "-V"):
        status, out = run(arg)
        assert status == 0 and "v0.4.0" in out, (arg, out)
        assert "compose" not in calls(), calls()


@test
def cli_status_and_doctor_change_nothing():
    status, out = run("status")
    assert status == 0 and "Melorin status" in out and "https://shop.example.com" in out, out
    seen = calls()
    status, out = run("doctor")
    assert "Melorin doctor" in out and "read-only" in out and "problem(s)" in out and status != 0, out
    for done in (seen, calls()):
        assert not re.search(r"\b(up|down|restart|stop|build|rm)\b", done.replace("run --rm", "")), done


@test
def cli_panel_opens_the_web_panel_screen():
    reset()
    t = Term("panel")
    t.expect(r"Health check[\s\S]*q back")
    quit_menu(t)


@test
def cli_restart_takes_all_or_one_service():
    status, out = run("restart")
    assert status == 0 and re.search(r"compose .* restart$", calls(), re.M), calls()
    status, out = run("restart", "api")
    assert status == 0 and re.search(r"compose .* restart api$", calls(), re.M), calls()


@test
def cli_apply_recreates_what_changed_and_keeps_paused_jobs_down():
    status, out = run("apply")
    assert status == 0 and re.search(r"compose .* up -d$", calls(), re.M) and " restart" not in calls(), calls()
    reset()
    put(f"{APP}/var/paused", "paused_at=2026-01-01T00:00:00Z\n")
    status, out = run("apply", fresh=False)
    up = re.findall(r"compose .* up -d.*", calls())
    assert status == 0 and up and "api" in up[-1] and "worker" not in up[-1], calls()


@test
def cli_logs_follows_all_or_one_service():
    status, out = run("logs")
    assert status == 0 and re.search(r"logs --tail=150 -f$", calls(), re.M), calls()
    status, out = run("logs", "api")
    assert status == 0 and re.search(r"logs --tail=150 -f api$", calls(), re.M), calls()


@test
def cli_commands_say_when_nothing_is_installed():
    for args in (("status",), ("apply",), ("restart",), ("logs",), ("update",), ("panel",), ("domain", "show")):
        status, out = run(*args, installed=False)
        assert status == 1 and "Not installed yet." in out, (args, status, out)
        assert not re.search(r"\b(up|restart|logs|build)\b", calls()), (args, calls())


@test
def cli_install_and_update_refuse_bad_options():
    status, out = run("install", "--help", installed=False)
    assert status == 0 and "Usage: melorin install" in out, out
    for args in (("install", "--nope"), ("install", "--bot-token", "x"), ("update", "--bogus")):
        status, out = run(*args)
        assert status == 2, (args, status, out)
        assert "compose" not in calls(), calls()
    status, out = run("install", "--yes", "--force", "--domain", "nope", installed=False)
    assert status == 2 and "--domain: 'nope' is not a valid domain" in out, out
    assert not os.path.exists(f"{APP}/.env") and " up " not in calls(), calls()


@test
def cli_update_builds_migrates_then_starts():  # fake docker, throw-away copy; the pre-update backup is skipped here
    reset()
    copy = "/tmp/updating"
    shutil.rmtree(copy, ignore_errors=True)
    shutil.copytree(APP, copy)
    status, out = run("update", env={"MELORIN_SKIP_PRE_UPDATE_BACKUP": "1"}, script=f"{copy}/melorin.sh", fresh=False)
    done = calls()
    assert status == 0 and "Updated to v0.4.0" in out, (status, out, done)
    assert 0 <= done.find(" build") < done.find("alembic upgrade head") < done.find("up -d --remove-orphans"), done
    assert os.path.exists(f"{copy}/var/env.before-update"), out


# ---------------------------------------------------------------- ui.sh
BOTTOM = r"q (quit|back)"  # the last thing of a frame: once it is there, the frame is complete


def ui(mode="menu", **kw):
    t = Term(mode, script=HARNESS, **kw)
    if mode == "menu":
        t.expect(r"Select: " if is_plain(kw.get("env")) else BOTTOM)
    return t


def is_plain(env):
    return bool(env) and (env.get("MELORIN_PLAIN") == "1" or env.get("TERM") == "dumb")


def press(t, key, pattern=BOTTOM):
    t.send(key)
    return t.expect(pattern)


def stays(t, seconds=0.4):
    end = time.time() + seconds
    while time.time() < end and t._read(0.05):
        pass
    assert os.waitpid(t.pid, os.WNOHANG) == (0, 0), "the menu exited"
    return t.screen()


def leave(t, key="q"):
    press(t, key, r"LEFT=q")
    assert t.wait() == 0


@test
def ui_arrows_jk_and_wrap_around():
    t = ui()
    assert "› 1  Status & health" in t.screen()
    press(t, "\x1b[B", "› 2  Logs[\\s\\S]*" + BOTTOM)
    press(t, "j", "› 3  Services[\\s\\S]*" + BOTTOM)
    press(t, "k", "› 2  Logs[\\s\\S]*" + BOTTOM)
    press(t, "\x1bOA", "› 1  Status[\\s\\S]*" + BOTTOM)
    press(t, "\x1b[A", "› q  Quit[\\s\\S]*" + BOTTOM)
    press(t, "\r", r"LEFT=q")
    assert t.wait() == 0


@test
def ui_enter_picks_and_the_cursor_is_remembered():
    t = ui()
    press(t, "\x1b[B", "› 2  Logs")
    press(t, "\x1b[B", "› 3  Services")
    press(t, "\r", r"PICKED=3[\s\S]*again> ")
    s = press(t, "\n")
    assert "› 3  Services" in s
    press(t, "\r", r"PICKED=3[\s\S]*again> ")
    press(t, "\n")
    leave(t)


@test
def ui_shortcut_keys_take_persian_and_arabic_digits_in_any_locale():
    for env in ({}, {"LANG": "C", "LC_ALL": "C"}):
        for key, want in (("2", "2"), ("۲", "2"), ("٣", "3"), ("D", "d")):
            t = ui(env=env)
            press(t, key, rf"PICKED={want}[\s\S]*again> ")
            press(t, "\n")
            leave(t)


@test
def ui_unknown_key_is_reported_and_stays_on_screen():
    t = ui()
    for key in ("9", "x", "ض", " "):
        s = press(t, key, re.escape(f"'{key}' is not a choice here") + r"[\s\S]*" + BOTTOM)
        assert "PICKED" not in s
    s = press(t, "\x1b[B", "› 2  Logs[\\s\\S]*" + BOTTOM)
    assert "not a choice" not in s
    leave(t)


@test
def ui_back_keys():
    for key in ("q", "Q", "0", "۰", "\x1b"):
        leave(ui(), key)


@test
def ui_other_special_keys_do_nothing_harmful():
    t = ui()
    for key in ("\x1b[C", "\x1b[3~", "\x1b[15~", "\x1bx", "\t", "\x0c"):
        t.send(key)
        s = stays(t)
        assert "PICKED" not in s and "LEFT" not in s and "not a choice" not in s, (key, s)
    press(t, "\x1b[1;5B", "› 2  Logs")
    leave(t)


@test
def ui_drops_what_was_typed_before_the_screen():
    t = ui()
    press(t, "1", r"PICKED=1[\s\S]*again> ")
    t.send("\n\n\n")
    t.expect(BOTTOM)
    assert "PICKED" not in stays(t)
    leave(t)


@test
def ui_ctrl_c_does_not_leave_the_menu():
    t = ui()
    for _ in range(2):
        t.send("\x03")
        assert "LEFT" not in stays(t)
    press(t, "2", r"PICKED=2[\s\S]*again> ")
    press(t, "\n")
    leave(t)


@test
def ui_cursor_comes_back_on_exit_and_on_kill():
    t = ui()
    leave(t)
    assert t.buf.rindex("\x1b[?25h") > t.buf.rindex("\x1b[?25l")
    for sig in (signal.SIGTERM, signal.SIGHUP):
        t = ui()
        os.kill(t.pid, sig)
        t.wait()
        assert t.buf.rfind("\x1b[?25h") > t.buf.rindex("\x1b[?25l"), sig


def lines_of(screen):
    return screen.rstrip("\n").split("\n")


@test
def ui_fits_80x24_and_narrow_windows():
    for cols, rows in ((80, 24), (60, 24), (50, 24), (30, 24), (50, 10), (80, 8)):
        t = ui(cols=cols, rows=rows)
        s = t.screen()
        width = max(len(line) for line in lines_of(s))
        assert width <= cols - 1, (cols, rows, width, s)
        if rows >= 24:
            assert len(lines_of(s)) <= rows - 1, (cols, rows, s)
        for name in ("Status & health", "Logs", "Services", "Danger zone", "Quit"):
            assert cols < 40 or name in s, (cols, rows, name, s)
        if cols >= 50:
            assert "q quit" in s, (cols, s)  # how to leave must never be cut off
        if cols == 50 and rows == 24:
            assert "\n Overview\n" in s and "what is running" not in s, s
        if cols == 80 and rows == 24:
            assert "Overview" in s and "what is running" in s, s
        leave(t)


@test
def ui_no_color_and_ascii():
    t = ui(env={"NO_COLOR": "1"})
    leave(t)
    assert not re.search(r"\x1b\[[0-9;]*m", t.buf)
    for env in ({"MELORIN_ASCII": "1"}, {"LANG": "C"}, {"LANG": "xx_XX.UTF-8"}):  # the last one is not generated
        t = ui(env=env)
        s = t.screen()
        assert s.isascii() and "> 1  Status" in s, s
        leave(t)


@test
def ui_plain_mode():
    for env in ({"MELORIN_PLAIN": "1"}, {"TERM": "dumb"}):
        t = ui(env=env)
        assert "3  Services" in t.screen()
        press(t, "\n", r"Select: ")  # an empty line shows the list again, it does not leave
        press(t, "۲\n", r"PICKED=2[\s\S]*again> ")
        press(t, "\n", r"Select: ")
        press(t, "zz\n", r"Invalid choice: zz[\s\S]*Select: ")
        t.send("\x03")
        assert "LEFT" not in stays(t)
        press(t, "1\n", r"PICKED=1[\s\S]*again> ")
        press(t, "\n", r"Select: ")
        press(t, "0\n", r"LEFT=q")
        assert t.wait() == 0
        assert "\x1b[H" not in t.buf and "\x1b[?25l" not in t.buf
        if env.get("TERM") == "dumb":
            assert "\x1b" not in t.buf


@test
def ui_type_to_confirm_needs_the_exact_word():
    for typed, want in (("DELETE\n", "CONFIRMED"), ("delete\n", "REFUSED"), ("\n", "REFUSED"), ("y\n", "REFUSED")):
        t = ui("confirm")
        t.expect(r"Type DELETE to continue")
        s = press(t, typed, r"END")
        assert want in s, (typed, s)
        if want == "REFUSED":
            assert "nothing was changed" in s and "FAILED" not in s and "Finished" not in s, s
        else:
            assert "Finished." in s, s
        assert t.wait() == 0


@test
def ui_result_says_how_it_ended():
    t = ui("result")
    s = t.expect(r"END")
    assert "Finished." in s and "FAILED (code 3)" in s and "Doctor" in s and "FAILED (code 4). Try the Doctor." in s, s
    assert t.wait() == 0


def main():
    setup()
    failed = 0
    wanted = sys.argv[1:]
    for n, fn in enumerate(TESTS, 1):
        if wanted and fn.__name__ not in wanted:
            continue
        try:
            fn()
            print(f"ok {n} {fn.__name__}", flush=True)
        except Exception as e:  # report every failing test, not only the first
            failed += 1
            print(f"FAIL {n} {fn.__name__}: {e}", flush=True)
    if failed:
        sys.exit(f"{failed} menu test(s) failed")
    print("menu tests passed")


if __name__ == "__main__":
    main()
