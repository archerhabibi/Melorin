"""Panel addresses as admins paste them, reduced to the API root a request (and a stored credential) really goes to."""

from urllib.parse import urlsplit, urlunsplit

from melorin.modules.panel_integrations.adapters.base import ErrorKind, PanelError


def api_root(raw: str) -> str:
    """The API root behind whatever was pasted: the dashboard's address bar (``…/dashboard/#/login``) works too."""
    invalid = PanelError(ErrorKind.PERMANENT, "pasarguard: invalid base_url")
    try:
        parts = urlsplit((raw or "").strip())
        _ = parts.port  # raises on a port outside 0-65535, which would otherwise surface as a crash deep in the transport
    except ValueError as e:
        raise invalid from e
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise invalid
    # The query, the fragment and the dashboard path are not part of the API root; a reverse-proxy prefix before them is.
    path = parts.path.rstrip("/").removesuffix("/dashboard")
    return urlunsplit((parts.scheme, parts.netloc, path, "", "")).rstrip("/")
