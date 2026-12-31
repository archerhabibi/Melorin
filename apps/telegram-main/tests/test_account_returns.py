import asyncio
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tgmain.errors import CoreError  # noqa: E402
from tgmain.handlers.accounts import AccountsMixin  # noqa: E402
from tgmain.ui import b64  # noqa: E402

ACCOUNT_ID = str(uuid.uuid4())
TOKEN = b64(ACCOUNT_ID)


class Ctx:
    chat_id = 123


class Bot(AccountsMixin):
    def __init__(self, *, fail_preview=None):
        self.calls = []
        self.screens = []
        self.fail_preview = fail_preview

    async def _find_account(self, _ctx, account_id):
        assert account_id == ACCOUNT_ID
        return {"id": account_id, "username": "return-user", "can_return": True}

    async def store_info(self):
        return {"id": "store-1"}

    async def api(self, _ctx, method, path, **kwargs):
        self.calls.append((method, path, kwargs))
        if path.endswith("/return-preview"):
            if self.fail_preview:
                raise CoreError(self.fail_preview, "پنل مقصد پاسخ‌گو نیست")
            return {
                "eligible": True, "estimated": True, "estimated_refund": 722930,
                "estimated_deduction": 27070, "currency": "IRT", "usage_bytes": 2 * 1024**3,
                "limit_bytes": 50 * 1024**3, "free_mb": 200, "max_usage_percent": 5,
                "max_days": 3, "notice": "مبلغ نهایی پس از توقف اکانت محاسبه می‌شود.",
            }
        if path.endswith("/return-rules"):
            return {"text": "حداکثر ۲ مرجوعی خودکار در ۳۰ روز"}
        if method == "POST":
            return {
                "id": str(uuid.uuid4()), "status": "pending_admin", "refund_amount": 722930,
                "deducted_amount": 27070, "currency": "IRT", "message": "در انتظار بررسی مدیر",
            }
        return {}

    async def screen(self, _ctx, text, rows=None):
        self.screens.append((text, rows or []))


def run(coro):
    return asyncio.run(coro)


def buttons(bot):
    return [button for row in bot.screens[-1][1] for button in row]


def test_return_preview_shows_estimate_and_reason_choices():
    bot = Bot()
    run(bot.cb_return(Ctx(), TOKEN))
    text, _ = bot.screens[-1]
    assert "722,930" in text
    assert "27,070" in text
    callbacks = [callback for _, callback in buttons(bot)]
    assert f"rreason:{TOKEN}:not_connecting" in callbacks
    assert f"rreason:{TOKEN}:slow_speed" in callbacks
    assert f"rreason:{TOKEN}:wrong_purchase" in callbacks
    assert f"rreason:{TOKEN}:other" in callbacks
    assert all(len(callback.encode()) <= 64 for callback in callbacks)


def test_reason_selection_requires_a_second_explicit_confirmation():
    bot = Bot()
    run(bot.cb_return_reason(Ctx(), f"{TOKEN}:slow_speed"))
    text, _ = bot.screens[-1]
    assert "سرعت کم" in text
    assert any(callback == f"rtc:{TOKEN}:slow_speed" for _, callback in buttons(bot))
    assert not any(method == "POST" for method, _, _ in bot.calls)


def test_final_confirmation_posts_reason_and_confirmation_to_core():
    bot = Bot()
    run(bot.cb_return_confirm(Ctx(), f"{TOKEN}:wrong_purchase"))
    posts = [(method, path, kwargs) for method, path, kwargs in bot.calls if method == "POST"]
    assert len(posts) == 1
    assert posts[0][2]["json"] == {"reason": "wrong_purchase", "confirm": True}
    assert "در انتظار بررسی مدیر" in bot.screens[-1][0]


def test_panel_unavailable_stops_before_reason_or_confirmation():
    bot = Bot(fail_preview=503)
    run(bot.cb_return(Ctx(), TOKEN))
    assert "پاسخ‌گو نیست" in bot.screens[-1][0]
    assert not any(callback.startswith("rreason:") for _, callback in buttons(bot))


def test_invalid_reason_is_rejected():
    bot = Bot()
    try:
        run(bot.cb_return_confirm(Ctx(), f"{TOKEN}:free_text"))
    except CoreError as exc:
        assert exc.status == 400
    else:
        raise AssertionError("invalid reason should be rejected")
