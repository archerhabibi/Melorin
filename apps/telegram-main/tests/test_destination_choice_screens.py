"""A customer of a manual bundle picks a destination in the bot; «بازگشت» must always lead one step back, never to the same screen."""

import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from runner import TelegramRunner  # noqa: E402
from tgmain.client import Ctx  # noqa: E402

A, B = {"id": "d1", "label": "آلمان"}, {"id": "d2", "label": "فرانسه"}


@pytest.fixture
def runner(tmp_path, monkeypatch):
    monkeypatch.setenv("MELORIN_CORE_URL", "http://core.invalid")
    monkeypatch.setenv("MELORIN_BOT_SERVICE_SECRET", "x" * 32)
    r = TelegramRunner(token="123:abc", offset_file=tmp_path / "offset.json")
    packages = [{"product_id": "p1", "name": "10G", "price": 1000, "currency": "IRT"}]
    r.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=packages)))
    r.shown = []

    async def store_info():
        return {"id": "s1"}

    async def screen(ctx, text, rows=None):
        r.shown.append([data for row in rows for _, data in row])

    r.store_info, r.screen = store_info, screen
    return r


def _offer(runner, *bundles):
    async def listed():
        return [
            {"id": f"b{i + 1}", "name": f"B{i + 1}", "selection_mode": "manual", "destinations": choices}
            for i, choices in enumerate(bundles)
        ]

    runner.bundles = listed


def _ctx():
    return Ctx(777, {"id": 777}, {"access_token": "t"}, 1)


async def _press(runner, data):
    prefix, _, rest = data.partition(":")
    await runner.callbacks[prefix](_ctx(), rest)


@pytest.mark.asyncio
async def test_back_from_the_packages_of_a_single_destination_leaves_them(runner):
    _offer(runner, [A])
    await runner.cmd_plans(_ctx(), "")
    assert runner.shown[-1] == ["plan:p1", "menu:home"]


@pytest.mark.asyncio
async def test_back_from_a_single_destination_returns_to_the_bundle_list(runner):
    _offer(runner, [A], [B])
    await runner.cmd_plans(_ctx(), "")
    await _press(runner, "bundle:b1")
    assert runner.shown[-1][-1] == "menu:plans"


@pytest.mark.asyncio
async def test_back_walks_from_packages_to_the_destination_list_and_then_home(runner):
    _offer(runner, [A, B])
    await runner.cmd_plans(_ctx(), "")
    assert runner.shown[-1] == ["dst:d1", "dst:d2", "menu:home"]
    await _press(runner, "dst:d2")
    assert runner.shown[-1][-1] == "bundle:b1"
    await _press(runner, "bundle:b1")
    assert runner.shown[-1] == ["dst:d1", "dst:d2", "menu:home"]  # one bundle only: there is no bundle list to go back to


def _core_refusing(runner, code, *, packages_status=200):
    """Quote and order are refused with ``code``; the package list still answers (or 404s)."""

    def answer(request):
        if request.method == "POST":
            return httpx.Response(409, json={"error": {"code": code, "message": "مقصد پر شد"}})
        if packages_status != 200:
            return httpx.Response(packages_status, json={"error": {"code": "NOT_FOUND", "message": "بسته فروش"}})
        return httpx.Response(200, json=[{"product_id": "p1", "name": "10G", "price": 1000, "currency": "IRT"}])

    runner.client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    runner.said = []

    async def send(chat_id, text, rows=None, **kw):
        runner.said.append(text)

    runner.send = send


@pytest.mark.asyncio
@pytest.mark.parametrize("press", ["qt:p1", "buy:p1"])
@pytest.mark.parametrize("code", ["DESTINATION_UNAVAILABLE", "DESTINATION_NOT_IN_BUNDLE", "BUNDLE_UNAVAILABLE"])
async def test_a_refused_choice_is_offered_again_with_what_is_sold_now(runner, press, code):
    _offer(runner, [A, B])
    await runner.cmd_plans(_ctx(), "")
    await _press(runner, "dst:d1")
    _core_refusing(runner, code)
    third = {"id": "d3", "label": "ترکیه"}
    _offer(runner, [B, third])  # d1 is no longer offered
    await _press(runner, press)
    assert runner.said == ["⚠️ مقصد پر شد"]
    assert runner.shown[-1] == ["dst:d2", "dst:d3", "menu:home"]
    assert "destination" not in runner._flow(_ctx())  # the dead choice is not sent again


@pytest.mark.asyncio
async def test_another_refusal_is_not_turned_into_a_new_choice(runner):
    from tgmain.errors import CoreError

    _offer(runner, [A, B])
    await runner.cmd_plans(_ctx(), "")
    await _press(runner, "dst:d1")
    _core_refusing(runner, "INSUFFICIENT_FUNDS")
    with pytest.raises(CoreError):
        await _press(runner, "buy:p1")
    assert runner.said == []


@pytest.mark.asyncio
async def test_packages_of_a_bundle_that_stopped_selling_lead_back_to_the_list(runner):
    _offer(runner, [A, B])
    await runner.cmd_plans(_ctx(), "")
    _core_refusing(runner, "BUNDLE_UNAVAILABLE", packages_status=404)
    _offer(runner)  # nothing is sold any more
    runner.screen = _record_text(runner)
    await _press(runner, "plans:0")
    assert "فعلاً سرویسی برای فروش موجود نیست." in runner.shown_text[-1]


def _record_text(runner):
    runner.shown_text = []

    async def screen(ctx, text, rows=None):
        runner.shown_text.append(text)

    return screen


MANY = [{"id": f"d{i}", "label": f"گزینه {i}"} for i in range(1, 121)]  # every group of a large panel


@pytest.mark.asyncio
async def test_many_destinations_are_shown_in_pages(runner):
    _offer(runner, MANY)
    await runner.cmd_plans(_ctx(), "")
    assert runner.shown[-1] == [f"dst:d{i}" for i in range(1, 9)] + ["noop", "noop", "dsts:1", "menu:home"]
    await _press(runner, "dsts:14")
    assert runner.shown[-1] == [f"dst:d{i}" for i in range(113, 121)] + ["dsts:13", "noop", "noop", "menu:home"]
    await _press(runner, "dst:d120")
    assert runner._flow(_ctx())["destination"] == "d120"


@pytest.mark.asyncio
async def test_a_page_of_a_list_that_shrank_shows_what_is_left(runner):
    _offer(runner, MANY)
    await runner.cmd_plans(_ctx(), "")
    _offer(runner, [A, B])
    await _press(runner, "dsts:5")
    assert runner.shown[-1] == ["dst:d1", "dst:d2", "menu:home"]
