"""Application settings. All tunables come from env (prefix MELORIN_) or DB SystemSetting."""

from collections.abc import Callable
from functools import lru_cache
from typing import Literal
from urllib.parse import urlparse

from cryptography.fernet import Fernet
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# --------------------------------------------------------------------------- #
# Runtime-security rules (Phase 3.6: table-driven instead of a 34-branch if-chain)
# Each rule is ``(is_violated, message)``; ``_enforce`` raises on the first hit.
# --------------------------------------------------------------------------- #
_Rule = tuple[Callable[["Settings"], bool], str]


def _bad_fernet_key(s: "Settings") -> bool:
    try:
        Fernet(s.encryption_key.encode())
    except (ValueError, TypeError):
        return True
    return False


def _is_http_origin(origin: str) -> bool:
    parsed = urlparse(origin)
    return bool(parsed.scheme and parsed.netloc and parsed.scheme in {"http", "https"})


def _is_https_url(url: str) -> bool:
    parsed = urlparse(url)
    return bool(url and parsed.scheme == "https" and parsed.netloc)


# Markers carried by the values shipped in ``.env.example`` and the development defaults. A value that still
# contains one is a template that anyone can read in the repository, not a secret, however long it is.
_PLACEHOLDER_MARKERS = ("replace-", "change-me", "changeme", "dev-insecure", "generate-with")


def is_placeholder_value(value: str) -> bool:
    lowered = value.lower()
    return any(marker in lowered for marker in _PLACEHOLDER_MARKERS)


def _weak_secret(value: str, *, minimum: int = 32, placeholders: frozenset[str] = frozenset()) -> bool:
    return value in placeholders or len(value) < minimum or is_placeholder_value(value)


def _runner_secrets_invalid(s: "Settings") -> bool:
    per_runner = [v for v in (s.main_bot_secret, s.reseller_bot_secret) if v]
    too_short = any(_weak_secret(v) for v in per_runner)
    not_distinct = len({*per_runner, s.bot_service_secret}) != len(per_runner) + 1
    return too_short or not_distinct


# Every environment except development.
_NON_DEV_RULES: tuple[_Rule, ...] = (
    (_bad_fernet_key, "MELORIN_ENCRYPTION_KEY must be a valid Fernet key outside development"),
    (
        lambda s: not s.cors_origins or not all(_is_http_origin(o) for o in s.cors_origins),
        "MELORIN_CORS_ORIGINS must contain only absolute http(s) origins",
    ),
    (
        lambda s: "*" in {*s.cors_origins, *s.cors_allow_methods, *s.cors_allow_headers},
        "CORS wildcard origins, methods, and headers are not allowed outside development",
    ),
    (lambda s: not _is_https_url(s.public_api_url), "MELORIN_PUBLIC_API_URL must be an absolute HTTPS URL outside development"),
)

# staging + production. Bootstrap credentials are one-time inputs consumed by
# `melorin.cli bootstrap`; they are intentionally absent from .env afterwards and
# must not be required merely to restart an already-bootstrapped stack. SMTP and the S3
# off-site backup are optional (enabled later from Admin -> Settings -> Integrations);
# local backups are always encrypted, so the age recipient file stays mandatory.
_HOSTED_RULES: tuple[_Rule, ...] = (
    (
        lambda s: is_placeholder_value(s.database_url) or "melorin:melorin@" in s.database_url,
        "MELORIN_DATABASE_URL contains a weak/default credential",
    ),
    (
        lambda s: _weak_secret(s.jwt_secret, placeholders=frozenset({"dev-insecure-change-me"})),
        "MELORIN_JWT_SECRET must be a unique secret of at least 32 characters outside development",
    ),
    (
        lambda s: _weak_secret(s.bot_service_secret, placeholders=frozenset({"dev-bot-secret", ""})),
        "MELORIN_BOT_SERVICE_SECRET must be configured outside development",
    ),
    (
        _runner_secrets_invalid,
        "MELORIN_MAIN_BOT_SECRET / MELORIN_RESELLER_BOT_SECRET must be at least 32 characters and differ from each other"
        " and from MELORIN_BOT_SERVICE_SECRET",
    ),
    (
        lambda s: _weak_secret(s.metrics_token) or _weak_secret(s.health_token),
        "MELORIN_METRICS_TOKEN and MELORIN_HEALTH_TOKEN must be configured outside development",
    ),
    (lambda s: s.allow_mock_providers, "MELORIN_ALLOW_MOCK_PROVIDERS cannot be enabled outside development"),
    (
        lambda s: not s.redis_url or not s.require_redis_rate_limit,
        "Redis and coordinated rate limiting are required outside development",
    ),
    (
        lambda s: not s.backup_recipient_file,
        "MELORIN_BACKUP_RECIPIENT_FILE is required outside development (local backups are encrypted)",
    ),
)


def _enforce(settings: "Settings", rules: tuple[_Rule, ...]) -> None:
    for is_violated, message in rules:
        if is_violated(settings):
            raise ValueError(message)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MELORIN_", env_file=".env", extra="ignore")

    env: Literal["development", "staging", "production"] = "development"
    app_name: str = "Melorin Core"
    database_url: str = "sqlite+aiosqlite:///./var/melorin-dev.db"
    db_pool_size: int = 10
    redis_url: str | None = "redis://localhost:6379/0"

    jwt_secret: str = "dev-insecure-change-me"
    jwt_access_ttl_seconds: int = 900
    jwt_issuer: str = "melorin"
    jwt_audience: str = "melorin-api"
    jwt_previous_secrets: str = ""  # comma-separated old signing keys still accepted for verification during a rotation
    refresh_ttl_days: int = 30
    encryption_key: str = ""  # Fernet key (urlsafe base64, 32 bytes). REQUIRED outside development.
    # Comma-separated OLD Fernet keys: still used to decrypt (MultiFernet) so a rotation never strands data; new writes use
    # ``encryption_key``. Run ``python -m melorin.cli rotate-encryption-key`` to re-encrypt rows, then drop the old key.
    encryption_key_previous: str = ""

    bot_service_secret: str = "dev-bot-secret"  # shared secret between Core and bot runners
    # Optional least-privilege secrets (docs/08-IDENTITY-ACCOUNT-PERSON.md): with these set, the main runner can only open
    # sessions in the main store and the reseller runner only in reseller stores. The shared secret above keeps working
    # for both ("any"); a hardened install gives each runner its own secret and stops handing out the shared one.
    main_bot_secret: str = ""
    reseller_bot_secret: str = ""
    metrics_token: str = ""
    health_token: str = ""
    # Optional OpenTelemetry export (core/otlp.py): OTLP/HTTP collector base URL, e.g. http://otel-collector:4318. Empty = off.
    otlp_endpoint: str = ""
    otlp_service_name: str = "melorin-api"
    main_bot_token: str = ""
    google_client_id: str = ""
    # Website login approved in the Telegram bot (docs/08-IDENTITY-ACCOUNT-PERSON.md)
    telegram_web_login_ttl_seconds: int = 180
    telegram_web_login_number_match: bool = True
    # Automatic verification: a browser that was approved once is trusted for this many days (0 = off); inside the
    # silent window and on the same network it signs in with no bot step at all (the owner is notified in Telegram).
    telegram_web_login_trust_days: int = 60
    telegram_web_login_silent_days: int = 14
    # Identity-link conflicts (same verified identity on two accounts) are settled automatically when one account is an
    # empty shell (docs/23). False = every conflict waits for an admin, as before.
    identity_auto_link: bool = True
    # docs/25: a consolidation whose preflight is clean runs without an admin click. On by default (docs/08): only blocked or risky cases wait for an admin; set False as an emergency kill-switch.
    identity_consolidation_auto_approve: bool = True
    # Reseller applications verify themselves (docs/23): bot re-checked and domain control proven (DNS TXT or a file on the
    # domain) by a worker job. ``reseller_require_domain_proof`` makes the proof mandatory before an admin can approve.
    reseller_auto_verify: bool = True
    reseller_require_domain_proof: bool = False
    reseller_verify_window_days: int = 7
    # Fully proven applications (bot + domain) may approve themselves; OFF by default because it grants a store.
    reseller_auto_approve: bool = False
    reseller_auto_approve_debt_limit: int = 0
    reseller_auto_approve_min_account_days: int = 7
    # Approved stores keep proving their identity: domain proof and bot are re-checked on a schedule.
    reseller_recheck: bool = True
    reseller_recheck_hours: int = 24
    reseller_recheck_fail_limit: int = 3
    reseller_recheck_suspend: bool = False

    store_web_url: str = "http://localhost:3000"
    # Host name of the admin panel (the installer's ADMIN_DOMAIN). Used to build the admin-invite link that is e-mailed to a new
    # admin; empty = no link can be built server-side and the admin web composes it from its own address.
    admin_domain: str = ""
    public_api_url: str = ""
    cors_origins: list[str] = ["http://localhost:3000", "http://localhost:3001"]
    cors_allow_methods: list[str] = ["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    cors_allow_headers: list[str] = [
        "Accept",
        "Authorization",
        "Content-Type",
        "Idempotency-Key",
        "X-Bot-Secret",
        "X-Request-ID",
        "traceparent",
    ]
    storage_dir: str = "./var/storage"
    max_upload_bytes: int = 5 * 1024 * 1024
    receipt_ocr_daily_cap: int = 300  # paid vision-OCR calls per store per day; beyond it receipts go to a human unread (V-21)
    # Automatic reading of card-to-card receipts (docs/15-PAYMENTS-WALLET-FINANCE.md): auto | vision | tesseract | off
    receipt_ocr_engine: Literal["auto", "vision", "tesseract", "off"] = "auto"
    receipt_ocr_api_key: str = ""  # vision engine only; the receipt image is sent to receipt_ocr_base_url
    receipt_ocr_base_url: str = "https://api.anthropic.com"
    receipt_ocr_model: str = "claude-haiku-5-5"
    receipt_ocr_timeout_seconds: int = 25
    receipt_ocr_tesseract_lang: str = "fas+eng"
    backup_dir: str = "./var/backups"
    backup_recipient_file: str = ""
    backup_offsite_uri: str = ""
    backup_retention_days: int = 30
    backup_keep_min: int = 7  # the newest N scheduled/manual backups survive retention, so a stalled scheduler never empties the folder
    backup_include_keys: bool = True  # put the Fernet key(s) inside the age-encrypted bundle so a restore on a NEW server is readable
    default_currency: str = "IRT"

    email_backend: str = "console"  # console | smtp
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "no-reply@melorin.local"

    bootstrap_admin_email: str | None = None
    bootstrap_admin_password: str | None = None
    bootstrap_admin_totp_secret: str | None = None
    # Numeric Telegram ID of the main admin (asked by the installer): the very important alerts (panel/node failures, failed provisioning, customer payments) are delivered to it by the main bot.
    bootstrap_admin_telegram_id: str | None = None
    # What the first bootstrap names the main store (asked by the installer). The name is the brand customers see, so it is the
    # operator's choice: empty = the neutral default. A re-run never renames an existing main store (use the admin panel).
    bootstrap_main_store_name: str | None = None
    seed_demo_data: bool = False

    worker_poll_interval: float = 2.0
    allow_mock_providers: bool = False
    # Off-site backup to a self-hosted S3 (MinIO) on a private network / plain http. Operator-only on purpose: the admin form cannot
    # switch it on, so a panel account cannot aim the server at the internal network through the S3 endpoint (audit R-10).
    backup_s3_allow_private_endpoint: bool = False
    require_redis_rate_limit: bool = True
    # T54 / SEC-001: enforce each reseller API key's own ``rate_limit_per_minute`` (docs/16 §8). On by default: a limit that is stored and
    # shown to the reseller but not applied is a false promise. The Redis outage policy is the one of ``core.ratelimit.hit`` (fail
    # closed in staging/production), i.e. while Redis is down every API-key call answers 429. Set it to false to opt out.
    enforce_api_key_rate_limit: bool = True
    # Phase 5.6: the API sends baseline security headers itself so an EXTERNAL_PROXY install (no Caddy/nginx of ours in front)
    # is protected too. Headers a proxy already set are never overwritten. HSTS is only sent on requests that arrived over HTTPS.
    security_headers_enabled: bool = True
    hsts_max_age: int = 31536000
    # Compose pins the reverse-proxy network to 172.28.0.0/16. Override this
    # with the exact proxy CIDR(s) in any external deployment.
    trusted_proxy_ips: list[str] = ["127.0.0.1", "::1", "172.28.0.0/16"]

    @model_validator(mode="after")
    def validate_runtime_security(self):
        # Fail closed on typos such as "prod" before any environment-specific
        # safeguard can be skipped (Literal validation handles env parsing).
        # The rules are data (see the tables above the class): the first
        # violated rule wins, in declared order.
        if self.env != "development":
            _enforce(self, _NON_DEV_RULES)
        if self.env in {"staging", "production"}:
            _enforce(self, _HOSTED_RULES)
        return self

    @property
    def is_dev(self) -> bool:
        return self.env == "development"

    @property
    def admin_web_url(self) -> str:
        """``https://admin.example.com`` (``http`` for a localhost development host); ``""`` when no admin domain is configured."""
        host = self.admin_domain.strip().lower().rstrip("/")
        if not host:
            return ""
        scheme = "http" if host.split(":")[0].endswith("localhost") or self.is_dev else "https"
        return f"{scheme}://{host}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
