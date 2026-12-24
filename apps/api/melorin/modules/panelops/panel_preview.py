"""Ask a PasarGuard panel what it offers before (or without) saving it: the group picker of the add / edit panel form.

Nothing is stored. The ``Panel`` object is transient (never added to a session), the credential lives for this one call, and the
address goes through ``build_adapter``, so the egress policy of saved panels applies unchanged. Every failure becomes a message
the admin can act on; a 401/403 of the *panel* is never passed on as a Melorin 401/403 (the admin web would read that as "your
own session ended"), and the panel's response body is never echoed back.
"""

from __future__ import annotations

import asyncio
import json

from melorin.core.crypto import decrypt
from melorin.core.errors import AppError
from melorin.kernel.models.vpn import Panel
from melorin.modules.panel_integrations.adapters.base import PanelAdapter, PanelError
from melorin.modules.panel_integrations.adapters.registry import build_adapter
from melorin.modules.panel_integrations.session import close_adapter

REQUEST_TIMEOUT = 10  # seconds per request to the panel
TOTAL_TIMEOUT = 40  # and for the whole listing (login, groups, templates, version)


def reusable_credentials(panel: Panel, *, kind: str, base_url: str, verify_tls: bool) -> dict:
    """The stored credential of ``panel``, only while the request points at exactly where it was stored for.

    A stored secret must never travel to a new address (or over a weaker connection) because someone edited the URL field.
    """
    weaker_tls = not verify_tls and (panel.config or {}).get("verify_tls", True) is not False
    if panel.kind != kind or panel.base_url.strip().rstrip("/") != base_url.strip().rstrip("/") or weaker_tls:
        raise AppError(
            "PANEL_CREDENTIALS_REQUIRED",
            "آدرس یا تنظیم امنیتی پنل تغییر کرده است؛ برای امنیت، کلید یا رمز عبور را دوباره وارد کنید.",
            422,
        )
    credentials = json.loads(decrypt(panel.credentials_enc) or "{}") if panel.credentials_enc else {}
    if not credentials:
        raise AppError("PANEL_CREDENTIALS_REQUIRED", "برای این پنل اعتبارنامه‌ای ذخیره نشده است؛ آن را وارد کنید.", 422)
    return credentials


def _refusal(exc: PanelError) -> AppError:
    """Turn what the panel (or the network) did into one actionable Persian sentence."""
    status, text = exc.status, exc.message
    if status == 401 or text.startswith("pasarguard: login failed"):
        return AppError("PANEL_AUTH_FAILED", "پنل ورود را نپذیرفت؛ API Key یا نام کاربری و رمز عبور را بررسی کنید.", 422)
    if status == 403:
        return AppError("PANEL_FORBIDDEN", "این حساب اجازه‌ی دیدن گروه‌ها را ندارد؛ نقش آن در پاسارگارد باید دسترسی groups داشته باشد.", 422)
    if status == 429:
        return AppError("PANEL_RATE_LIMITED", "پنل درخواست‌ها را محدود کرده است؛ کمی بعد دوباره تلاش کنید.", 422)
    if status is not None and status >= 500:
        return AppError("PANEL_ERROR", f"پنل خطای داخلی داد (HTTP {status}).", 502)
    if status is not None:  # 404, redirect, non-JSON page: something answers, but it is not the PasarGuard API
        return AppError("PANEL_NOT_PASARGUARD", "در این آدرس API پاسارگارد پیدا نشد؛ آدرس، پورت و مسیر پنل را بررسی کنید.", 502)
    if "invalid base_url" in text:
        return AppError("PANEL_URL_INVALID", "آدرس پنل معتبر نیست (مثال: https://panel.example.com:8000).", 422)
    if "credentials missing" in text:
        return AppError("PANEL_CREDENTIALS_REQUIRED", "اعتبارنامه‌ی پنل کامل نیست.", 422)
    if "CERTIFICATE" in text or "SSL" in text:
        return AppError("PANEL_TLS_FAILED", "گواهی TLS پنل معتبر نیست یا اتصال امن برقرار نشد.", 502)
    return AppError("PANEL_UNREACHABLE", "پنل در دسترس نیست؛ روشن بودن آن، آدرس، پورت و فایروال را بررسی کنید.", 502)


async def _panel_version(adapter: PanelAdapter) -> str | None:
    """The PasarGuard version, when the role may read it. Informative only: never fails the listing."""
    stats = getattr(adapter, "get_system_stats", None)
    if not callable(stats):
        return None
    try:
        version = (await stats()).get("version")
    except PanelError:
        return None
    return str(version)[:40] if version else None


async def preview_listing(*, kind: str, base_url: str, credentials: dict, verify_tls: bool) -> dict:
    """Groups and user templates of a panel that need not exist in Melorin, plus the panel's own version."""
    panel = Panel(kind=kind, base_url=base_url.strip().rstrip("/"), config={"verify_tls": verify_tls, "timeout": REQUEST_TIMEOUT})
    adapter = None
    try:
        adapter = build_adapter(panel, credentials=credentials)
        list_targets = getattr(adapter, "list_targets")  # noqa: B009 - optional on the adapter protocol
        async with asyncio.timeout(TOTAL_TIMEOUT):
            listing = await list_targets()
            listing["panel_version"] = await _panel_version(adapter)
        return listing
    except AppError as exc:
        if exc.code != "PANEL_TLS_VERIFY_REQUIRED":
            raise
        raise AppError("PANEL_URL_REFUSED", "آدرس پنل باید HTTPS، با گواهی معتبر و عمومی باشد (آدرس داخلی پذیرفته نمی‌شود).", 422) from exc
    except PanelError as exc:
        raise _refusal(exc) from exc
    except TimeoutError as exc:
        raise AppError("PANEL_UNREACHABLE", "پنل در زمان مجاز پاسخ نداد.", 502) from exc
    finally:
        await close_adapter(adapter)
