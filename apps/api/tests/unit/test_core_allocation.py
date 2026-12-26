import uuid

from melorin.modules.catalog.allocation import Candidate, select_allocation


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
        active_on_panel=0,
    )
    base.update(kw)
    return Candidate(**base)


def test_candidate_has_no_server_level_product_filter():
    """Decision 3.5/B: product eligibility comes from bundle membership only; a Server carries no product allow-list."""
    import dataclasses

    assert "product_codes" not in {f.name for f in dataclasses.fields(Candidate)}
    c = cand("any")
    chosen, _ = select_allocation([c], product_code="20", is_test=False)
    assert chosen is c


def test_default_balancing_is_round_robin_not_least_loaded():
    """D2/D8: the old "least active" rule is gone. A busier destination that waited longer is chosen first."""
    import datetime as dt

    now = dt.datetime(2026, 11, 5, tzinfo=dt.UTC)
    busy_but_waiting = cand("busy", active_on_destination=5, last_assigned_at=now - dt.timedelta(hours=2))
    free_but_recent = cand("free", active_on_destination=1, last_assigned_at=now)
    chosen, _ = select_allocation([free_but_recent, busy_but_waiting], product_code="10", is_test=False)
    assert chosen is busy_but_waiting


def test_group_mode_uses_the_same_balancing_and_member_sort_breaks_ties():
    a = cand("a", active_on_panel=3, member_sort=5)
    b = cand("b", active_on_panel=1, member_sort=0)
    chosen, _ = select_allocation([a, b], product_code="10", is_test=False, group_mode="automatic")
    assert chosen is b  # never assigned both -> member_sort decides, panel load is no longer a key


def test_test_order_needs_allow_test():
    c = cand("no-test", allow_test=False)
    chosen, reasons = select_allocation([c], product_code="10", is_test=True)
    assert chosen is None and "تست" in reasons[0]


def test_unhealthy_or_disabled_servers_are_rejected():
    cands = [cand("sick", panel_healthy=False), cand("off", destination_enabled=False), cand("pnl-off", panel_enabled=False)]
    chosen, reasons = select_allocation(cands, product_code="10", is_test=False)
    assert chosen is None and len(reasons) == 3


def test_full_server_is_rejected():
    c = cand("full", capacity=2, active_on_destination=2)
    chosen, reasons = select_allocation([c], product_code="10", is_test=False)
    assert chosen is None and "ظرفیت" in reasons[0]


def test_member_sales_limit_excludes_member_in_group_mode():
    c = cand("capped", member_sales_limit=3, member_sold=3)
    chosen, reasons = select_allocation([c], product_code="10", is_test=False, group_mode="automatic")
    assert chosen is None and "سقف" in reasons[0]


def test_manual_group_only_uses_selected_panel():
    a = cand("a")
    b = cand("b")
    chosen, _ = select_allocation([a, b], product_code="10", is_test=False, group_mode="manual", selected_panel_id=b.panel_id)
    assert chosen is b


def test_product_default_group_is_the_bot_and_web_rule():
    # The rule lives in one place: a group-less purchase in direct mode and a group purchase share select_allocation.
    c = cand("only")
    direct, _ = select_allocation([c], product_code="10", is_test=False)
    grouped, _ = select_allocation([c], product_code="10", is_test=False, group_mode="automatic")
    assert direct is c and grouped is c


def test_group_policy_is_one_shared_rule():
    from types import SimpleNamespace

    from melorin.modules.catalog.allocation import group_policy_violation

    g = SimpleNamespace(is_enabled=True, sales_limit=None, sold_count=0, selection_mode="automatic")
    assert group_policy_violation(g, store_access_enabled=None, selected_panel_id=None) is None
    assert group_policy_violation(None, store_access_enabled=None, selected_panel_id=None)
    assert group_policy_violation(g, store_access_enabled=False, selected_panel_id=None)
    assert group_policy_violation(g, store_access_enabled=None, selected_panel_id=uuid.uuid4())  # automatic forbids a choice
    g.selection_mode = "manual"
    assert group_policy_violation(g, store_access_enabled=None, selected_panel_id=None)  # manual needs a choice
    g.sales_limit, g.sold_count = 2, 2
    assert group_policy_violation(g, store_access_enabled=None, selected_panel_id=uuid.uuid4())
