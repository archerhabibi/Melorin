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
    def __init__(self, *args, env=None, cols=80, rows=24):
        full = {"PATH": "/tmp/bin:" + os.environ["PATH"], "HOME": "/root", "TERM": "xterm", "LANG": "C.UTF-8", **(env or {})}
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.execvpe("bash", ["bash", f"{APP}/melorin.sh", *args], full)
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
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
