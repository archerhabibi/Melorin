#!/usr/bin/env python3
"""The terminal menu against a REAL docker on a THROW-AWAY machine: install, every action, update, uninstall.

    sudo MELORIN_E2E_DISPOSABLE=1 python3 -I scripts/e2e_menu.py      (CI: .github/workflows/e2e-server.yml)

It installs Melorin into /opt/melorin and removes it at the end, restores a database and rewrites domains, so it REFUSES to
run on a machine that already has Melorin. scripts/test_menu.sh covers the screens with a fake docker; this covers what the
entries really do. Restore and `move` onto another server are covered by scripts/e2e_backup_restore.sh.
"""

import hashlib
import os
import pty
import re
import secrets
import select
import shutil
import signal
import struct
import subprocess
import sys
import termios
import time
import fcntl

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = "/opt/melorin"
LINK = "/usr/local/bin/melorin"
WORK = "/tmp/melorin-drill"
ORIGIN = f"{WORK}/origin.git"
STORE, ADMIN, STORE2 = "shop.drill.example.com", "admin.drill.example.com", "shop2.drill.example.com"
TG_ID = "123456789"
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b[()][A-Z0-9]|\x1b[=>78]")
FRAME = r"q (quit|back)"
STARTED = time.time()


def step(name):
    print(f">> [{int(time.time() - STARTED):5d}s] {name}", flush=True)


def sh(*args, cwd=None, check=True):
    p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=600)
    if check and p.returncode != 0:
        raise AssertionError(f"{args}: rc={p.returncode}\n{p.stdout[-2000:]}\n{p.stderr[-2000:]}")
    return p.stdout.strip()


def refuse_unless_disposable():
    if os.environ.get("MELORIN_E2E_DISPOSABLE") != "1":
        sys.exit("refusing to run: this installs and UNINSTALLS Melorin; set MELORIN_E2E_DISPOSABLE=1 on a throw-away machine only")
    if os.geteuid() != 0:
        sys.exit("run as root")
    for path in (APP, LINK):
        if os.path.lexists(path):
            sys.exit(f"refusing to run: {path} exists, this machine already has Melorin")
    for what in (("ps", "-aq"), ("volume", "ls", "-q")):
        if sh("docker", *what, "--filter", "label=com.docker.compose.project=melorin"):
            sys.exit("refusing to run: containers or volumes of a 'melorin' compose project exist")


def mask(text):
    """Screens are printed only when a step fails, into a public CI log: keep even throw-away secrets out of it."""
    text = re.sub(r"(?im)^.*(password|totp|AGE-SECRET-KEY|totp_seed).*$", "   <masked line>", text)
    return text


class Menu:
    def __init__(self, cols=80, rows=24):
        env = {"PATH": os.environ["PATH"], "HOME": "/root", "TERM": "xterm", "LANG": "C.UTF-8", "POST_INSTALL": "0"}
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
            os.chdir("/root")
            os.execvpe("bash", ["bash", f"{APP}/melorin.sh"], env)
        self.buf, self.mark, self.status = "", 0, None

    def _read(self, timeout):
        if not select.select([self.fd], [], [], timeout)[0]:
            return True
        try:
            data = os.read(self.fd, 65536)
        except OSError:
            return False
        self.buf += data.decode("utf-8", "replace")
        return bool(data)

    def screen(self):
        return ANSI.sub("", self.buf[self.mark :]).replace("\r", "")

    def expect(self, pattern, timeout=120):
        end = time.time() + timeout
        while time.time() < end:
            if re.search(pattern, self.screen()):
                return self.screen()
            if not self._read(0.2):
                break
        if re.search(pattern, self.screen()):
            return self.screen()
        raise AssertionError(f"did not see {pattern!r} within {timeout}s; screen was:\n{mask(self.screen())[-6000:]}")

    def send(self, text, pattern, timeout=120):
        time.sleep(0.4)  # the menu drops type-ahead while it draws; a person is never this fast either
        self.mark = len(self.buf)
        os.write(self.fd, text.encode())
        return self.expect(pattern, timeout)

    def line(self, text, pattern, timeout=120):
        return self.send(text + "\r", pattern, timeout)

    def open(self, key, title=None):
        return self.send(key, (title + r"[\s\S]*" if title else "") + FRAME)

    def run(self, key, timeout=300, ok=True):
        """A menu entry that runs, says how it ended and waits for Enter."""
        out = self.send(key, r"Press Enter to continue", timeout)
        if ok:
            assert "FAILED" not in out, mask(out)[-4000:]
        return out

    def done(self, back=FRAME):
        return self.line("", back)


def compose(*args, check=True):
    return sh("docker", "compose", "--profile", "local-proxy", *args, cwd=APP, check=check)


def sql(statement):
    return compose("exec", "-T", "postgres", "psql", "-U", "melorin", "-d", "melorin", "-tAc", statement)


def env_value(key):
    with open(f"{APP}/.env") as f:
        return next((x.split("=", 1)[1].strip() for x in reversed(f.readlines()) if x.startswith(key + "=")), "")


def prepare():
    step("a local origin with this checkout as its 'main', and a clone of it in /opt/melorin")
    os.umask(0o022)
    shutil.rmtree(WORK, ignore_errors=True)
    os.makedirs(WORK)
    sh("git", "config", "--global", "--add", "safe.directory", "*")
    head = sh("git", "rev-parse", "HEAD", cwd=SRC)
    sh("git", "clone", "--quiet", "--bare", SRC, ORIGIN)
    sh("git", "update-ref", "refs/heads/main", head, cwd=ORIGIN)
    sh("git", "symbolic-ref", "HEAD", "refs/heads/main", cwd=ORIGIN)
    assert sh("git", "tag", "--list", "v[0-9]*", cwd=ORIGIN), "no release tag in the checkout: fetch with full history"
    sh("git", "clone", "--quiet", ORIGIN, APP)


def install(m):
    step("Install: the questions of the menu, then a real build")
    m.expect(r"Install[\s\S]*q quit")
    m.send("1", r"1\) Store .*: ")
    m.line(STORE, r"2\) Admin panel domain.*: ")
    m.line(ADMIN, r"3\) Admin e-mail.*: ")
    m.line("ops@example.com", r"4\) Telegram bot token.*: ")
    m.line("", r"5\)\s*Numeric Telegram ID.*: ")
    m.line("", r"6\)\s*Store name.*: ")
    out = m.line("Drill Store", r"Continue anyway\? \[y/N\] |Start the installation\?", 180)
    if "Continue anyway?" in out.rsplit("\n", 1)[-1]:
        m.line("y", r"Start the installation\?", 60)
    out = m.line("y", r"Press Enter to continue", 2400)
    assert "Installation finished" in out, mask(out)[-6000:]
    m.done(r"Status & health[\s\S]*q quit")
    assert os.path.realpath(LINK) == f"{APP}/melorin.sh"
    assert env_value("MELORIN_DOMAIN") == STORE and env_value("MELORIN_ADMIN_DOMAIN") == ADMIN


def reports(m):
    step("Status, Doctor, Logs")
    for _ in range(12):  # the worker reports a few seconds after the start
        out = m.run("1")
        m.done()
        if '"status": "ready"' in out:
            break
        time.sleep(10)
    assert '"status": "ready"' in out and "Melorin status" in out, mask(out)[-4000:]
    out = m.run("9")
    assert "All containers that should run are running" in out, mask(out)[-4000:]
    m.done()
    m.open("2", "All services")
    m.send("a", r"melorin|api|postgres", 60)
    time.sleep(3)
    m.send("\x03", r"Press Enter to continue", 30)
    m.done(r"All services[\s\S]*q back")
    m.open("q", "Status & health")


def backups(m):
    step("Backups: back up, list, verify")
    sql("create table drill_marker(v text); insert into drill_marker values ('BEFORE')")
    m.open("7", "Backup key")
    out = m.run("1", 600)
    name = re.search(r"backup succeeded: (melorin-[0-9TZ-]+\.mbk\.age)", out)
    assert name, out
    m.done()
    out = m.run("2")
    assert name.group(1) in out, out
    m.done()
    out = m.run("3", 600)
    assert "signature" in out and "valid" in out, out
    m.done()

    step("Backup key: the guide, confirm a copy, show it")
    m.open("5", "Remove from server")
    m.run("1")
    m.done()
    with open(f"{APP}/secrets/backup/age-identity.txt", "rb") as f:
        digest = hashlib.sha256(f.read()).hexdigest()
    m.send("2", r"first 8 characters.*: ")
    out = m.line(digest[:8], r"Press Enter to continue")
    assert "Recorded" in out, out
    m.done()
    m.send("3", r"Show the key now\? \[y/N\] ")
    out = m.line("y", r"Press Enter to continue")
    assert "begin age-identity.txt" in out, "the key was not shown"
    m.done()
    m.open("q", "Restore")

    step("Restore: a changed row comes back")
    sql("update drill_marker set v = 'AFTER'")
    m.send("4", r"Backup name \(Enter = latest\).*: ")
    m.line("", r"Type RESTORE to continue: ", 600)
    out = m.line("RESTORE", r"Press Enter to continue", 1200)
    assert "FAILED" not in out, out[-4000:]
    m.done()
    assert sql("select v from drill_marker") == "BEFORE", "the restore did not bring the data back"
    m.open("q", "Status & health")
    return digest


def services(m):
    step("Services: containers, apply, restart all, stop, start, repair")
    m.open("3", "Repair")
    out = m.run("1")
    assert "postgres" in out and "api" in out, out
    m.done()
    m.run("2", 600)
    m.done()
    m.open("3", "All services")
    m.run("a", 600)
    m.done(r"Repair[\s\S]*q back")
    m.send("4", r"Type STOP to continue.*: ")
    out = m.line("STOP", r"Press Enter to continue", 300)
    assert "FAILED" not in out, out
    m.done(r"stopped[\s\S]*q back")
    assert not compose("ps", "--status", "running", "-q"), "something still runs after Stop"
    m.run("2", 600)
    m.done(r"(running|degraded)[\s\S]*q back")
    m.send("5", r"Re-run the installer.*\[y/N\] ")
    out = m.line("y", r"Press Enter to continue", 1800)
    assert "Installation finished" in out, mask(out)[-4000:]
    m.done(r"Repair[\s\S]*q back")
    m.open("q", "Status & health")


def settings(m):
    step("Settings: admin Telegram ID (Persian digits) and the store domain")
    m.open("4", "Edit .env file")
    m.send("2", r"New\s*Numeric Telegram ID.*: ")
    out = m.line("۱۲۳۴۵۶۷۸۹", r"Press Enter to continue", 300)
    assert "Saved." in out, out
    m.done(r"Edit \.env file[\s\S]*q back")
    assert env_value("MELORIN_BOOTSTRAP_ADMIN_TELEGRAM_ID") == TG_ID
    m.send("3", r"New store domain.*: ")
    m.line(STORE2, r"Continue anyway\? \[y/N\] ", 120)
    m.line("y", r"Apply now .*\[Y/n\] ")
    out = m.line("y", r"Press Enter to continue", 600)
    assert "Applied." in out, out
    m.done(r"Edit \.env file[\s\S]*q back")
    assert env_value("MELORIN_DOMAIN") == STORE2 and STORE2 in env_value("MELORIN_CORS_ORIGINS")
    m.open("q", "Status & health")


def web_panel(m):
    step("Web panel: health, reset the password, IP allowlist off")
    m.open("5", "IP allowlist off")
    out = m.run("1")
    assert "HTTP 200" in out, out
    m.done()
    password = secrets.token_hex(24)
    m.send("2", r"New admin password \(hidden\): ")
    m.line(password, r"Repeat new admin password: ")
    out = m.line(password, r"Press Enter to continue")
    assert "FAILED" not in out, mask(out)
    m.done()
    m.send("3", r"Disable the admin IP allowlist\? \[y/N\] ")
    out = m.line("y", r"Press Enter to continue")
    assert "FAILED" not in out, out
    m.done()
    m.open("q", "Status & health")


def update(m):
    step("Update: a newer commit on the followed branch is built and started")
    clone = f"{WORK}/next"
    sh("git", "clone", "--quiet", ORIGIN, clone)
    with open(f"{clone}/drill-marker.txt", "w") as f:
        f.write("a newer commit\n")
    sh("git", "add", "drill-marker.txt", cwd=clone)
    sh("git", "-c", "user.email=drill@example.com", "-c", "user.name=drill", "commit", "-qm", "chore: drill update", cwd=clone)
    sh("git", "push", "--quiet", "origin", "main", cwd=clone)
    new = sh("git", "rev-parse", "HEAD", cwd=clone)
    m.send("6", r"ahead of it: rebuild from the newest commit of 'main'\? \[y/N\] ")
    out = m.line("y", r"Press Enter to continue", 2400)
    assert "Updated to" in out and "FAILED" not in out, mask(out)[-6000:]
    out = m.done(r"Status & health[\s\S]*q quit")  # the menu starts again from the new files
    assert new[:7] in out, out
    assert sh("git", "rev-parse", "HEAD", cwd=APP) == new
    assert not os.path.exists(f"{APP}/var/update-unfinished")
    assert sql("select v from drill_marker") == "BEFORE", "the update lost data"


def move_away_and_remove_key(m, digest):
    step("Move server -> Move away (rehearsal) makes a transfer file")
    m.open("8", "Move here")
    m.send("1", r"Stop this server now\? \[y/N\] ")
    out = m.line("", r"Press Enter to continue", 600)
    assert "FAILED" not in out, out[-4000:]
    assert [x for x in os.listdir("/root") if x.startswith("melorin-transfer-") and x.endswith(".kit")], out[-4000:]
    m.done(r"Move here[\s\S]*q back")
    m.open("q", "Status & health")

    step("Backup key -> Remove from server")
    m.open("7", "Backup key")
    m.open("5", "Remove from server")
    m.send("4", r"type the first 8 characters.*: ")
    out = m.line(digest[:8], r"Press Enter to continue")
    assert "no longer on this server" in out, out
    assert not os.path.exists(f"{APP}/secrets/backup/age-identity.txt")
    m.done()
    m.open("q", "Restore")
    m.open("q", "Status & health")


def uninstall(m):
    step("Danger zone -> Uninstall")
    m.open("d", "Uninstall Melorin")
    m.send("1", r"Type DELETE to continue.*: ")
    m.line("DELETE", r"Melorin was removed\.", 900)
    end = time.time() + 30
    while time.time() < end:
        m._read(0.2)
        pid, status = os.waitpid(m.pid, os.WNOHANG)
        if pid:
            m.status = os.waitstatus_to_exitcode(status)
            break
    assert m.status == 0, m.status
    assert not os.path.lexists(APP) and not os.path.lexists(LINK) and not os.path.exists("/etc/cron.d/melorin-ops-watch")
    assert not sh("docker", "ps", "-aq", "--filter", "label=com.docker.compose.project=melorin")
    left = sh("docker", "volume", "ls", "-q", "--filter", "label=com.docker.compose.project=melorin").split()
    assert sorted(left) == ["melorin_caddy_config", "melorin_caddy_data"], left


def main():
    refuse_unless_disposable()
    prepare()
    m = Menu()
    try:
        install(m)
        reports(m)
        digest = backups(m)
        services(m)
        settings(m)
        web_panel(m)
        update(m)
        move_away_and_remove_key(m, digest)
        uninstall(m)
    except BaseException:
        if os.path.exists("/var/log/melorin-install.log"):
            with open("/var/log/melorin-install.log", errors="replace") as f:
                print("---- install log (tail) ----\n" + mask(f.read())[-5000:], flush=True)
        if os.path.exists(f"{APP}/.env"):
            print("---- containers ----\n" + compose("ps", "-a", check=False), flush=True)
            print("---- api log ----\n" + mask(compose("logs", "--tail=60", "api", check=False))[-5000:], flush=True)
        raise
    finally:
        if m.status is None:
            try:
                os.kill(m.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    step("the menu works on a real server")


if __name__ == "__main__":
    main()
