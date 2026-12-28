"""M7.1: provisioning failure/retry through ``provision_order`` with a scripted fake panel adapter.

Covers success, transient failure -> retry scheduled, retries exhausted -> automatic refund, permanent allocation
failure, timeout reconcile (no duplicate account), duplicate worker claim and renewal on the existing panel account."""

import asyncio
import datetime as dt
import uuid

import pytest
from sqlalchemy import select

from _db import make_order, make_product, make_store, make_user, open_session
from melorin.kernel.models.orders import Order
from melorin.kernel.models.system import AuditEvent, OutboxEvent
from melorin.modules.orders import provisioning as vpn
from melorin.modules.panel_integrations.adapters.base import AccountSpec, ErrorKind, PanelAccount, PanelError
from melorin.kernel.models.bundles import Bundle, BundleDestination, BundleProduct
from melorin.kernel.models.vpn import Panel, ProvisioningAttempt, Destination, VpnAccount
from melorin.modules.wallet import service as wallet


class ScriptedPanel:
    """Each create/extend call pops the next scripted outcome (an exception to raise or ``None`` for success)."""

    kind = "scripted"

    def __init__(self, script=(), remote=None):
        self.script = list(script)
        self.remote = remote
        self.created: list[AccountSpec] = []
        self.extended: list[tuple] = []
        self.operation_ids: list[str | None] = []

    def _next(self):
        step = self.script.pop(0) if self.script else None
        if step is not None:
            raise step

    def _account(self, username, expire=None, traffic=0):
        return PanelAccount(
            ref=f"ref-{username}",
            username=username,
            status="active",
            expire_at=expire or dt.datetime.now(dt.UTC) + dt.timedelta(days=30),
            traffic_limit_bytes=traffic,
            traffic_used_bytes=0,
            subscription_url=f"https://sub.test/{username}",
            links=["vless://x"],
        )

    async def create_account(self, spec):
        self._next()
        self.created.append(spec)
        return self._account(spec.username, spec.expire_at, spec.traffic_bytes)

    async def extend_account(self, username, *, expire_at, traffic_bytes, operation_id=None):
        self.operation_ids.append(operation_id)
        self._next()
        self.extended.append((username, expire_at, traffic_bytes))
        return self._account(username, expire_at, traffic_bytes)

    async def get_account(self, username):
        return self.remote

    async def close(self):
        return None


@pytest.fixture
def panel_factory(monkeypatch):
    holder = {}

    def install(panel: ScriptedPanel):
        holder["panel"] = panel
        monkeypatch.setattr(vpn, "build_adapter", lambda _panel, _server=None: panel)
        return panel

    return install


async def _world(s, *, order_status="paid", balance=2_000):
    store, user, product = await make_store(s), await make_user(s), await make_product(s, price=2_000)
    group = Bundle(name="G", selection_mode="automatic", is_enabled=True)
    panel = Panel(name="P1", kind="mock", base_url="http://x", is_enabled=True, health_status="healthy")
    s.add_all([group, panel])
    await s.flush()
    s.add(BundleProduct(bundle_id=group.id, product_id=product.id))
    destination = Destination(id=uuid.uuid4(), name="S1", panel_id=panel.id)
    s.add(destination)
    await s.flush()  # the membership row references it
    s.add(BundleDestination(bundle_id=group.id, destination_id=destination.id, sort=0))
    w = await wallet.get_wallet(s, user.id, store.id)
    await wallet.post(
        s,
        kind="topup",
        key="seed",
        currency="IRT",
        postings=[wallet.Posting(-balance, account="gateway:test:clearing"), wallet.Posting(balance, wallet=w)],
    )
    order = await make_order(s, user=user, store=store, product=product, total=2_000, status="pending")
    order.bundle_id = group.id
    from melorin.modules.orders import service as orders

    await orders.pay_with_wallet(s, order, store)
    if order_status != "paid":
        order.status = order_status
    await s.commit()
    return dict(store=store, user=user, product=product, group=group, panel=panel, destination=destination, wallet=w, order=order)


async def _topics(s):
    return (await s.scalars(select(OutboxEvent.topic))).all()


@pytest.mark.parametrize("outcome", ["success", "panel_error", "cancel", "close_error", "reconcile"])
async def test_provisioning_releases_panel_connection(panel_factory, outcome):
    class TrackedPanel(ScriptedPanel):
        def __init__(self, script=(), remote=None):
            super().__init__(script, remote)
            self.closed = 0

        async def close(self):
            self.closed += 1
            if outcome == "close_error":
                raise RuntimeError("close failed")

    script = []
    if outcome == "panel_error":
        script = [PanelError(ErrorKind.TRANSIENT, "panel unavailable")]
    elif outcome == "cancel":
        script = [asyncio.CancelledError()]
    elif outcome == "reconcile":
        script = [PanelError(ErrorKind.UNKNOWN, "response lost")]
    panel = TrackedPanel(script)
    if outcome == "reconcile":
        panel.remote = panel._account("existing_remote")
    panel_factory(panel)
    async with open_session() as s:
        w = await _world(s)
        if outcome == "cancel":
            with pytest.raises(asyncio.CancelledError):
                await vpn.provision_order(s, w["order"].id)
        else:
            result = await vpn.provision_order(s, w["order"].id)
            expected = (
                "retry_scheduled" if outcome == "panel_error" else "completed_after_reconcile" if outcome == "reconcile" else "completed"
            )
            assert result == expected
        assert panel.closed == 1


@pytest.mark.parametrize("reconcile", [False, True])
async def test_provisioning_queues_one_delivery_without_generic_notice(panel_factory, reconcile):
    script = [PanelError(ErrorKind.UNKNOWN, "response lost")] if reconcile else []
    panel = ScriptedPanel(script)
    if reconcile:
        panel.remote = panel._account("existing_remote")
    panel_factory(panel)
    async with open_session() as s:
        w = await _world(s)
        order = w["order"]
        assert await vpn.provision_order(s, order.id) == ("completed_after_reconcile" if reconcile else "completed")
        assert await vpn.provision_order(s, order.id) == "ignored"
        deliveries = (await s.scalars(select(OutboxEvent).where(OutboxEvent.topic == "order.delivery"))).all()
        assert len(deliveries) == 1
        assert deliveries[0].dedup_key == f"order_delivery:{order.id}"
        assert deliveries[0].payload == {"order_id": str(order.id), "store_id": str(order.store_id)}
        assert not (await s.scalars(select(OutboxEvent).where(OutboxEvent.dedup_key.like("notify:account%")))).all()


async def test_provisioning_releases_panel_on_invalid_queued_renewal(panel_factory):
    class TrackedPanel(ScriptedPanel):
        def __init__(self):
            super().__init__()
            self.closed = 0

        async def close(self):
            self.closed += 1

    panel = panel_factory(TrackedPanel())
    async with open_session() as s:
        w = await _world(s)
        assert await vpn.provision_order(s, w["order"].id) == "completed"
        account = await s.get(VpnAccount, w["order"].vpn_account_id)
        renewal = await make_order(s, user=w["user"], store=w["store"], product=w["product"], total=2_000, status="paid", number="NOQUE1")
        renewal.kind, renewal.vpn_account_id, renewal.renewal_mode, renewal.pricing_snapshot = "renewal", account.id, "queue", {}
        await s.commit()
        assert await vpn.provision_order(s, renewal.id) == "needs_review"
        assert panel.closed == 2


async def test_successful_provisioning_completes_the_order_and_activates_the_account(panel_factory):
    async with open_session() as s:
        w = await _world(s)
        panel = panel_factory(ScriptedPanel())
        assert await vpn.provision_order(s, w["order"].id) == "completed"
        order = await s.get(Order, w["order"].id)
        acc = await s.get(VpnAccount, order.vpn_account_id)
        assert order.status == "completed" and order.provisioning_attempts == 1 and order.completed_at is not None
        assert (
            acc.status == "active" and acc.panel_ref and acc.delivery_snapshot["subscription_url"]
        )  # the link as delivered; later changes are read from the panel
        assert acc.sold_traffic_bytes == w["product"].traffic_gb * 1024**3
        assert len(panel.created) == 1
        topics = await _topics(s)
        assert "order.completed" in topics and "order.delivery" in topics
        attempt = await s.scalar(select(ProvisioningAttempt))
        assert (attempt.status, attempt.action) == ("succeeded", "create")


@pytest.mark.parametrize("reconciled", [False, True])
async def test_a_completed_sale_is_counted_on_the_bundle_and_on_its_destination(panel_factory, reconciled):
    async with open_session() as s:
        w = await _world(s)
        remote = PanelAccount(
            ref="remote-1",
            username="m_remote",
            status="active",
            expire_at=dt.datetime.now(dt.UTC) + dt.timedelta(days=30),
            traffic_limit_bytes=10 * 1024**3,
            traffic_used_bytes=0,
            subscription_url="https://sub.test/remote",
        )
        panel_factory(ScriptedPanel([PanelError(ErrorKind.UNKNOWN, "read timeout")], remote=remote) if reconciled else ScriptedPanel())
        assert (await vpn.provision_order(s, w["order"].id)).startswith("completed")
        member = await s.scalar(select(BundleDestination).where(BundleDestination.bundle_id == w["group"].id))
        assert (member.sold_count, (await s.get(Bundle, w["group"].id)).sold_count) == (1, 1)


async def test_second_run_after_completion_is_ignored_and_never_creates_a_second_account(panel_factory):
    async with open_session() as s:
        w = await _world(s)
        panel = panel_factory(ScriptedPanel())
        await vpn.provision_order(s, w["order"].id)
        assert await vpn.provision_order(s, w["order"].id) == "ignored"
        assert len(panel.created) == 1


async def test_missing_order_is_reported_not_raised(panel_factory):
    async with open_session() as s:
        await _world(s)
        assert await vpn.provision_order(s, uuid.uuid4()) == "missing"


async def test_fresh_provisioning_claim_blocks_a_second_worker_but_a_stale_one_is_taken_over(panel_factory):
    async with open_session() as s:
        w = await _world(s)
        panel_factory(ScriptedPanel())
        order = await s.get(Order, w["order"].id)
        order.status = "provisioning"
        order.updated_at = dt.datetime.now(dt.UTC)
        await s.commit()
        assert await vpn.provision_order(s, order.id) == "already_claimed"
        order.updated_at = dt.datetime.now(dt.UTC) - dt.timedelta(minutes=16)
        await s.commit()
        assert await vpn.provision_order(s, order.id) == "completed"


async def test_transient_panel_error_schedules_a_delayed_retry_and_keeps_the_money(panel_factory):
    async with open_session() as s:
        w = await _world(s)
        panel_factory(ScriptedPanel([PanelError(ErrorKind.TRANSIENT, "502 from panel")]))
        assert await vpn.provision_order(s, w["order"].id) == "retry_scheduled"
        order = await s.get(Order, w["order"].id)
        assert order.status == "processing" and order.last_error == "502 from panel" and order.provisioning_attempts == 1
        retry = await s.scalar(select(OutboxEvent).where(OutboxEvent.dedup_key == f"provision:{order.id}:1"))
        assert retry is not None and retry.available_at > dt.datetime.now(dt.UTC).replace(tzinfo=retry.available_at.tzinfo) - dt.timedelta(
            seconds=1
        )
        assert w["wallet"].balance == 0  # paid, not refunded yet
        stub = await s.scalar(select(VpnAccount))
        assert stub.status == "archived" and stub.username.endswith("_r1")  # stub archived so the retry can reuse the name


async def test_retry_after_a_transient_failure_succeeds_without_duplicate_accounts(panel_factory):
    async with open_session() as s:
        w = await _world(s)
        panel = panel_factory(ScriptedPanel([PanelError(ErrorKind.TRANSIENT, "timeout")]))
        assert await vpn.provision_order(s, w["order"].id) == "retry_scheduled"
        assert await vpn.provision_order(s, w["order"].id) == "completed"
        order = await s.get(Order, w["order"].id)
        accounts = (await s.scalars(select(VpnAccount).where(VpnAccount.status == "active"))).all()
        assert order.status == "completed" and order.provisioning_attempts == 2 and len(accounts) == 1
        assert len(panel.created) == 1 and order.last_error is None


async def test_upstream_bot_purchase_retry_reuses_the_username_from_its_durable_journal(panel_factory):
    async with open_session() as s:
        w = await _world(s)
        order = await s.get(Order, w["order"].id)
        w["panel"].kind = "upstream_bot"
        pinned_username = "upstream_m_P00001_abc1"
        order.panel_operation_state = {
            "provider": "upstream_bot",
            "bot": "ajdarnetplusbot",
            "username": pinned_username,
            "state": {"status": "pending", "started": 1, "after_id": 0},
        }
        await s.commit()
        panel = panel_factory(ScriptedPanel([PanelError(ErrorKind.UNKNOWN, "purchase confirmation timed out")]))
        panel.kind = "upstream_bot"

        assert await vpn.provision_order(s, order.id) == "retry_scheduled"
        archived = await s.scalar(select(VpnAccount).where(VpnAccount.status == "archived"))
        assert archived is not None and archived.username != pinned_username
        assert order.panel_operation_state["username"] == pinned_username

        assert await vpn.provision_order(s, order.id) == "completed"
        assert len(panel.created) == 1 and panel.created[0].username == pinned_username
        assert panel.created[0].operation_id == str(order.id)
        active = await s.scalar(select(VpnAccount).where(VpnAccount.status == "active", VpnAccount.order_id == order.id))
        assert active is not None and active.username == pinned_username
        assert order.panel_operation_state is None


async def test_unresolved_upstream_bot_journal_cannot_be_reallocated_to_a_different_provider(panel_factory):
    async with open_session() as s:
        w = await _world(s)
        order = await s.get(Order, w["order"].id)
        order.panel_operation_state = {
            "provider": "upstream_bot",
            "bot": "ajdarnetplusbot",
            "username": "upstream_m_P00001_abc3",
            "state": {"status": "pending", "started": 1, "after_id": 0},
        }
        await s.commit()
        panel = panel_factory(ScriptedPanel())
        panel.kind = "mock"  # allocation moved away from the provider holding the uncertain purchase

        assert await vpn.provision_order(s, order.id) == "needs_review"
        assert order.needs_review is True and order.status == "provisioning_failed"
        assert panel.created == []
        assert await wallet.find_tx(s, f"order:{order.id}:refund") is None


async def test_unresolved_upstream_bot_purchase_goes_to_review_instead_of_auto_refund(panel_factory):
    async with open_session() as s:
        w = await _world(s)
        order = await s.get(Order, w["order"].id)
        w["panel"].kind = "upstream_bot"
        order.panel_operation_state = {
            "provider": "upstream_bot",
            "bot": "ajdarnetplusbot",
            "username": "upstream_m_P00001_abc2",
            "state": {"status": "pending", "started": 1, "after_id": 0},
        }
        await s.commit()
        panel = panel_factory(ScriptedPanel([PanelError(ErrorKind.UNKNOWN, "purchase outcome still unknown")] * 4))
        panel.kind = "upstream_bot"

        results = [await vpn.provision_order(s, order.id) for _ in range(4)]
        assert results == ["retry_scheduled", "retry_scheduled", "retry_scheduled", "needs_review"]
        assert order.status == "provisioning_failed" and order.needs_review is True
        await s.refresh(w["wallet"])
        assert w["wallet"].balance == 0  # keep the customer's debit while provider payment is ambiguous
        assert await wallet.find_tx(s, f"order:{order.id}:refund") is None
        assert panel.created == []


async def test_permanent_panel_error_is_refunded_at_once_instead_of_retried(panel_factory):
    async with open_session() as s:
        w = await _world(s)
        panel = panel_factory(ScriptedPanel([PanelError(ErrorKind.PERMANENT, "422 rejected")] * 4))
        assert await vpn.provision_order(s, w["order"].id) == "refunded"
        order = await s.get(Order, w["order"].id, populate_existing=True)
        assert order.status == "refunded" and order.provisioning_attempts == 1
        assert len(panel.script) == 3  # the panel was asked exactly once


async def test_exhausted_retries_trigger_an_automatic_refund_and_an_admin_notification(panel_factory):
    async with open_session() as s:
        w = await _world(s)
        panel_factory(ScriptedPanel([PanelError(ErrorKind.TRANSIENT, f"down {i}") for i in range(4)]))
        results = [await vpn.provision_order(s, w["order"].id) for _ in range(4)]
        assert results == ["retry_scheduled", "retry_scheduled", "retry_scheduled", "refunded"]
        order = await s.get(Order, w["order"].id)
        await s.refresh(w["wallet"])
        assert order.status == "refunded" and order.provisioning_attempts == 4 and order.needs_review is True
        assert w["wallet"].balance == 2_000
        topics = await _topics(s)
        assert "provisioning.failed" in topics and "order.refunded" in topics
        assert await wallet.find_tx(s, f"order:{order.id}:refund") is not None


async def test_no_compatible_server_is_retried_then_refunded(panel_factory):
    async with open_session() as s:
        w = await _world(s)
        w["destination"].is_enabled = False  # it was fine when the money was taken
        await s.commit()
        panel_factory(ScriptedPanel())
        results = [await vpn.provision_order(s, w["order"].id) for _ in range(4)]
        assert results[-1] == "refunded" and results[0] == "retry_scheduled"
        order = await s.get(Order, w["order"].id)
        assert "مقصد غیرفعال است" in (order.last_error or "") and order.destination_id == w["destination"].id


async def test_unexpected_adapter_exception_is_treated_like_a_failure_not_a_crash(panel_factory):
    async with open_session() as s:
        w = await _world(s)
        panel_factory(ScriptedPanel([ValueError("bad json")]))
        assert await vpn.provision_order(s, w["order"].id) == "retry_scheduled"
        attempt = await s.scalar(select(ProvisioningAttempt))
        assert attempt.status == "failed" and attempt.error_kind == ErrorKind.UNKNOWN


async def test_timeout_that_actually_succeeded_is_reconciled_instead_of_retried(panel_factory):
    async with open_session() as s:
        w = await _world(s)
        remote = PanelAccount(
            ref="remote-1",
            username="m_remote",
            status="active",
            expire_at=dt.datetime.now(dt.UTC) + dt.timedelta(days=30),
            traffic_limit_bytes=10 * 1024**3,
            traffic_used_bytes=0,
            subscription_url="https://sub.test/remote",
        )
        panel = panel_factory(ScriptedPanel([PanelError(ErrorKind.UNKNOWN, "read timeout")], remote=remote))
        assert await vpn.provision_order(s, w["order"].id) == "completed_after_reconcile"
        order = await s.get(Order, w["order"].id)
        acc = await s.get(VpnAccount, order.vpn_account_id)
        assert order.status == "completed" and acc.panel_ref == "remote-1" and acc.status == "active"
        assert panel.created == []
        assert (await s.scalars(select(VpnAccount))).all() == [acc]  # exactly one account for the order


async def test_unknown_error_without_a_remote_account_falls_back_to_the_retry_path(panel_factory):
    async with open_session() as s:
        w = await _world(s)
        panel_factory(ScriptedPanel([PanelError(ErrorKind.UNKNOWN, "read timeout")], remote=None))
        assert await vpn.provision_order(s, w["order"].id) == "retry_scheduled"


async def test_provisioning_kill_switch_leaves_the_order_untouched(panel_factory):
    from melorin.kernel.models.system import FeatureFlag

    async with open_session() as s:
        w = await _world(s)
        panel = panel_factory(ScriptedPanel())
        s.add(FeatureFlag(key="provisioning", scope_type="global", scope_id=None, enabled=False))
        await s.commit()
        assert await vpn.provision_order(s, w["order"].id) == "blocked"
        order = await s.get(Order, w["order"].id)
        assert order.status == "processing" and panel.created == []


async def test_missing_product_marks_the_order_failed_for_review(panel_factory, monkeypatch):
    async with open_session() as s:
        w = await _world(s)
        panel_factory(ScriptedPanel())
        order = await s.get(Order, w["order"].id)
        # PostgreSQL's foreign key forbids a dangling product_id, so the product is made to vanish at lookup
        # time instead (e.g. hard-deleted between payment and provisioning); identical on SQLite and PostgreSQL.
        original_get = type(s).get

        async def get_without_product(self, entity, ident, *a, **kw):
            if entity is vpn.Product:
                return None
            return await original_get(self, entity, ident, *a, **kw)

        monkeypatch.setattr(type(s), "get", get_without_product)
        assert await vpn.provision_order(s, order.id) == "failed"
        assert order.status == "provisioning_failed" and order.needs_review is True


async def test_renewal_restarts_the_existing_account_on_its_own_panel_with_the_package_time_and_volume(panel_factory):
    """Renewal is not additive: the account ends up exactly like a new account of its package (also when it was unlimited)."""
    async with open_session() as s:
        w = await _world(s)
        panel = panel_factory(ScriptedPanel())
        await vpn.provision_order(s, w["order"].id)
        first = await s.get(Order, w["order"].id)
        acc = await s.get(VpnAccount, first.vpn_account_id)
        acc.sold_traffic_bytes = 0  # was an unlimited account; the package has a volume, so that is what it shows now
        # SQLite hands back naive datetimes; PostgreSQL (timestamptz) returns aware ones, so pin an aware value.
        acc.sold_expires_at = dt.datetime.now(dt.UTC) + dt.timedelta(days=10)
        renewal = await make_order(s, user=w["user"], store=w["store"], product=w["product"], total=2_000, status="paid", number="RENEW1")
        renewal.kind, renewal.vpn_account_id = "renewal", acc.id
        await s.commit()
        result = await vpn.provision_order(s, renewal.id)
        assert result == "completed", renewal.last_error
        username, expire, traffic = panel.extended[-1]
        assert username == acc.username and traffic == w["product"].traffic_gb * 1024**3
        assert panel.operation_ids[-1] == str(renewal.id)
        expected = dt.datetime.now(dt.UTC) + dt.timedelta(days=w["product"].duration_days)  # from now, not old expiry + package
        assert abs(expire - expected) < dt.timedelta(minutes=2)
        attempt = (await s.scalars(select(ProvisioningAttempt).order_by(ProvisioningAttempt.created_at))).all()[-1]
        assert attempt.action == "extend"


async def test_completed_provisioning_is_audited_and_counts_one_bundle_sale(panel_factory):
    async with open_session() as s:
        w = await _world(s)
        panel_factory(ScriptedPanel())
        await vpn.provision_order(s, w["order"].id)
        await s.refresh(w["group"])
        assert w["group"].sold_count == 1
        audit = await s.scalar(select(AuditEvent).where(AuditEvent.action == "provisioning.completed"))
        assert audit is not None and audit.actor_type == "system"


async def test_renewal_of_an_account_whose_panel_vanished_stops_for_review_instead_of_crashing(panel_factory, monkeypatch):
    """r15 (mypy ratchet 1 -> 0): a dangling panel/destination reference is a data defect no retry fixes; park the order, touch no panel."""
    async with open_session() as s:
        w = await _world(s)
        panel = panel_factory(ScriptedPanel())
        await vpn.provision_order(s, w["order"].id)
        first = await s.get(Order, w["order"].id)
        acc = await s.get(VpnAccount, first.vpn_account_id)
        renewal = await make_order(s, user=w["user"], store=w["store"], product=w["product"], total=2_000, status="paid", number="RENEW2")
        renewal.kind, renewal.vpn_account_id = "renewal", acc.id
        await s.commit()
        original_get = type(s).get

        async def get_without_panel(self, entity, ident, *a, **kw):
            if entity is vpn.Panel:
                return None
            return await original_get(self, entity, ident, *a, **kw)

        monkeypatch.setattr(type(s), "get", get_without_panel)
        assert await vpn.provision_order(s, renewal.id) == "needs_review"
        assert renewal.status == "provisioning_failed" and renewal.needs_review is True
        assert panel.extended == []


@pytest.mark.parametrize("confirmed,final_transient", [(False, False), (False, True), (True, False)])
async def test_paid_renewal_reconciles_only_the_same_operation_and_holds_uncertain_refunds(panel_factory, confirmed, final_transient):
    class PaidPanel(ScriptedPanel):
        kind = "upstream_bot"

        def __init__(self, remote):
            last = ErrorKind.TRANSIENT if final_transient else ErrorKind.UNKNOWN
            super().__init__(
                [PanelError(ErrorKind.UNKNOWN, "confirmation timed out")] * 3 + [PanelError(last, "later failure")], remote=remote
            )
            self.reconciled_ids = []

        async def reconcile_renewal(self, username, operation_id):
            self.reconciled_ids.append(operation_id)
            return self.remote if confirmed else None

    async with open_session() as s:
        w = await _world(s)
        initial = panel_factory(ScriptedPanel())
        await vpn.provision_order(s, w["order"].id)
        acc = await s.get(VpnAccount, w["order"].vpn_account_id)
        remote = initial._account(
            acc.username, dt.datetime.now(dt.UTC) + dt.timedelta(days=w["product"].duration_days), w["product"].traffic_gb * 1024**3
        )
        panel = panel_factory(PaidPanel(remote))
        order = await make_order(s, user=w["user"], store=w["store"], product=w["product"], total=2_000, status="paid", number="RECON1")
        order.kind, order.vpn_account_id = "renewal", acc.id
        await s.commit()
        if confirmed:
            assert await vpn.provision_order(s, order.id) == "completed_after_reconcile"
            assert order.status == "completed"
        else:
            results = [await vpn.provision_order(s, order.id) for _ in range(4)]
            assert results == ["retry_scheduled", "retry_scheduled", "retry_scheduled", "needs_review"]
            assert order.status == "provisioning_failed" and order.needs_review
        expected_reconciles = 1 if confirmed else 3 if final_transient else 4
        assert panel.reconciled_ids == [str(order.id)] * expected_reconciles
        assert panel.operation_ids == [str(order.id)] * (1 if confirmed else 4)
