"""The reseller decides returns and refunds from his bot: what he sees and which Core route each button calls."""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "telegram-main"))

from tgreseller.sales import OwnerSalesMixin, quote_text, return_buttons, return_text  # noqa: E402

ROW = {"id": "r1", "status": "pending_admin", "username": "<a>", "customer_name": "مینا", "order_number": "ORD-1", "reason": "slow_speed",
       "used_bytes": 2 * 1024**3, "limit_bytes": 50 * 1024**3, "returns_in_window": 3, "refund_amount": 722930, "deducted_amount": 27070, "currency": "IRT"}
QUOTE = {"number": "ORD-1", "currency": "IRT", "customer_refund": 750000, "reseller_cost": 500000, "cost_returned": 453000, "message": "به نسبت مصرف"}


class Bot(OwnerSalesMixin):
    def __init__(self, *, owner=True, answers=None):
        self.owner, self.answers, self.calls, self.sent = owner, answers or {}, [], []

    async def _owner_only(self, ctx):
        return self.owner

    async def store_info(self):
        return {"id": "s1"}

    async def api(self, ctx, method, path, json=None):
        self.calls.append((method, path, json))
        for part, answer in self.answers.items():
            if part in path:
                return answer
        return {}

    async def send(self, chat_id, text, rows=None, *, html=False):
        self.sent.append((text, rows))


CTX = SimpleNamespace(chat_id=1)
BASE = "/api/v1/stores/s1/reseller"


def test_return_card_is_escaped_and_offers_the_right_buttons():
    text = return_text(ROW)
    assert "&lt;a&gt;" in text and "منتظر تصمیم شما" in text
    assert [data for _label, data in return_buttons(ROW)[0]] == ["rt:r1:1", "rt:r1:0"]
    assert return_buttons({**ROW, "status": "restore_failed"})[0][0][1] == "rt:r1:r"
    assert return_buttons({**ROW, "status": "disabling"}) == []


def test_each_decision_calls_its_core_route():
    bot = Bot(answers={"approve": {"status": "refunded"}, "reject": {"status": "rejected"}})
    for data in ("r1:1", "r1:0", "r1:r"):
        asyncio.run(bot.cb_return_decide(CTX, data))
    assert [(m, p) for m, p, _ in bot.calls] == [("POST", f"{BASE}/account-returns/r1/{a}") for a in ("approve", "reject", "retry")]
    assert bot.calls[1][2]["reason"]


def test_refund_shows_the_quote_and_moves_money_only_after_the_yes_button():
    bot = Bot(answers={"refund-quote": QUOTE, "/refund": QUOTE})
    asyncio.run(bot.cb_refund_ask(CTX, "o1"))
    assert [m for m, *_ in bot.calls] == ["GET"]
    assert bot.sent[-1][1][0][0][1] == "rfy:o1" and "453" in quote_text(QUOTE).replace(",", "").replace("٬", "")
    asyncio.run(bot.cb_refund_do(CTX, "o1"))
    assert bot.calls[-1][:2] == ("POST", f"{BASE}/orders/o1/refund")


def test_a_stranger_reaches_no_core_route():
    bot = Bot(owner=False)
    asyncio.run(bot.cb_return_decide(CTX, "r1:1"))
    asyncio.run(bot.cb_refund_do(CTX, "o1"))
    asyncio.run(bot.cmd_owner_returns(CTX, ""))
    assert bot.calls == []
