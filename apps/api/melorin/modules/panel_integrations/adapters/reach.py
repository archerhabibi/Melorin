"""Which hosts and inbounds a PasarGuard group gives its members.

A group names inbounds (``inbound_tags``), single hosts (``host_ids``, newer builds) or both. A named host narrows its own
inbound to the named hosts; an inbound without a named host gives all of its hosts. A group with ``host_ids`` and no
``inbound_tags`` is complete and serves customers.

Pure functions, shared by the group picker and the health check so both always agree.
"""

from __future__ import annotations


def named_host_ids(group: dict) -> list[int]:
    return [int(h) for h in group.get("host_ids") or []]


def _own_tags(group: dict) -> list[str]:
    return [str(t) for t in group.get("inbound_tags") or [] if t]


def group_inbound_tags(group: dict, hosts: list[dict]) -> list[str]:
    """The inbounds the group lists, plus those of the hosts it names."""
    named = set(named_host_ids(group))
    via_hosts = [str(h["inbound_tag"]) for h in hosts if h.get("id") in named and h.get("inbound_tag")]
    return list(dict.fromkeys(_own_tags(group) + via_hosts))


def group_hosts(group: dict, hosts: list[dict]) -> list[dict]:
    """The hosts a member of the group is given (enabled or not)."""
    named = set(named_host_ids(group))
    chosen = [h for h in hosts if h.get("id") in named]
    whole = set(_own_tags(group)) - {str(h.get("inbound_tag")) for h in chosen}
    return chosen + [h for h in hosts if h.get("id") not in named and str(h.get("inbound_tag") or "") in whole]
