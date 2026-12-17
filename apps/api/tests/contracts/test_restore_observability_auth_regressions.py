"""Regression contracts for restore, observability, operations and auth."""

from pathlib import Path

from _source import normalize_source

ROOT = Path(__file__).resolve().parents[4]


def read(path):
    """Read a repo file; Python sources are layout-normalised (M6.7)."""
    text = (ROOT / path).read_text()
    return normalize_source(text) if str(path).endswith(".py") else text


def test_restore_drill_and_postgres16_tools_are_real_paths():
    restore = read("apps/api/melorin/backup/restore.py")
    bundle = read("apps/api/melorin/backup/bundle.py")
    verify = read("scripts/backup_restore_verify.sh")
    docker = read("apps/api/Dockerfile")
    assert '"--no-owner", "--exit-on-error"' in restore
    assert "age" in bundle and "--decrypt" in bundle and "melorin.backup" in verify and "verify" in verify
    assert "postgresql-client-16" in docker


def test_telegram_healthcheck_checks_getme():
    health = read("scripts/telegram_healthcheck.py")
    compose = read("docker-compose.yml")
    assert "/getMe" in health and "telegram_healthcheck.py" in compose


def test_metrics_secret_and_resource_limits_are_hardened():
    compose = read("docker-compose.yml")
    installer = read("scripts/install_server.sh")
    assert "secrets/metrics-token" in compose and "tmp_metrics" in installer
    assert "mem_limit:" in compose and "cpus:" in compose


def test_documentation_and_cookie_auth_gates_exist():
    policy = read("docs/00-DOCUMENTATION-INDEX.md")
    smoke = read("scripts/auth_cookie_smoke.py")
    api = read("apps/api/melorin/modules/identity/routes/_common.py")
    assert "docs/history/" in policy and "HttpOnly" in smoke and "httponly=True" in api
