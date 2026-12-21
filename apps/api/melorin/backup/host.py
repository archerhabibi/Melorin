"""The two host names a backup remembers about the server it was made on, and the one strict rule they must obey.

They are not secrets (they are public DNS names), so they sit in the signed manifest and not in the encrypted key file. A restore may
offer to keep them (``--domain backup``); they then end up on lines of ``.env`` and in the proxy's configuration, so only a plain DNS
name is ever accepted: from the environment when a backup is made, and from the manifest when one is read.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

HOST_KEYS = ("domain", "admin_domain")  # the store (sales site) and the admin panel
ENV_NAMES = {"domain": "MELORIN_DOMAIN", "admin_domain": "MELORIN_ADMIN_DOMAIN"}  # the ``.env`` line each one lives on
# The same rule as ``valid_domain`` in scripts/lib/common.sh, which is what the installer and the domain menu enforce.
_HOSTNAME_RE = re.compile(r"([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+([a-z]{2,}|xn--[a-z0-9-]{2,})")


def valid_hostname(value: object) -> bool:
    return isinstance(value, str) and len(value) <= 253 and _HOSTNAME_RE.fullmatch(value) is not None


def host_from_env(domain: str, admin_domain: str) -> dict[str, str]:
    """What a backup records: the values that are a valid host name. An empty value, ``localhost`` or a typo is left out instead of
    failing a backup over a cosmetic field."""
    found = {"domain": domain.strip().lower(), "admin_domain": admin_domain.strip().lower()}
    return {key: value for key, value in found.items() if valid_hostname(value)}


def parse_host(value: object) -> dict[str, str]:
    """The ``host`` member of a manifest, strictly: an object whose known members are valid host names. Members this version does not
    know are ignored (a later version may add some), but a known one that is not a host name refuses the manifest: the value is about
    to be written into ``.env``."""
    if not isinstance(value, Mapping):
        raise ValueError(f"host must be an object, got {type(value).__name__}")
    host: dict[str, str] = {}
    for key in HOST_KEYS:
        if key not in value:
            continue
        if not valid_hostname(value[key]):
            raise ValueError(f"host.{key} is not a valid host name")
        host[key] = value[key]
    return host
