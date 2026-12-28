import json
import socket
import time
from urllib.parse import urlparse

from melorin.core.crypto import decrypt
from melorin.core.config import get_settings
from melorin.core.errors import AppError
from melorin.modules.panel_integrations.adapters import providers
from melorin.modules.panel_integrations.adapters.base import PanelAdapter
from melorin.modules.panel_integrations.targets import merge_config
from melorin.domain import netpolicy

# kind -> adapter class. Resolved lazily from the provider specs (providers.py): importing this module no longer imports every
# family, so a family that is not configured, or whose optional dependency is missing, costs nothing (audit T16/T65).
ADAPTERS = providers.AdapterClasses()


# A verdict per URL for a short time (audit T24). ``build_adapter`` is synchronous and sits on hot paths (the worker builds one per panel
# every few seconds), and ``getaddrinfo`` blocks the event loop; with the cache the lookup happens at most once per TTL per panel URL.
# The TTL stays short on purpose: it is also the window in which a DNS change (rebinding) is not noticed. A refusal is cached for less.
_VERDICT_TTL = 60.0
_REFUSAL_TTL = 10.0
_verdicts: dict[str, tuple[float, bool]] = {}


def _resolves_public(url: str) -> bool:
    """Policy (unchanged): https, no credentials in the URL, and EVERY address the host resolves to is public. A panel on the same host
    (private address) is therefore refused in staging/production; that is the standing decision (N10), not an accident."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        return False
    try:
        addresses = {str(item[4][0]) for item in socket.getaddrinfo(parsed.hostname, parsed.port or 443, type=socket.SOCK_STREAM)}
    except (socket.gaierror, ValueError):  # ValueError: a port outside 0-65535
        return False
    return bool(addresses) and not any(netpolicy.is_forbidden_ip(address) for address in addresses)


def _public_panel_url(url: str) -> bool:
    now = time.monotonic()
    hit = _verdicts.get(url)
    if hit is not None and hit[0] > now:
        return hit[1]
    verdict = _resolves_public(url)
    if len(_verdicts) > 256:  # panels are few; this only bounds a pathological caller
        _verdicts.clear()
    _verdicts[url] = (now + (_VERDICT_TTL if verdict else _REFUSAL_TTL), verdict)
    return verdict


def build_adapter(panel, destination=None, *, credentials: dict | None = None) -> PanelAdapter:
    """Adapter for ``panel``. Pass ``destination`` ONLY when creating a NEW account: its ``target`` (group/inbound set) is merged over
    the panel config. Renewals, suspends, deletes and health checks call it without a destination and never touch the target."""
    if panel.kind == "mock" and not get_settings().allow_mock_providers:
        raise AppError("MOCK_PROVIDER_DISABLED", "Mock provisioning is disabled in this environment.", 503)
    if providers.enforces_egress_policy(panel.kind) and get_settings().env in {
        "staging",
        "production",
    }:  # upstream_bot talks Telegram, not HTTP
        if not _public_panel_url(panel.base_url) or (panel.config or {}).get("verify_tls") is False:
            raise AppError("PANEL_TLS_VERIFY_REQUIRED", "Panel connections require HTTPS and certificate verification.", 503)
    try:
        cls = ADAPTERS[panel.kind]
    except KeyError as exc:
        raise AppError("PROVIDER_UNKNOWN", "VPN provider is not configured.", 400) from exc
    if credentials is not None:  # a transient credential (PG-05 bootstrap / verification): used for this adapter only, never stored
        creds = dict(credentials)
    else:
        creds = json.loads(decrypt(panel.credentials_enc) or "{}") if panel.credentials_enc else {}
    config = merge_config(panel.config, getattr(destination, "target", None) if destination is not None else None)
    return cls(base_url=panel.base_url, credentials=creds, config=config)


def register(kind: str, cls: type) -> None:
    """Extension point for new panels (Marzban, Hiddify, ...)."""
    ADAPTERS[kind] = cls
    if providers.spec_for(kind) is None:  # a new family: declare it with the strict defaults (https transport, public URL only)
        providers.register_provider(
            providers.ProviderSpec(kind=kind, label=kind, adapter=f"{cls.__module__}:{cls.__qualname__}", transport="https")
        )


def seed_adapter(adapter, account):
    """Name-mapping adapters (upstream_bot) re-learn the upstream account name from VpnAccount.panel_ref. No-op for others."""
    remember = getattr(adapter, "remember", None)
    if callable(remember):
        snapshot = getattr(account, "delivery_snapshot", None) or {}  # R8: the link as it was delivered; the live link is the panel's
        remember(account.username, getattr(account, "panel_ref", None), snapshot.get("subscription_url"))
    return adapter
