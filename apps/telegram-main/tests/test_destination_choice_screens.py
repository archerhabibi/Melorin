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
