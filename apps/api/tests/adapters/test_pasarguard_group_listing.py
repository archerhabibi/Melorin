"""The group picker's listing: names with their real state, and an honest answer when the role may only read names."""

import asyncio
import httpx
import pytest

from melorin.modules.panel_integrations.addresses import api_root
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

    return PasarGuardAdapter(base_url="https://panel.example.com", credentials={"api_key": "k"}, transport=httpx.MockTransport(handle))


async def test_groups_carry_names_state_users_and_inbounds():
    listing = await adapter({"/api/groups": (200, FULL), "/api/user_templates": (200, [])}).list_targets()

    assert listing["details_available"] is True and listing["templates_available"] is True
    assert listing["groups"] == [
        {"id": 1, "name": "germany", "disabled": False, "total_users": 12, "inbound_tags": ["vless", "trojan"], "host_ids": []},
        {"id": 4, "name": "old", "disabled": True, "total_users": 0, "inbound_tags": [], "host_ids": []},
    ]


@pytest.mark.parametrize("status", [403, 404])
async def test_a_role_without_group_read_still_gets_the_names(status):
    listing = await adapter(
        {"/api/groups": (status, {"detail": "no"}), "/api/groups/simple": (200, SIMPLE), "/api/user_templates": (403, {})}
    ).list_targets()

    assert listing["details_available"] is False and listing["templates_available"] is False
    assert listing["groups"][1] == {"id": 4, "name": "old", "disabled": None, "total_users": None, "inbound_tags": None, "host_ids": None}


# A group made of single hosts, as a real panel returns it: no inbound_tags at all.
BY_HOST = {"groups": [{"id": 2, "name": "VIP1", "is_disabled": False, "total_users": 1, "inbound_tags": [], "host_ids": [12]}], "total": 1}


@pytest.mark.parametrize(
    ("hosts", "inbounds"),
    [((200, [{"id": 12, "inbound_tag": "ws-8880"}, {"id": 13, "inbound_tag": "other"}]), ["ws-8880"]), ((403, {}), None)],
)
async def test_a_group_of_single_hosts_shows_their_inbounds_or_says_unknown(hosts, inbounds):
    listing = await adapter({"/api/groups": (200, BY_HOST), "/api/hosts": hosts, "/api/user_templates": (200, [])}).list_targets()

    assert listing["groups"][0]["host_ids"] == [12]
    assert listing["groups"][0]["inbound_tags"] == inbounds


async def test_hosts_are_not_read_for_a_panel_whose_groups_name_none():
    seen: list[str] = []
    await adapter({"/api/groups": (200, FULL), "/api/user_templates": (200, [])}, seen).list_targets()

    assert "/api/hosts" not in seen


@pytest.mark.parametrize("status", [401, 500])
async def test_a_real_failure_is_not_hidden_behind_the_names_only_fallback(status):
    seen: list[str] = []

    with pytest.raises(PanelError) as caught:
        await adapter({"/api/groups": (status, {"detail": "boom"})}, seen).list_targets()

    assert caught.value.status == status
    assert "/api/groups/simple" not in seen


@pytest.mark.parametrize(
    "pasted",
    [
        "https://panel.example.com:8000",
        "https://panel.example.com:8000/",
        "https://panel.example.com:8000/dashboard/",
        "https://panel.example.com:8000/dashboard/#/login",
        "  https://panel.example.com:8000/?lang=fa  ",
    ],
)
def test_the_dashboards_address_bar_is_accepted_as_the_panel_address(pasted):
    assert api_root(pasted) == "https://panel.example.com:8000"


def test_a_reverse_proxy_prefix_is_part_of_the_address():
    assert api_root("https://example.com/secret-path/dashboard/#/users") == "https://example.com/secret-path"


@pytest.mark.parametrize("bad", ["", "panel.example.com", "ftp://panel.example.com", "https://panel.example.com:99999"])
def test_an_address_that_cannot_be_reached_is_refused_up_front(bad):
    with pytest.raises(PanelError, match="invalid base_url"):
        api_root(bad)


async def test_a_pasted_key_loses_spaces_line_breaks_and_invisible_marks():
    sent: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(request.headers["x-api-key"])
        return httpx.Response(200, json=FULL if request.url.path == "/api/groups" else [])

    panel = PasarGuardAdapter(
        base_url="https://panel.example.com", credentials={"api_key": "\u200f pg_key_ab\ncd\u200c "}, transport=httpx.MockTransport(handle)
    )
    await panel.list_targets()

    assert set(sent) == {"pg_key_abcd"}


async def test_a_key_that_cannot_go_into_a_header_is_reported_not_crashed_on():
    panel = PasarGuardAdapter(base_url="https://panel.example.com", credentials={"api_key": "کلید"})

    with pytest.raises(PanelError, match="cannot be sent"):
        await panel.list_targets()


# ---------------------------------------------------------------------------------------------- users in service per group
def counting_adapter(totals: dict, seen: list | None = None, status: int = 200) -> PasarGuardAdapter:
    def handle(request: httpx.Request) -> httpx.Response:
        q = request.url.params
        if seen is not None:
            seen.append(dict(q))
        return httpx.Response(status, json={"users": [], "total": totals.get((int(q["group"]), q["status"]))})

    return PasarGuardAdapter(base_url="https://panel.example.com", credentials={"api_key": "k"}, transport=httpx.MockTransport(handle))


async def test_users_in_service_are_the_active_and_the_waiting_ones():
    seen: list = []
    totals = {(1, "active"): 5, (1, "on_hold"): 2, (4, "active"): 0, (4, "on_hold"): 0}

    assert await counting_adapter(totals, seen).live_group_users([1, 4]) == {1: 7, 4: 0}
    assert {q["status"] for q in seen} == {"active", "on_hold"} and {q["limit"] for q in seen} == {"1"}


async def test_a_group_the_panel_gives_no_number_for_is_left_out():
    totals = {(1, "active"): 5, (1, "on_hold"): 2, (4, "active"): 3}  # no on_hold total for group 4

    assert await counting_adapter(totals).live_group_users([1, 4]) == {1: 7}


async def test_a_role_that_may_not_list_users_gets_an_error_not_a_zero():
    with pytest.raises(PanelError):
        await counting_adapter({}, status=403).live_group_users([1])


def flaky_adapter(fail: dict, calls: list | None = None) -> PasarGuardAdapter:
    """``fail``: group id -> how many of its requests time out before the panel answers again."""
    left = dict(fail)

    def handle(request: httpx.Request) -> httpx.Response:
        group = int(request.url.params["group"])
        if calls is not None:
            calls.append(group)
        if left.get(group, 0) > 0:
            left[group] -= 1
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, json={"users": [], "total": 1})

    return PasarGuardAdapter(base_url="https://panel.example.com", credentials={"api_key": "k"}, transport=httpx.MockTransport(handle))


async def test_one_slow_answer_is_asked_again():
    assert await flaky_adapter({2: 1}).live_group_users([1, 2, 3]) == {1: 2, 2: 2, 3: 2}


async def test_a_group_that_keeps_failing_is_unknown_and_the_others_are_still_counted():
    assert await flaky_adapter({2: 99}).live_group_users([1, 2, 3]) == {1: 2, 3: 2}


async def test_a_panel_that_stopped_answering_is_not_asked_about_every_group():
    calls: list = []
    groups = list(range(1, 49))

    with pytest.raises(PanelError):
        await flaky_adapter(dict.fromkeys(groups, 99), calls).live_group_users(groups)

    assert len(calls) < 30


async def test_a_slow_panel_costs_the_late_groups_not_the_whole_reading(monkeypatch):
    monkeypatch.setattr("melorin.modules.panel_integrations.adapters.pasarguard.nodes._LIVE_BUDGET", 0.3)

    async def handle(request: httpx.Request) -> httpx.Response:
        if int(request.url.params["group"]) == 2:
            await asyncio.sleep(30)
        return httpx.Response(200, json={"users": [], "total": 1})

    adapter = PasarGuardAdapter(base_url="https://panel.example.com", credentials={"api_key": "k"}, transport=httpx.MockTransport(handle))

    assert await asyncio.wait_for(adapter.live_group_users([1, 2, 3]), 5) == {1: 2, 3: 2}


async def test_no_group_means_nothing_to_ask():
    assert await counting_adapter({}).live_group_users([]) == {}
