#!/usr/bin/env python3
"""Drive melorin.sh through a pseudo-terminal. Run only by scripts/test_menu.sh, inside its sandbox container."""

import fcntl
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
case "$*" in
  *"ps --status running --services"*) cat /tmp/running 2>/dev/null ;;
  *"config --services"*) printf 'api\\nworker\\ncaddy\\n' ;;
  *"config --format json"*) printf '{\\n  "name": "melorin"\\n}\\n' ;;
  *"exec -T api python -"*) cat >/dev/null; printf 'HTTP 200\\n{"database": "ok"}\\n' ;;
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
    for p in (CALLS, f"{APP}/.env"):
        if os.path.exists(p):
            os.remove(p)
    shutil.rmtree(f"{APP}/var", ignore_errors=True)
    with open("/tmp/running", "w") as f:
        f.write("".join(s + "\n" for s in running))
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


# ---------------------------------------------------------------- behaviour of the v0.4.0 menu, recorded before the redesign
@test
def main_menu_renders_and_quits():
    reset()
    t = Term()
    s = t.expect(r"Select: ")
    for label in ("Install", "Update", "Edit .env", "Web panel", "Service", "Status", "Uninstall", "Doctor", "Backups"):
        assert label in s, label
    assert "[running]" in s
    t.send("0\n")
    assert t.wait() == 0


@test
def stop_asks_and_default_is_no():
    reset()
    t = Term()
    t.expect(r"Select: ")
    t.send("5\n")
    t.expect(r"Stop[\s\S]*Select: ")
    t.send("3\n")
    t.expect(r"go(es)? offline")
    t.send("\n")
    t.expect(r"Press Enter")
    assert " stop" not in calls()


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
