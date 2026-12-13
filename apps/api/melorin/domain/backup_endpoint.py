"""The S3 endpoint an admin may point the off-site backup at (audit R-10). Pure: callers resolve names and pass the addresses in.

The endpoint is typed into the admin panel and then contacted by the server itself (``rclone`` in the API container for the connection
test, in the worker for every backup), so it gets the same outbound policy as the other admin-supplied hosts (``domain.netpolicy``):
https, no credentials in the URL, a public name that resolves only to public addresses. A self-hosted MinIO on a private network is a
legitimate setup, but "reach the private network" must not be something a panel account can switch on for itself, so that exception
is an operator setting (``MELORIN_BACKUP_S3_ALLOW_PRIVATE_ENDPOINT``), never a field of the admin form.
"""

from collections.abc import Iterable
from urllib.parse import urlsplit

from melorin.domain import netpolicy


class BackupEndpointError(ValueError):
    """The endpoint is not acceptable; the message says why (shown to the admin)."""


def check(url: str, *, allow_private: bool = False, resolved_ips: Iterable[str] = ()) -> str:
    """Return the endpoint when it may be used, else raise ``BackupEndpointError``. An empty endpoint means "AWS S3" and is fine."""
    url = (url or "").strip()
    if not url:
        return url
    parts = urlsplit(url)
    try:
        parts.port  # noqa: B018 - a malformed port raises here
    except ValueError:
        raise BackupEndpointError("the port is not valid") from None
    if parts.scheme not in ("https",) + (("http",) if allow_private else ()):
        raise BackupEndpointError("only https endpoints are allowed")
    if not parts.hostname or parts.username or parts.password:
        raise BackupEndpointError("the address must be a host name without credentials")
    if parts.query or parts.fragment:
        raise BackupEndpointError("the address must not carry a query or fragment")
    if allow_private:  # the operator opted in (self-hosted MinIO): the network position is theirs to judge
        return url
    host = parts.hostname.lower()
    numeric = netpolicy.parse_numeric_host(host)  # also catches 127.1 / 0x7f.1 / 2130706433
    if numeric is not None:
        if netpolicy.is_forbidden_ip(numeric):
            raise BackupEndpointError("a private or reserved address is not allowed")
    elif "." not in host or host == "localhost" or host.endswith((".local", ".internal", ".localhost", ".lan", ".home.arpa")):
        raise BackupEndpointError("an internal host name is not allowed")
    for raw in resolved_ips:
        if netpolicy.is_forbidden_ip(raw):
            raise BackupEndpointError("the host name resolves to a private or reserved address")
    return url
