import uuid

from melorin.modules.catalog.allocation import Candidate, select_allocation
from melorin.modules.catalog.allocation.eligibility import customer_labels


def cand(name, **kw):
    base = dict(
        destination_id=uuid.uuid4(),
        destination_name=name,
        panel_id=uuid.uuid4(),
        panel_name=f"P-{name}",
        destination_enabled=True,
        panel_enabled=True,
        panel_healthy=True,
        allow_test=True,
        capacity=10,
        active_on_destination=0,
    )
    base.update(kw)
    return Candidate(**base)


def test_candidate_has_no_server_level_product_filter():
    """Decision 3.5/B: product eligibility comes from bundle membership only; a Server carries no product allow-list."""
    import dataclasses

    assert "product_codes" not in {f.name for f in dataclasses.fields(Candidate)}
    c = cand("any")
    chosen, _ = select_allocation([c], is_test=False)
    assert chosen is c


def test_default_balancing_is_round_robin_not_least_loaded():
    """The default stays the rotation: a busier destination that waited longer is chosen first (least_active is opt-in)."""
    import datetime as dt

    now = dt.datetime(2026, 11, 5, tzinfo=dt.UTC)
    busy_but_waiting = cand("busy", active_on_destination=5, last_assigned_at=now - dt.timedelta(hours=2))
    free_but_recent = cand("free", active_on_destination=1, last_assigned_at=now)
    chosen, _ = select_allocation([free_but_recent, busy_but_waiting], is_test=False)
    assert chosen is busy_but_waiting


def test_member_sort_breaks_ties_between_never_assigned_destinations():
    a = cand("a", member_sort=5)
    b = cand("b", member_sort=0)
    chosen, _ = select_allocation([a, b], is_test=False)
    assert chosen is b  # neither was ever assigned -> the bundle order decides


def test_test_order_needs_allow_test():
    c = cand("no-test", allow_test=False)
    chosen, reasons = select_allocation([c], is_test=True)
    assert chosen is None and "تست" in reasons[0]


def test_unhealthy_or_disabled_servers_are_rejected():
    cands = [cand("sick", panel_healthy=False), cand("off", destination_enabled=False), cand("pnl-off", panel_enabled=False)]
    chosen, reasons = select_allocation(cands, is_test=False)
    assert chosen is None and len(reasons) == 3


def test_full_server_is_rejected():
    c = cand("full", capacity=2, active_on_destination=2)
    chosen, reasons = select_allocation([c], is_test=False)
    assert chosen is None and "ظرفیت" in reasons[0]


def test_member_sales_limit_excludes_the_member():
    c = cand("capped", member_sales_limit=3, member_sold=3)
    chosen, reasons = select_allocation([c], is_test=False)
    assert chosen is None and "سقف" in reasons[0]


def test_manual_bundle_only_uses_the_selected_destination():
    a = cand("a")
    b = cand("b")
    chosen, _ = select_allocation([a, b], is_test=False, selected_destination_id=b.destination_id)
    assert chosen is b


def test_group_policy_is_one_shared_rule():
    from types import SimpleNamespace

    from melorin.modules.catalog.allocation import group_policy_violation

    g = SimpleNamespace(is_enabled=True, sales_limit=None, sold_count=0, selection_mode="automatic")
    assert group_policy_violation(g, store_access_enabled=None, selected_destination_id=None) is None
    assert group_policy_violation(None, store_access_enabled=None, selected_destination_id=None)
    assert group_policy_violation(g, store_access_enabled=False, selected_destination_id=None)
    assert group_policy_violation(g, store_access_enabled=None, selected_destination_id=uuid.uuid4())  # automatic forbids a choice
    g.selection_mode = "manual"
    assert group_policy_violation(g, store_access_enabled=None, selected_destination_id=None)  # manual needs a choice
    g.sales_limit, g.sold_count = 2, 2
    assert group_policy_violation(g, store_access_enabled=None, selected_destination_id=uuid.uuid4())


# ------------------------------------------------------------------------------------------------------------- least_active
def test_least_active_takes_the_fewest_accounts_in_service_not_the_emptiest_place_count():
    """Expired and used-up accounts fill places but are not in service: they must not decide."""
    worn_out = cand("many-ended", active_on_destination=9, live_accounts=1)
    busy = cand("busy", active_on_destination=4, live_accounts=4)
    assert select_allocation([busy, worn_out], is_test=False, balancing="least_active")[0] is worn_out
    assert select_allocation([busy, worn_out], is_test=False, balancing="least_fill")[0] is busy


def test_least_active_never_reads_an_unknown_count_as_zero():
    unknown = cand("unknown", live_accounts=None)
    known = cand("known", live_accounts=50, capacity=100)
    assert select_allocation([unknown, known], is_test=False, balancing="least_active")[0] is known
    assert select_allocation([unknown], is_test=False, balancing="least_active")[0] is unknown  # still sellable on its own


def test_least_active_breaks_ties_by_turn():
    import datetime as dt

    now = dt.datetime(2026, 11, 5, tzinfo=dt.UTC)
    recent = cand("recent", live_accounts=2, last_assigned_at=now)
    waiting = cand("waiting", live_accounts=2, last_assigned_at=now - dt.timedelta(hours=1))
    assert select_allocation([recent, waiting], is_test=False, balancing="least_active")[0] is waiting


def test_least_active_skips_a_full_destination_and_respects_the_manual_choice():
    full = cand("full", live_accounts=0, capacity=5, active_on_destination=5)
    open_one = cand("open", live_accounts=8)
    other = cand("other", live_accounts=1)
    assert select_allocation([full, open_one, other], is_test=False, balancing="least_active")[0] is other
    chosen, _ = select_allocation(
        [open_one, other], is_test=False, balancing="least_active", selected_destination_id=open_one.destination_id
    )
    assert chosen is open_one


def test_live_accounts_follow_the_capacity_source():
    from melorin.core.db import utcnow
    from melorin.kernel.models.vpn import Destination
    from melorin.modules.panel_integrations.capacity import live_accounts

    d = Destination(name="d", capacity=10, capacity_source="melorin", target_type="group")
    assert live_accounts(d, 3, held=2) == 5  # Melorin's own accounts, the panel is not asked
    d.capacity_source = "panel"
    assert live_accounts(d, 3) is None  # never read
    d.remote_usage, d.remote_usage_at, d.remote_active = 9, utcnow(), 6
    assert live_accounts(d, 3, held=1, unseen=2) == 9  # panel's live + sales since the reading + paid places
    assert live_accounts(d, 8) == 8  # never below what Melorin itself knows is active
    d.remote_usage_at = utcnow().replace(year=2000)
    assert live_accounts(d, 3) is None  # stale
    d.target_type = "template"
    assert live_accounts(d, 3) == 3  # a template has no count of its own on the panel


def test_customer_labels_never_show_two_identical_choices():
    rows = [cand("a", label="آلمان"), cand("b"), cand("c", label="آلمان"), cand("d", member_enabled=False, label="آلمان"), cand("e")]

    assert list(customer_labels(rows).values()) == ["آلمان", "گزینه 2", "آلمان (2)", "گزینه 4"]
