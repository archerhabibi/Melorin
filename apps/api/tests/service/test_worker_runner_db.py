"""Phase 4: outbox worker (claim/lease, retry/backoff, notifications, revoke/rollback) against real tables."""

from __future__ import annotations

import asyncio
import datetime as dt
import types
import uuid

import pytest
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from _db import make_order, make_product, make_store, make_user, open_schema_engine
from melorin.channels.telegram.bot_api import TelegramApiError
from melorin.core import events
from melorin.core.crypto import encrypt
from melorin.core.db import utcnow
from melorin.kernel.models.identity import Identity
from melorin.kernel.models.notifications import Notification
from melorin.kernel.models.stores import StoreMembership
from melorin.kernel.models.system import OutboxEvent
from melorin.kernel.models.vpn import Panel, VpnAccount
from melorin.kernel.models.webhooks import WebhookDelivery, WebhookEndpoint
from melorin.worker import runner


@pytest.fixture
async def maker(monkeypatch):
    async with open_schema_engine() as engine:
        m = async_sessionmaker(engine, expire_on_commit=False)
        monkeypatch.setattr(runner, "session_factory", lambda: m)
        yield m


def _aware(value):
    """SQLite hands back naive datetimes; PostgreSQL aware ones. Compare in UTC either way."""
    return value if value.tzinfo else value.replace(tzinfo=dt.UTC)


def _event(topic="x.unknown", payload=None, **kw):
    return OutboxEvent(topic=topic, payload=payload or {}, **kw)


# --- claim_batch ---------------------------------------------------------------------------------------------------


async def test_claim_batch_takes_due_pending_rows_in_order_and_marks_them_processing(maker):
    now = utcnow()
    async with maker() as s:
        s.add_all(
            [
                _event(created_at=now - dt.timedelta(minutes=3), dedup_key="a"),
                _event(created_at=now - dt.timedelta(minutes=2), dedup_key="b"),
                _event(created_at=now - dt.timedelta(minutes=1), dedup_key="c", available_at=now + dt.timedelta(hours=1)),
                _event(created_at=now, dedup_key="d", status="processed"),
            ]
        )
        await s.commit()
    async with maker() as s:
        rows = await runner.claim_batch(s, n=10)
    assert [r.dedup_key for r in rows] == ["a", "b"]
    assert all(r.status == "processing" and r.locked_at for r in rows)


async def test_claim_batch_respects_batch_size(maker):
    async with maker() as s:
        s.add_all([_event(dedup_key=f"k{i}") for i in range(5)])
        await s.commit()
    async with maker() as s:
        assert len(await runner.claim_batch(s, n=2)) == 2


async def test_claim_batch_recovers_rows_whose_worker_died_but_not_fresh_claims(maker):
    now = utcnow()
    async with maker() as s:
        s.add_all(
            [
                _event(dedup_key="dead", status="processing", locked_at=now - dt.timedelta(minutes=30)),
                _event(dedup_key="busy", status="processing", locked_at=now - dt.timedelta(minutes=1)),
            ]
        )
        await s.commit()
    async with maker() as s:
        rows = await runner.claim_batch(s)
    assert [r.dedup_key for r in rows] == ["dead"]  # the stale lease was released and re-claimed; the live one is untouched


# --- process_event -------------------------------------------------------------------------------------------------


async def _claimed(maker, topic="x.unknown", payload=None):
    async with maker() as s:
        e = _event(topic, payload, status="processing", locked_at=utcnow())
        s.add(e)
        await s.commit()
        return e


async def _reload(maker, e):
    async with maker() as s:
        return await s.get(OutboxEvent, e.id)


async def test_process_event_runs_handler_and_marks_processed(maker, monkeypatch):
    seen = []

    async def handler(session, p):
        seen.append(p)

    monkeypatch.setitem(runner._TOPIC_HANDLERS, "t.ok", handler)
    e = await _claimed(maker, "t.ok", {"a": 1})
    await runner.process_event(e)
    row = await _reload(maker, e)
    # the handler also receives the outbox event id: it is the notification dedup key (event + recipient + channel)
    assert seen == [{"a": 1, "_event_id": str(e.id)}] and row.status == "processed" and row.processed_at and row.last_error is None


async def test_process_event_acknowledges_unknown_topics_without_work(maker):
    e = await _claimed(maker, "nobody.listens")
    await runner.process_event(e)
    assert (await _reload(maker, e)).status == "processed"


async def test_process_event_ignores_rows_not_in_processing_state(maker):
    async with maker() as s:
        e = _event(status="processed")
        s.add(e)
        await s.commit()
    await runner.process_event(e)  # no exception, no state change
    assert (await _reload(maker, e)).status == "processed"
    await runner.process_event(types.SimpleNamespace(id=uuid.uuid4()))  # row vanished


async def test_process_event_failure_requeues_with_exponential_backoff(maker, monkeypatch):
    async def boom(session, p):
        raise RuntimeError("provider down")

    monkeypatch.setitem(runner._TOPIC_HANDLERS, "t.boom", boom)
    e = await _claimed(maker, "t.boom")
    for expected_attempts, max_delay in ((1, 2), (2, 4), (3, 8)):
        before = utcnow()
        async with maker() as s:  # simulate claim_batch re-claiming the retried row
            row = await s.get(OutboxEvent, e.id)
            row.status = "processing"
            await s.commit()
        await runner.process_event(e)
        row = await _reload(maker, e)
        assert (row.status, row.attempts, row.last_error) == ("pending", expected_attempts, "provider down")
        assert before < _aware(row.available_at) <= utcnow() + dt.timedelta(seconds=max_delay + 1)


@pytest.mark.parametrize("failure_path", ["flush", "execute"])
async def test_process_event_requeues_after_database_error_without_committing_partial_work(maker, monkeypatch, caplog, failure_path):
    async def broken_handler(session, payload):
        session.add(_event(dedup_key="collision"))
        await session.flush()
        if failure_path == "flush":
            session.add(_event(dedup_key="collision"))
            await session.flush()
        else:
            await session.execute(insert(OutboxEvent).values(topic="other", payload={}, dedup_key="collision"))

    monkeypatch.setitem(runner._TOPIC_HANDLERS, "t.database_failure", broken_handler)
    event = await _claimed(maker, "t.database_failure")
    await runner.process_event(event)

    row = await _reload(maker, event)
    assert (row.status, row.attempts, row.last_error) == ("pending", 1, "Database error: IntegrityError")
    assert all("collision" not in record.getMessage() for record in caplog.records if record.name == runner.log.name)
    async with maker() as session:
        assert await session.scalar(select(OutboxEvent).where(OutboxEvent.dedup_key == "collision")) is None
        row = await session.get(OutboxEvent, event.id)
        row.status = "processing"
        await session.commit()

    async def recovered_handler(session, payload):
        return None

    monkeypatch.setitem(runner._TOPIC_HANDLERS, "t.database_failure", recovered_handler)
    await runner.process_event(event)
    assert (await _reload(maker, event)).status == "processed"


async def test_process_event_keeps_sent_notification_state_after_a_non_database_error(maker, monkeypatch):
    async with maker() as session:
        user = await make_user(session)
        await session.commit()

    async def partial_delivery(session, payload):
        session.add(Notification(user_id=user.id, kind="notice", title="t", body="b", dedup_key="delivered", telegram_status="sent"))
        await session.flush()
        raise RuntimeError("another recipient failed")

    monkeypatch.setitem(runner._TOPIC_HANDLERS, "t.partial_delivery", partial_delivery)
    event = await _claimed(maker, "t.partial_delivery")
    await runner.process_event(event)
    assert (await _reload(maker, event)).status == "pending"
    async with maker() as session:
        sent = await session.scalar(select(Notification).where(Notification.dedup_key == "delivered"))
        assert sent is not None and sent.telegram_status == "sent"


# --- webhook fan-out -----------------------------------------------------------------------------------------------


async def test_webhook_enqueue_is_best_effort_and_needs_a_store(maker, monkeypatch, caplog):
    async with maker() as s:
        await runner._webhook(s, "order.completed", {}, "e1")  # no store_id -> silently nothing
        assert (await s.scalars(select(WebhookDelivery))).all() == []

        async def broken(*a, **k):
            raise RuntimeError("db hiccup")

        monkeypatch.setattr("melorin.modules.webhooks.service.enqueue_event", broken)
        await runner._webhook(s, "order.completed", {"store_id": str(uuid.uuid4())}, "e2")  # swallowed, logged
    assert "webhook enqueue failed" in caplog.text


async def test_webhook_enqueue_creates_a_delivery_for_a_subscribed_endpoint(maker):
    async with maker() as s:
        store = await make_store(s)
        s.add(WebhookEndpoint(store_id=store.id, url="https://h.example.com", events=["*"], secret_enc=encrypt("s")))
        await s.commit()
        await runner._webhook(s, "order.completed", {"store_id": str(store.id), "order_id": "o"}, "order.completed:o")
        await s.commit()
        (d,) = (await s.scalars(select(WebhookDelivery))).all()
        assert d.event_id == "order.completed:o" and d.store_id == store.id


async def test_notify_handler_fans_expiry_notifications_out_to_webhooks(maker, monkeypatch):
    calls = []

    async def fake_notify(session, p, kind, title, body):
        calls.append(("notify", kind, title, body))

    async def fake_webhook(session, name, p, eid):
        calls.append(("hook", name, eid))

    monkeypatch.setattr(runner, "_notify", fake_notify)
    monkeypatch.setattr(runner, "_webhook", fake_webhook)
    async with maker() as s:
        store = await make_store(s)
        store.name = "Tehran Net"
        await s.commit()
        sid = str(store.id)
        await runner._on_notify(s, {"kind": "vpn_expired", "store_id": sid, "dedup_key": "k1"})
        await runner._on_notify(s, {"kind": "general", "store_id": sid})
    # a notice with no title is headed by its store's name (ADR-R3), never by the product name
    assert calls == [
        ("notify", "vpn_expired", "Tehran Net", ""),
        ("hook", "vpn_account.expired", "vpn_expired:k1"),
        ("notify", "general", "Tehran Net", ""),
    ]


async def test_notify_handler_title_falls_back_without_a_usable_store(maker, monkeypatch):
    calls = []

    async def fake_notify(session, p, kind, title, body):
        calls.append(title)

    monkeypatch.setattr(runner, "_notify", fake_notify)
    async with maker() as s:
        await runner._on_notify(s, {"kind": "general", "title": "Own title"})  # an explicit title always wins
        await runner._on_notify(s, {"kind": "general"})  # no store at all -> the product name
        await runner._on_notify(s, {"kind": "general", "store_id": "not-a-uuid"})  # malformed id never fails the job
        await runner._on_notify(s, {"kind": "general", "store_id": str(uuid.uuid4())})  # unknown store
    assert calls == ["Own title", "Melorin", "Melorin", "Melorin"]


async def test_simple_handlers_delegate_to_their_collaborators(maker, monkeypatch):
    log = []

    async def rec(name, *a, **k):
        log.append(name)

    monkeypatch.setattr(runner, "_event_center", lambda s, p: rec("event_center"))
    monkeypatch.setattr(runner, "revoke_account", lambda s, i: rec(f"revoke:{i}"))
    monkeypatch.setattr(runner, "rollback_renewal", lambda s, p: rec("rollback"))
    acc = uuid.uuid4()
    await runner._on_event_center(None, {})
    await runner._on_vpn_revoke(None, {"vpn_account_id": str(acc)})
    await runner._on_vpn_renewal_rollback(None, {})
    assert log == ["event_center", f"revoke:{acc}", "rollback"]


async def test_order_topic_handlers_delegate_to_provisioning_referral_and_delivery(maker, monkeypatch):
    log = []
    oid = uuid.uuid4()

    async def rec(name, *a, **k):
        log.append(name)

    monkeypatch.setattr(runner.vpn, "provision_order", lambda s, i: rec(f"provision:{i}"))
    monkeypatch.setattr("melorin.modules.referral.service.on_order_completed", lambda s, i: rec("ref_done"))
    monkeypatch.setattr("melorin.modules.referral.service.on_order_refunded", lambda s, i: rec("ref_refund"))
    monkeypatch.setattr("melorin.modules.loyalty.service.on_order_completed", lambda s, i: rec("loyalty_done"))
    monkeypatch.setattr("melorin.modules.loyalty.service.on_order_refunded", lambda s, i: rec("loyalty_refund"))
    monkeypatch.setattr("melorin.modules.orders.delivery.deliver_order", lambda s, i: rec(f"deliver:{i}"))
    monkeypatch.setattr(runner, "_webhook", lambda s, name, p, eid: rec(f"hook:{eid}"))
    p = {"order_id": str(oid)}
    await runner._on_order_paid(None, p)
    await runner._on_order_completed(None, p)
    await runner._on_order_delivery(None, p)
    await runner._on_order_refunded(None, p)
    await runner._on_provisioning_failed(None, p)
    assert log == [
        f"provision:{oid}", "ref_done", "loyalty_done", f"hook:order.completed:{oid}", f"deliver:{oid}",
        "loyalty_refund", "ref_refund", f"hook:order.refunded:{oid}", f"hook:order.provisioning_failed:{oid}",
    ]  # fmt: skip


async def test_event_center_consumer_only_logs(caplog):
    caplog.set_level("INFO", logger="melorin.worker")
    await runner._event_center(None, {"store_id": "s", "topic": "t", "text": "hello"})
    assert "event-center store=s topic=t text=hello" in caplog.text


# --- _notify -------------------------------------------------------------------------------------------------------


class FakeTelegram:
    sent: list = []
    fail = False

    def __init__(self, token, web_url, kind):
        self.token, self.kind = token, kind

    async def send_message(self, chat, text, **kwargs):
        if FakeTelegram.fail:
            raise RuntimeError("telegram 502")
        record = (self.token, self.kind, chat, text)
        FakeTelegram.sent.append(record + (kwargs["reply_markup"],) if "reply_markup" in kwargs else record)


@pytest.fixture
def tg(monkeypatch):
    FakeTelegram.sent, FakeTelegram.fail = [], False
    monkeypatch.setattr("melorin.channels.telegram.TelegramChannel", FakeTelegram)
    monkeypatch.setattr(runner, "get_settings", lambda: types.SimpleNamespace(main_bot_token="MAIN-TOKEN", store_web_url="https://shop"))
    return FakeTelegram


async def _tg_user(s, *, store=None, chat="555"):
    user = await make_user(s)
    s.add(Identity(user_id=user.id, provider="telegram", subject=chat))
    await s.flush()
    return user


async def test_notify_without_user_is_a_noop(maker, tg):
    async with maker() as s:
        await runner._notify(s, {}, "k", "t")
        assert (await s.scalars(select(Notification))).all() == []


async def test_notify_sends_via_main_bot_and_is_idempotent_by_dedup_key(maker, tg):
    async with maker() as s:
        user = await _tg_user(s)
        p = {"user_id": user.id, "dedup_key": "dk"}
        await runner._notify(s, p, "kind", "Title", "Body")
        await runner._notify(s, p, "kind", "Title", "Body")  # already sent -> no second message
        await s.commit()
        (n,) = (await s.scalars(select(Notification))).all()
    assert n.telegram_status == "sent"
    assert tg.sent == [("MAIN-TOKEN", "main", "555", "Title\nBody")]


async def test_notify_uses_the_store_bot_for_reseller_stores(maker, tg):
    async with maker() as s:
        owner = await make_user(s)
        store = await make_store(s, kind="reseller", owner=owner)
        store.bot_token_enc = encrypt("STORE-TOKEN")
        user = await _tg_user(s)
        await runner._notify(s, {"user_id": user.id, "store_id": store.id}, "k", "T", "B")
        await s.commit()
    assert tg.sent == [("STORE-TOKEN", "reseller", "555", "T\nB")]


async def test_notify_skips_users_without_telegram_or_without_any_bot_token(maker, tg, monkeypatch):
    async with maker() as s:
        plain = await make_user(s)
        await runner._notify(s, {"user_id": plain.id, "dedup_key": "a"}, "k", "T")
        monkeypatch.setattr(runner, "get_settings", lambda: types.SimpleNamespace(main_bot_token="", store_web_url=""))
        linked = await _tg_user(s)
        await runner._notify(s, {"user_id": linked.id, "dedup_key": "b"}, "k", "T")
        await s.commit()
        st = {n.dedup_key: n.telegram_status for n in (await s.scalars(select(Notification))).all()}
    assert st == {"a": "skipped", "b": "skipped"} and tg.sent == []


async def test_notify_marks_failure_and_reraises_so_the_outbox_retries_then_resends(maker, tg):
    async with maker() as s:
        user = await _tg_user(s)
        p = {"user_id": user.id, "dedup_key": "retry"}
        tg.fail = True
        with pytest.raises(RuntimeError):
            await runner._notify(s, p, "k", "T", "B")
        await s.commit()
        assert (await s.scalar(select(Notification.telegram_status))) == "failed"
        tg.fail = False
        await runner._notify(s, p, "k", "T", "B")  # same notification row is reused, not duplicated
        await s.commit()
        assert len((await s.scalars(select(Notification))).all()) == 1
    assert len(tg.sent) == 1


# --- admin alert (the admin's bot DM) ------------------------------------------------------------------------------


def _alert(kind="payment_succeeded", text="💳 پرداخت موفق\nمبلغ: 1,000", event_id=None):
    return {"kind": kind, "text": text, "_event_id": event_id or str(uuid.uuid4())}


async def test_admin_alert_reaches_every_active_super_admin_once(maker, tg):
    async with maker() as s:
        a1, a2 = await make_user(s, super_admin=True), await make_user(s, super_admin=True)
        gone = await make_user(s, super_admin=True)
        gone.is_active = False
        for u, chat in ((a1, "1"), (a2, "2"), (gone, "3")):
            s.add(Identity(user_id=u.id, provider="telegram", subject=chat))
        await s.flush()
        p = _alert()
        await runner._notify_admins(s, p)
        await runner._notify_admins(s, p)  # outbox retry: nobody is messaged twice
        await s.commit()
    assert sorted(c for _, _, c, _ in tg.sent) == ["1", "2"]
    assert tg.sent[0][3] == "💳 پرداخت موفق\nمبلغ: 1,000"


async def test_admin_alert_retries_after_a_failed_send_and_does_not_duplicate(maker, tg):
    async with maker() as s:
        admin = await make_user(s, super_admin=True)
        s.add(Identity(user_id=admin.id, provider="telegram", subject="9"))
        await s.flush()
        p = _alert("node_failed", "🟠 نود(های) پنل «P» خطا دارند:\n• n1")
        tg.fail = True
        with pytest.raises(RuntimeError):
            await runner._notify_admins(s, p)
        await s.commit()
        tg.fail = False
        await runner._notify_admins(s, p)
        await s.commit()
        assert len((await s.scalars(select(Notification))).all()) == 1
    assert len(tg.sent) == 1


async def test_provisioning_failed_no_longer_dms_the_admin(maker, tg, monkeypatch):
    """The topic handler only fans out the webhook. The admin's notice (group + bot DM) is queued by the Event Center tap, so a retry of
    this handler can never message the admin twice (tests/service/test_admin_notice_routing.py)."""
    hooks = []

    async def hook(s, name, p, eid):
        hooks.append(eid)

    monkeypatch.setattr(runner, "_webhook", hook)
    async with maker() as s:
        admin = await make_user(s, super_admin=True)
        s.add(Identity(user_id=admin.id, provider="telegram", subject="9"))
        await s.flush()
        oid = uuid.uuid4()
        await runner._on_provisioning_failed(s, {"order_id": str(oid), "error": "x"})
        await s.commit()
    assert tg.sent == [] and hooks == [f"order.provisioning_failed:{oid}"]


async def test_the_admin_alert_topic_has_a_handler():
    assert runner._TOPIC_HANDLERS["admin.alert"] is runner._on_admin_alert


# --- revoke / rollback ---------------------------------------------------------------------------------------------


class _PanelAdapter:
    def __init__(self):
        self.revoked, self.extended, self.cleared = [], [], []
        self.closed = 0

    async def revoke_account(self, username):
        self.revoked.append(username)

    async def extend_account(self, username, *, expire_at, traffic_bytes):
        self.extended.append((username, expire_at, traffic_bytes))
        return types.SimpleNamespace(expire_at=expire_at, traffic_limit_bytes=traffic_bytes)

    async def clear_next_plan(self, username):
        self.cleared.append(username)

    async def close(self):
        self.closed += 1


async def _vpn(s, *, with_panel=True, username="acc1"):
    store, user, product = await make_store(s), await make_user(s), await make_product(s)
    order = await make_order(s, user=user, store=store, product=product)
    panel = Panel(name="p", kind="mock", base_url="http://p")
    s.add(panel)
    await s.flush()
    a = VpnAccount(
        username=username, user_id=user.id, store_id=store.id, order_id=order.id, product_id=product.id,
        panel_id=panel.id if with_panel else None, status="active", sold_traffic_bytes=999,
    )  # fmt: skip
    s.add(a)
    await s.flush()
    return a


async def test_revoke_account_calls_the_panel_and_marks_revoked(maker, monkeypatch):
    adapter = _PanelAdapter()
    monkeypatch.setattr(runner, "build_adapter", lambda panel: adapter)
    async with maker() as s:
        a = await _vpn(s)
        await runner.revoke_account(s, a.id)
        assert adapter.revoked == ["acc1"] and a.status == "revoked"
        assert adapter.closed == 1
        await runner.revoke_account(s, uuid.uuid4())  # unknown account: nothing happens
        orphan = await _vpn(s, with_panel=False, username="orphan")
        await runner.revoke_account(s, orphan.id)
        assert adapter.revoked == ["acc1"] and orphan.status == "active"


async def test_rollback_renewal_restores_expiry_and_traffic_from_the_snapshot(maker, monkeypatch):
    adapter = _PanelAdapter()
    monkeypatch.setattr(runner, "build_adapter", lambda panel: adapter)
    before_exp = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    async with maker() as s:
        a = await _vpn(s)
        await runner.rollback_renewal(
            s, {"vpn_account_id": str(a.id), "before": {"expires_at": before_exp.isoformat(), "traffic_limit_bytes": 5}}
        )
        assert adapter.extended == [("acc1", before_exp, 5)]
        assert adapter.closed == 1
        assert a.sold_traffic_bytes == 5 and a.sold_expires_at.replace(tzinfo=dt.UTC) == before_exp  # the sold entitlement goes back too
        # a snapshot without values rolls back to "no expiry / no limit"
        await runner.rollback_renewal(s, {"vpn_account_id": str(a.id)})
        assert adapter.extended[-1] == ("acc1", None, 0)
        await runner.rollback_renewal(s, {"vpn_account_id": str(uuid.uuid4())})
        assert len(adapter.extended) == 2
        assert adapter.closed == 2


async def _worker_panel_action(session, account, action):
    if action == "revoke":
        return await runner.revoke_account(session, account.id)
    if action == "queue":
        account.queued_plan = {"template_id": 7}
        await session.flush()
    return await runner.rollback_renewal(session, {"vpn_account_id": account.id, "before": {}, "mode": action})


@pytest.mark.parametrize("action", ["revoke", "replace", "queue"])
@pytest.mark.parametrize("failure", ["provider", "cancel", "seed"])
async def test_worker_closes_panel_adapter_on_failure_or_cancellation(maker, monkeypatch, action, failure):
    adapter = _PanelAdapter()
    monkeypatch.setattr(runner, "build_adapter", lambda panel: adapter)
    error = asyncio.CancelledError if failure == "cancel" else RuntimeError

    async def fail(*args, **kwargs):
        raise error("operation failed")

    if failure == "seed":

        def fail_seed(*args, **kwargs):
            raise RuntimeError("seeding failed")

        monkeypatch.setattr(runner, "seed_adapter", fail_seed)
    else:
        adapter.revoke_account = fail
        adapter.extend_account = fail
        adapter.clear_next_plan = fail
    async with maker() as s:
        account = await _vpn(s)
        with pytest.raises(error):
            await _worker_panel_action(s, account, action)
        assert adapter.closed == 1


@pytest.mark.parametrize("action", ["revoke", "replace", "queue"])
async def test_worker_close_failure_does_not_repeat_a_successful_panel_action(maker, monkeypatch, action):
    adapter = _PanelAdapter()

    async def broken_close():
        adapter.closed += 1
        raise RuntimeError("close failed")

    adapter.close = broken_close
    monkeypatch.setattr(runner, "build_adapter", lambda panel: adapter)
    async with maker() as s:
        account = await _vpn(s)
        await _worker_panel_action(s, account, action)
        assert adapter.closed == 1
        if action == "revoke":
            assert adapter.revoked == ["acc1"] and account.status == "revoked"
        elif action == "replace":
            assert len(adapter.extended) == 1
        else:
            assert adapter.cleared == ["acc1"] and account.queued_plan is None


# --- webhook queue -------------------------------------------------------------------------------------------------


async def _delivery(s, **kw):
    store = await make_store(s)
    e = WebhookEndpoint(store_id=store.id, url="https://h.example.com", events=["*"], secret_enc=encrypt("s"))
    s.add(e)
    await s.flush()
    d = WebhookDelivery(endpoint_id=e.id, store_id=store.id, event_id=uuid.uuid4().hex, event_type="order.completed", payload={}, **kw)
    s.add(d)
    await s.flush()
    return d


async def test_claim_webhook_batch_claims_due_pending_and_recovers_stuck_deliveries(maker):
    now = utcnow()
    async with maker() as s:
        due = await _delivery(s)
        future = await _delivery(s, next_attempt_at=now + dt.timedelta(hours=1))
        stuck = await _delivery(s, status="delivering")
        stuck.updated_at = now - dt.timedelta(minutes=30)
        fresh = await _delivery(s, status="delivering")
        fresh.updated_at = now
        await s.commit()
    async with maker() as s:
        rows = await runner.claim_webhook_batch(s)
    assert {r.id for r in rows} == {due.id, stuck.id}
    async with maker() as s:
        st = {d.id: d.status for d in (await s.scalars(select(WebhookDelivery))).all()}
    assert st[future.id] == "pending" and st[fresh.id] == "delivering" and st[due.id] == "delivering"


async def test_process_webhook_delegates_and_never_raises(maker, monkeypatch, caplog):
    got = []

    async def ok(session, delivery_id):
        got.append(delivery_id)

    monkeypatch.setattr("melorin.modules.webhooks.service.deliver_one", ok)
    d = types.SimpleNamespace(id=uuid.uuid4())
    await runner.process_webhook(d)
    assert got == [d.id]

    async def boom(session, delivery_id):
        raise RuntimeError("x")

    monkeypatch.setattr("melorin.modules.webhooks.service.deliver_one", boom)
    await runner.process_webhook(d)
    assert "webhook delivery failed" in caplog.text


async def test_notify_delivers_purchase_resume_inline_button(maker, tg):
    async with maker() as s:
        user = await _tg_user(s)
        markup = {"inline_keyboard": [[{"text": "ادامه خرید", "callback_data": "resume:payment-id"}]]}
        await runner._notify(
            s,
            {"user_id": user.id, "dedup_key": "resume-dk", "reply_markup": markup},
            "payment",
            "پرداخت تأیید شد",
            "کیف پول شارژ شد؛ ادامه خرید",
        )
        await s.commit()
    assert tg.sent == [("MAIN-TOKEN", "main", "555", "پرداخت تأیید شد\nکیف پول شارژ شد؛ ادامه خرید", markup)]


# --- reseller debt warnings ----------------------------------------------------------------------------------------


async def test_a_debt_warning_reaches_every_reseller_account_once_per_state_and_day(maker):
    async with maker() as s:
        owner, manager, customer, other = [await make_user(s) for _ in range(4)]
        store = await make_store(s, kind="reseller", owner=owner, slug="debt-a")
        await make_store(s, kind="reseller", owner=other, slug="debt-b")
        s.add(StoreMembership(store_id=store.id, user_id=manager.id, role="manager"))
        s.add(StoreMembership(store_id=store.id, user_id=customer.id, role="customer"))
        await s.flush()
        near = {"store_id": str(store.id), "state": "near", "balance": -900, "limit": 1000}
        await runner._on_reseller_debt(s, near)
        await runner._on_reseller_debt(s, {**near, "balance": -950})  # the next order: same state, same day
        await runner._on_reseller_debt(s, {"store_id": str(store.id), "state": "reached"})
        await s.commit()
        sent = [e.payload for e in await s.scalars(select(OutboxEvent).where(OutboxEvent.topic == events.NOTIFY))]
    assert sorted((p["user_id"], p["title"][0]) for p in sent) == sorted(
        (str(u.id), mark) for u in (owner, manager) for mark in ("🟠", "⛔")
    )
    assert all(p["kind"] == "reseller_debt" and p["store_id"] == str(store.id) for p in sent)
    first = next(p for p in sent if p["title"].startswith("🟠"))
    assert "-900" in first["body"] and "1,000" in first["body"]


class _Refusing(FakeTelegram):
    refused: dict = {}

    async def send_message(self, chat, text, **kwargs):
        if self.token in _Refusing.refused:
            raise TelegramApiError(_Refusing.refused[self.token], "Forbidden: bot was blocked by the user")
        await super().send_message(chat, text, **kwargs)


@pytest.fixture
def refusing(tg, monkeypatch):
    _Refusing.refused = {}
    monkeypatch.setattr("melorin.channels.telegram.TelegramChannel", _Refusing)
    return _Refusing


async def _reseller_bot_user(s):
    owner = await make_user(s)
    store = await make_store(s, kind="reseller", owner=owner)
    store.bot_token_enc = encrypt("STORE-TOKEN")
    return await _tg_user(s), store


@pytest.mark.parametrize("code", [400, 401, 403])
async def test_an_owner_his_store_bot_cannot_reach_is_told_by_the_main_bot(maker, refusing, code):
    async with maker() as s:
        user, store = await _reseller_bot_user(s)
        refusing.refused = {"STORE-TOKEN": code}
        await runner._notify(s, {"user_id": user.id, "store_id": store.id}, "reseller_debt", "T", "B")
        assert (await s.scalar(select(Notification.telegram_status))) == "sent"
    assert FakeTelegram.sent == [("MAIN-TOKEN", "main", "555", "T\nB")]


async def test_the_main_bot_is_not_given_a_button_only_the_store_bot_answers(maker, refusing, monkeypatch):
    """``ctv:`` / ``mg:`` callbacks exist only in the reseller bot: in the main bot the button would answer "invalid option"."""
    markups: list = []
    send = _Refusing.send_message

    async def recording(self, chat, text, **kwargs):
        await send(self, chat, text, **kwargs)
        markups.append((self.token, kwargs.get("reply_markup")))

    monkeypatch.setattr(_Refusing, "send_message", recording)
    button = {"inline_keyboard": [[{"text": "open", "callback_data": "ctv:1"}]]}
    async with maker() as s:
        user, store = await _reseller_bot_user(s)
        notice = {"user_id": user.id, "store_id": store.id, "reply_markup": button}
        await runner._notify(s, {**notice, "dedup_key": "a"}, "store_ticket", "T", "B")  # the store's own bot keeps it
        refusing.refused = {"STORE-TOKEN": 403}
        await runner._notify(s, {**notice, "dedup_key": "b"}, "store_ticket", "T", "B")
    assert markups == [("STORE-TOKEN", button), ("MAIN-TOKEN", None)]


async def test_a_person_who_blocked_the_bot_is_logged_and_not_retried(maker, refusing, caplog):
    async with maker() as s:
        user, store = await _reseller_bot_user(s)
        refusing.refused = {"STORE-TOKEN": 403, "MAIN-TOKEN": 403}
        await runner._notify(s, {"user_id": user.id, "store_id": store.id}, "reseller_debt", "T", "B")  # no raise
        assert (await s.scalar(select(Notification.telegram_status))) == "failed"
    assert "cannot be delivered" in caplog.text and "TOKEN" not in caplog.text


async def test_a_customer_message_never_moves_to_another_bot(maker, refusing):
    async with maker() as s:
        user, store = await _reseller_bot_user(s)
        refusing.refused = {"STORE-TOKEN": 403}
        await runner._notify(s, {"user_id": user.id, "store_id": store.id}, "vpn_expired", "T", "B")
        assert (await s.scalar(select(Notification.telegram_status))) == "failed"
    assert FakeTelegram.sent == []


async def test_a_failed_event_never_stores_a_bot_token(maker, monkeypatch):
    token = "123456789:" + "A" * 35

    async def handler(session, p):
        raise RuntimeError(f"Client error for url https://api.telegram.org/bot{token}/sendPhoto")

    monkeypatch.setitem(runner._TOPIC_HANDLERS, "t.leak", handler)
    e = await _claimed(maker, "t.leak")
    await runner.process_event(e)
    stored = (await _reload(maker, e)).last_error
    assert token not in stored and "***" in stored
