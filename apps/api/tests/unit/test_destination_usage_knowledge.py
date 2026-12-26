"""A fill that is not known is not free room (ADR-001, acceptance 7 and 20): when the panel's count decides how full a
group destination is, a missing or old count stops NEW sales and is shown as unknown."""

import datetime as dt

from melorin.core.db import utcnow
from melorin.kernel.models.vpn import Destination, Panel
from melorin.modules.catalog.allocation import sale_blocker
from melorin.modules.panel_integrations import capacity as cap


def _group(**kw) -> tuple[Destination, Panel]:
    panel = Panel(name="p", kind="pasarguard", base_url="https://panel.example", config={}, is_enabled=True, health_status="healthy")
    values = dict(
        name="VIP1",
        capacity=10,
        is_enabled=True,
        allow_test=True,
        sellable=True,
        capacity_source="panel",
        target={"group_ids": [1]},
        target_type="group",
        remote_target_id="1",
        remote_state="present",
        remote_usage=4,
        remote_usage_at=utcnow(),
    )
    return Destination(**{**values, **kw}), panel


def test_a_fresh_count_fills_the_destination():
    destination, panel = _group()
    view = cap.capacity_view(destination, 1, 2)
    assert (view["used"], view["free"], view["panel_users"], view["usage_unknown"]) == (6, 4, 4, False)
    assert sale_blocker(destination, panel, accounts=1, held=2) is None


def test_a_missing_or_old_count_stops_new_sales_and_shows_no_free_room():
    old = utcnow() - cap.USAGE_MAX_AGE - dt.timedelta(minutes=1)
    for kw in ({"remote_usage": None, "remote_usage_at": None}, {"remote_usage_at": old}):
        destination, panel = _group(**kw)
        view = cap.capacity_view(destination, 0)
        assert (view["state"], view["free"], view["usage_unknown"]) == ("unknown", 0, True), kw
        assert "خوانده نشده" in sale_blocker(destination, panel, accounts=0, held=0), kw


def test_counting_melorins_own_accounts_needs_no_panel_figure():
    destination, panel = _group(capacity_source="melorin", remote_usage=None, remote_usage_at=None)
    assert sale_blocker(destination, panel, accounts=9, held=0) is None
    assert sale_blocker(destination, panel, accounts=9, held=1) == "ظرفیت مقصد پر است"


def test_only_a_group_has_a_panel_count():
    destination, panel = _group(target={"user_template_id": 5}, target_type="template", remote_target_id="5", remote_usage=99)
    assert cap.capacity_source_of(destination) == "melorin"
    assert cap.capacity_view(destination, 3)["used"] == 3 and cap.panel_users(destination) is None
    assert sale_blocker(destination, panel, accounts=3, held=0) is None


def test_sales_since_the_reading_are_added_to_the_panels_count():
    destination, panel = _group(remote_usage=9)
    assert cap.effective_load(destination, 2, 0, unseen=1) == 10  # 9 the panel saw + 1 sold since
    assert sale_blocker(destination, panel, accounts=2, held=0, unseen=1) == "ظرفیت مقصد پر است"
    assert cap.effective_load(destination, 12, 1, unseen=1) == 13  # Melorin's own count is the floor
    own, _ = _group(capacity_source="melorin")
    assert cap.effective_load(own, 2, 0, unseen=1) == 2  # its own count already has that account
