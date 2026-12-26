import types
import uuid

from melorin.modules.catalog.allocation import placement_snapshot


def _snapshot(health):
    order = types.SimpleNamespace(bundle_id=None, selected_destination_id=None)
    panel = types.SimpleNamespace(id=uuid.uuid4(), name="PG", kind="pasarguard", config={"group_ids": [2], "api_key": "secret"})
    destination = types.SimpleNamespace(id=uuid.uuid4(), name="main", target=None, destination_health=health)
    return placement_snapshot(order=order, group=None, panel=panel, destination=destination, remote_ref=None)


def test_the_account_snapshot_keeps_the_names_the_capacity_check_read():
    snap = _snapshot({"group_names": {"2": "VIP1"}, "sellable": True, "reasons": []})
    assert snap["target"] == {"group_ids": [2]} and snap["group_names"] == {"2": "VIP1"}
    assert "sellable" not in snap and "secret" not in str(snap)  # names only, never the rest of the verdict or the config


def test_a_destination_never_checked_has_no_names():
    assert "group_names" not in _snapshot(None)
