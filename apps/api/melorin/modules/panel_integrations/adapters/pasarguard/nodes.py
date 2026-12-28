"""PasarGuard infrastructure listings: groups, user templates, destination picker (and, below, nodes)."""

import asyncio
import logging
from typing import TYPE_CHECKING, Any
from melorin.modules.panel_integrations.adapters.base import ErrorKind, PanelError
from melorin.modules.panel_integrations.adapters.pasarguard.core import as_rows
from melorin.modules.panel_integrations.adapters.reach import group_inbound_tags, named_host_ids

NODE_PAGE = 100
NODE_MAX_PAGES = 50  # 5,000 nodes: far beyond any real panel, but a runaway loop is never acceptable
_LIVE_GIVE_UP = 3  # groups lost one after another: the panel stopped answering, stop asking
# Seconds for one whole live reading. The health job has 120 s for every panel together; a panel that answers slowly
# must cost the counts it did not deliver, never the job (and with it the capacity reading that keeps sales open).
_LIVE_BUDGET = 45.0

log = logging.getLogger("melorin.panel_integrations.pasarguard")


class NodesMixin:
    if TYPE_CHECKING:  # what the host adapter class provides to this mixin (declared for the type checker only)

        async def _req(self, method: str, path: str, *, ok404: bool = False, ok409: bool = False, **kw: Any) -> Any: ...

    async def list_groups(self) -> list[dict]:
        """Admin helper to pick group_ids."""
        data = await self._req("GET", "/api/groups/simple", ok404=True)
        if data is None:
            data = await self._req("GET", "/api/groups")
        if isinstance(data, dict):
            data = data.get("groups") or []
        return [g for g in data if isinstance(g, dict)]

    async def list_templates(self) -> list[dict]:
        """Admin helper to pick user_template_id (ready-made user settings: groups + volume + time)."""
        data = await self._req("GET", "/api/user_templates", ok404=True)
        if isinstance(data, dict):
            data = data.get("user_templates") or data.get("templates") or []
        return [t for t in (data or []) if isinstance(t, dict)]

    async def list_groups_detailed(self) -> tuple[list[dict], bool]:
        """Groups for the admin picker, and whether the panel also told us their details (state, users, inbounds).

        ``GET /api/groups`` needs ``groups.read``; a role with only ``groups.read_simple`` gets the names from
        ``/api/groups/simple``, and the details are then reported as unknown (``None``), never as "enabled, no users".
        """
        try:
            rows, detailed = await self.list_groups_full(), True
        except PanelError as exc:
            if exc.status not in (403, 404):
                raise
            rows, detailed = await self.list_groups(), False
        hosts: list[dict] = []
        if detailed and any(g.get("host_ids") for g in rows):
            try:
                hosts = await self.list_hosts()  # only to name the inbounds behind the hosts a group lists
            except PanelError:
                hosts = []  # no hosts.read: the group's host count is still shown, its inbound names stay unknown
        groups: dict[int, dict] = {}
        for g in rows:
            if g.get("id") is None:
                continue
            gid = int(g["id"])
            named = named_host_ids(g)
            tags = None
            if detailed and g.get("inbound_tags") is not None:
                tags = group_inbound_tags(g, hosts) or (None if named and not hosts else [])
            users = g.get("total_users")
            groups[gid] = {
                "id": gid,
                "name": str(g.get("name") or gid),
                "disabled": bool(g.get("is_disabled", False)) if detailed else None,
                "total_users": int(users) if detailed and users is not None else None,
                "inbound_tags": tags,
                "host_ids": named if detailed else None,
            }
        return list(groups.values()), detailed

    async def list_targets(self) -> dict:
        """Everything an admin can aim a server at: ``{"groups": [...], "templates": [...]}`` in a flat, UI-ready shape."""
        groups, detailed = await self.list_groups_detailed()
        templates_available = True
        try:
            templates = [
                {
                    "id": int(t["id"]),
                    "name": str(t.get("name") or t["id"]),
                    "data_limit": int(t.get("data_limit") or 0),
                    "expire_duration": int(t.get("expire_duration") or 0),
                    "group_ids": [int(g) for g in (t.get("group_ids") or [])],
                    "disabled": bool(t.get("is_disabled", False)),
                }
                for t in await self.list_templates()
                if t.get("id") is not None
            ]
        except PanelError:
            templates, templates_available = [], False  # an older build or a role without template access: groups still work
        return {
            "kind": "pasarguard",
            "groups": groups,
            "templates": templates,
            "details_available": detailed,
            "templates_available": templates_available,
        }

    # ------------------------------------------------------------------ capacity listings (CapacityOps, PG-08)
    async def _paged(self, path: str, *keys: str) -> list[dict]:
        rows: list[dict] = []
        for page in range(NODE_MAX_PAGES):
            data = await self._req("GET", path, params={"limit": NODE_PAGE, "offset": page * NODE_PAGE})
            batch = as_rows(data, *keys)
            rows.extend(batch)
            total = data.get("total") if isinstance(data, dict) else None
            if len(batch) < NODE_PAGE or (isinstance(total, int) and len(rows) >= total):
                break
        return rows

    async def list_groups_full(self) -> list[dict]:
        """Every group with ``total_users``, ``is_disabled`` and its ``inbound_tags`` (what ``/groups/simple`` leaves out)."""
        return [g for g in await self._paged("/api/groups", "groups", "items") if g.get("id") is not None]

    async def live_group_users(self, group_ids: list[int]) -> dict[int, int]:
        """Users of each group that are in service or wait for their first connection (``active`` + ``on_hold``). The group
        list only has ``total_users``, which keeps expired and used-up ones.

        A group without an answer is left out (unknown), never the whole reading: one slow request among the hundred of a
        large panel must not blind ``least_active``. A failed request is asked once more, and groups not answered within
        ``_LIVE_BUDGET`` seconds are left out too. Raises ``PanelError`` when the panel refuses the request (every group
        would be refused) or stopped answering."""
        gate = asyncio.Semaphore(4)
        failed_in_a_row = 0
        lost: list[PanelError] = []

        async def ask(params: dict[str, str | int]) -> object:
            try:
                return await self._req("GET", "/api/users", params=params)
            except PanelError as exc:
                if exc.kind == ErrorKind.PERMANENT:
                    raise
                return await self._req("GET", "/api/users", params=params)

        async def count(group_id: int) -> int | None:
            nonlocal failed_in_a_row
            total = 0
            async with gate:
                if failed_in_a_row >= _LIVE_GIVE_UP:
                    return None
                for status in ("active", "on_hold"):
                    try:
                        data = await ask({"group": group_id, "status": status, "limit": 1, "load_sub": "false"})
                    except PanelError as exc:
                        if exc.kind == ErrorKind.PERMANENT:
                            raise
                        failed_in_a_row += 1
                        lost.append(exc)
                        return None
                    failed_in_a_row = 0
                    found = data.get("total") if isinstance(data, dict) else None
                    if not isinstance(found, int):
                        return None
                    total += found
            return total

        if not group_ids:
            return {}
        tasks = {asyncio.ensure_future(count(g)): g for g in group_ids}
        try:
            done, late = await asyncio.wait(tasks, timeout=_LIVE_BUDGET, return_when=asyncio.FIRST_EXCEPTION)
            for task in done:
                if (error := task.exception()) is not None:
                    raise error
        finally:  # a refusal or the budget ends the reading: do not leave the other requests running
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        if failed_in_a_row >= _LIVE_GIVE_UP:
            raise lost[-1]
        if late:
            log.warning("live user count: %d of %d groups not answered in %.0f s", len(late), len(group_ids), _LIVE_BUDGET)
        counted = {g: task.result() for task, g in tasks.items() if task in done}
        return {g: n for g, n in counted.items() if n is not None}

    async def list_hosts(self) -> list[dict]:
        """Every host (``inbound_tag``, ``is_disabled``, ...): a group serves customers only through an enabled host."""
        return await self._paged("/api/hosts", "hosts", "items")

    async def list_inbound_details(self) -> list[dict]:
        data = await self._req("GET", "/api/inbounds/details", ok404=True)
        return as_rows(data, "inbounds", "items")

    # ------------------------------------------------------------------ templates (TemplateOps, PG-09)
    @staticmethod
    def _template_body(spec: dict) -> dict:
        """Only the fields a package defines; absolute values so a repeated call changes nothing."""
        body: dict = {}
        for key in ("name", "username_prefix", "username_suffix", "status", "data_limit_reset_strategy"):
            if spec.get(key) is not None:
                body[key] = spec[key]
        for key in ("data_limit", "expire_duration", "hwid_limit", "on_hold_timeout"):
            if spec.get(key) is not None:
                body[key] = int(spec[key])
        if spec.get("group_ids") is not None:
            body["group_ids"] = [int(g) for g in spec["group_ids"]]
        if spec.get("reset_usages") is not None:
            body["reset_usages"] = bool(spec["reset_usages"])
        return body

    async def create_template(self, spec: dict) -> dict:
        body = self._template_body(spec)
        if not body.get("name") or not body.get("group_ids"):
            raise PanelError(ErrorKind.PERMANENT, "pasarguard: a template needs a name and at least one group")
        out = await self._req("POST", "/api/user_template", json=body)
        return out if isinstance(out, dict) else {}

    async def update_template(self, template_id: int, spec: dict) -> dict:
        out = await self._req("PUT", f"/api/user_template/{int(template_id)}", json=self._template_body(spec))
        return out if isinstance(out, dict) else {}

    async def set_template_disabled(self, template_id: int, disabled: bool) -> dict:
        action = "disable" if disabled else "enable"
        out = await self._req("POST", f"/api/user_templates/bulk/{action}", json={"ids": [int(template_id)]})
        return out if isinstance(out, dict) else {}

    # ------------------------------------------------------------------ nodes (NodeOps)
    async def list_nodes(self) -> list[dict]:
        """Every node with its status (``connected|connecting|error|disabled|limited``) and error ``message``. Read-only, paged."""
        rows: list[dict] = []
        for page in range(NODE_MAX_PAGES):
            data = await self._req("GET", "/api/nodes", params={"limit": NODE_PAGE, "offset": page * NODE_PAGE})
            batch = as_rows(data, "nodes", "items")
            rows.extend(batch)
            total = data.get("total") if isinstance(data, dict) else None
            if len(batch) < NODE_PAGE or (isinstance(total, int) and len(rows) >= total):
                break
        return rows

    async def get_node(self, node_id: int) -> dict | None:
        data = await self._req("GET", f"/api/node/{int(node_id)}", ok404=True)
        return data if isinstance(data, dict) and data else None

    async def reconnect_node(self, node_id: int) -> None:
        """Ask the panel to re-establish its connection to one node (safe to repeat)."""
        await self._req("POST", f"/api/node/{int(node_id)}/reconnect")

    # ------------------------------------------------------------------ settings (SettingsOps, read-only)
    async def get_settings(self) -> dict:
        data = await self._req("GET", "/api/settings")
        return data if isinstance(data, dict) else {}
