"""The group picker's listing: names with their real state, and an honest answer when the role may only read names."""

import httpx
import pytest

from melorin.modules.panel_integrations.adapters.base import PanelError
from melorin.modules.panel_integrations.adapters.pasarguard import PasarGuardAdapter

FULL = {
    "groups": [
        {"id": 1, "name": "germany", "is_disabled": False, "total_users": 12, "inbound_tags": ["vless", "trojan"]},
        {"id": 4, "name": "old", "is_disabled": True, "total_users": 0, "inbound_tags": []},
    ],
    "total": 2,
}
SIMPLE = {"groups": [{"id": 1, "name": "germany"}, {"id": 4, "name": "old"}], "total": 2}


def adapter(answers: dict[str, tuple[int, object]], seen: list[str] | None = None) -> PasarGuardAdapter:
    def handle(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request.url.path)
        status, body = answers.get(request.url.path, (404, {"detail": "Not Found"}))
        return httpx.Response(status, json=body)

    return PasarGuardAdapter(
        base_url="https://panel.example.com", credentials={"api_key": "k"}, transport=httpx.MockTransport(handle)
    )


async def test_groups_carry_names_state_users_and_inbounds():
    listing = await adapter({"/api/groups": (200, FULL), "/api/user_templates": (200, [])}).list_targets()

    assert listing["details_available"] is True and listing["templates_available"] is True
    assert listing["groups"] == [
        {"id": 1, "name": "germany", "disabled": False, "total_users": 12, "inbound_tags": ["vless", "trojan"]},
        {"id": 4, "name": "old", "disabled": True, "total_users": 0, "inbound_tags": []},
    ]


@pytest.mark.parametrize("status", [403, 404])
async def test_a_role_without_group_read_still_gets_the_names(status):
    listing = await adapter(
        {"/api/groups": (status, {"detail": "no"}), "/api/groups/simple": (200, SIMPLE), "/api/user_templates": (403, {})}
    ).list_targets()

    assert listing["details_available"] is False and listing["templates_available"] is False
    assert listing["groups"][1] == {"id": 4, "name": "old", "disabled": None, "total_users": None, "inbound_tags": None}


@pytest.mark.parametrize("status", [401, 500])
async def test_a_real_failure_is_not_hidden_behind_the_names_only_fallback(status):
    seen: list[str] = []

    with pytest.raises(PanelError) as caught:
        await adapter({"/api/groups": (status, {"detail": "boom"})}, seen).list_targets()

    assert caught.value.status == status
    assert "/api/groups/simple" not in seen
