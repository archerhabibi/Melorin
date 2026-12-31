"""Push real traffic through one account of the INSTALLED system, with a temporary local Xray client (host side).

usage (root, on the server): python3 scripts/live_e2e_traffic.py <xray binary> <vpn_accounts.id> <MiB>

Reads the account's subscription from the installed database, runs ``<xray binary>`` as ``nobody`` with a SOCKS
listener on 127.0.0.1 only, downloads <MiB> through it and removes the client config. Only the VLESS + WebSocket link
this installation sells is understood. Links and keys are never printed. The binary must be readable by ``nobody``
(take it from an official XTLS/Xray-core release and check its SHA-256).
"""

import base64
import json
import os
import pwd
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse as up
import urllib.request
import uuid

PORT = 10899
SOURCE = os.environ.get("E2E_DOWNLOAD_URL", "https://fsn1-speed.hetzner.com/1GB.bin")


def now() -> str:
    return time.strftime("%H:%M:%S", time.gmtime())


def client_config(account_id: str) -> dict:
    sql = f"select delivery_snapshot::json->>'subscription_url' from vpn_accounts where id='{uuid.UUID(account_id)}'"
    url = subprocess.run(
        ["docker", "exec", "-i", "melorin-postgres-1", "sh", "-c", 'psql -At -U "$POSTGRES_USER" -d "$POSTGRES_DB"'],
        input=sql, capture_output=True, text=True, check=True,
    ).stdout.strip()
    if not url.startswith(("https://", "http://")):
        raise SystemExit("this account has no subscription address")
    body = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "v2rayNG/1.8.5"}), timeout=30).read().decode().strip()
    link = base64.b64decode(body + "=" * (-len(body) % 4)).decode().strip().splitlines()[0]
    parts = up.urlsplit(link)
    query = dict(up.parse_qsl(parts.query))
    if parts.scheme != "vless" or query.get("type") != "ws" or query.get("security", "none") != "none":
        raise SystemExit("unsupported link type")
    user = {"id": parts.username, "encryption": query.get("encryption", "none")}
    return {
        "log": {"loglevel": "warning"},
        "inbounds": [{"listen": "127.0.0.1", "port": PORT, "protocol": "socks", "settings": {"udp": False}}],
        "outbounds": [{
            "protocol": "vless",
            "settings": {"vnext": [{"address": parts.hostname, "port": parts.port, "users": [user]}]},
            "streamSettings": {"network": "ws", "security": "none", "wsSettings": {"path": query.get("path", "/"), "host": query.get("host", "")}},
        }],
    }


def download(mib: int) -> int:
    total, left = 0, mib * 1024 * 1024
    while left > 0:
        chunk = min(left, 50 * 1024 * 1024)
        done = subprocess.run(
            ["curl", "-sS", "-m", "600", "-x", f"socks5h://127.0.0.1:{PORT}", "-r", f"0-{chunk - 1}", "-o", "/dev/null",
             "-w", "%{http_code} %{size_download}", SOURCE],
            capture_output=True, text=True,
        )
        code, _, size = done.stdout.partition(" ")
        got = int(float(size or 0))
        total += got
        print(f"{now()} total_MiB={total / 1048576:.0f}", flush=True)
        if done.returncode or code != "206" or got == 0:
            print(f"download stopped: rc={done.returncode} http={code} {done.stderr.strip()[:200]}")
            break
        left -= got
    return total


def main() -> int:
    if len(sys.argv) != 4:
        print(__doc__)
        return 2
    binary, account_id, mib = os.path.abspath(sys.argv[1]), sys.argv[2], int(sys.argv[3])
    config = client_config(account_id)
    nobody = pwd.getpwnam("nobody")
    with tempfile.TemporaryDirectory(prefix="mlr-client-") as folder:
        path = os.path.join(folder, "client.json")
        with open(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600), "w") as handle:
            json.dump(config, handle)
        os.chown(folder, nobody.pw_uid, nobody.pw_gid)
        os.chown(path, nobody.pw_uid, nobody.pw_gid)
        client = subprocess.Popen(["runuser", "-u", "nobody", "--", binary, "run", "-c", path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(50):
                try:
                    socket.create_connection(("127.0.0.1", PORT), timeout=0.2).close()
                    break
                except OSError:
                    time.sleep(0.2)
            else:
                raise SystemExit("the client did not start")
            print(f"{now()} start", flush=True)
            total = download(mib)
            print(f"{now()} end downloaded_bytes={total}", flush=True)
        finally:
            client.terminate()
            try:
                client.wait(timeout=5)
            except subprocess.TimeoutExpired:
                client.kill()
    return 0 if total >= mib * 1024 * 1024 else 1


if __name__ == "__main__":
    sys.exit(main())
