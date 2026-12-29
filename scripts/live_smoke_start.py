"""``/start`` smoke (MASTER_SKILL section 9) inside the INSTALLED main bot, without sending anything to Telegram.

The bot's own update pipeline runs against the live Core with a dummy token, a throw-away state folder and a recorder in place of
the Telegram senders. It signs in as an EXISTING customer (``SMOKE_TELEGRAM_ID``), so no new user is created.

Run on the server:
    docker exec -i -e SMOKE_TELEGRAM_ID=<id> melorin-telegram_main-1 python - < scripts/live_smoke_start.py
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile

sys.path.insert(0, os.getcwd())

from runner import TelegramRunner  # noqa: E402


async def main() -> int:
    telegram_id = int(os.environ["SMOKE_TELEGRAM_ID"])
    sent: list[tuple[str, dict]] = []
    with tempfile.TemporaryDirectory() as folder:
        bot = TelegramRunner(token="0:smoke-dummy", offset_file=f"{folder}/offset.json")

        async def tg(method, payload=None, *args, **kwargs):
            sent.append((method, payload or {}))
            return {}

        async def send_photo(chat_id, png, caption, rows=None, **kwargs):
            sent.append(("sendPhoto", {"rows": rows, "reply": kwargs.get("reply")}))

        bot.tg, bot.send_photo = tg, send_photo
        failed = 0
        for attempt in (1, 2):
            sent.clear()
            user = {"id": telegram_id, "first_name": "smoke"}
            message = {"message_id": attempt, "chat": {"id": telegram_id, "type": "private"}, "from": user, "text": "/start"}
            await bot.handle({"update_id": attempt, "message": message})
            messages = [(m, p) for m, p in sent if m.startswith("send")]
            markup = [p.get("reply_markup", {}) for _, p in messages]
            persistent = bool(messages) and (messages[0][0] == "sendPhoto" and messages[0][1]["reply"] or "keyboard" in markup[0])
            ok = len(messages) == 1 and bool(persistent)
            failed += not ok
            kinds = [m for m, _ in messages]
            print(f"{'PASS' if ok else 'FAIL'}  9 /start #{attempt}: one message with the persistent keyboard  [{kinds}]")
        await bot.client.aclose()
    return 1 if failed else 0


sys.exit(asyncio.run(main()))
