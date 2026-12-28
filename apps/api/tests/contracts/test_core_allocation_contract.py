"""Architecture guard: account placement belongs to the core, not to a channel."""

import ast
import re
from pathlib import Path

from _source import _raw_text, normalize_source

ROOT = Path(__file__).resolve().parents[4]


def read(rel):
    """Read a repo file; Python sources are layout-normalised (M6.7)."""
    text = _raw_text(ROOT / rel)
    return normalize_source(text) if str(rel).endswith(".py") else text


def test_channels_never_choose_a_server():
    # Channels say WHAT is bought and, since sales bundles, which bundle the customer picked (and the panel in a
    # manual bundle). The core validates every choice; the server is never chosen outside the core.
    for rel in ("apps/telegram-main/runner.py", "apps/store-web/src/App.tsx"):
        src = read(rel)
        # ``selected_destination_id`` is the customer's own choice in a manual bundle; the pinned ``destination_id`` is the core's
        for forbidden in (r"(?<!selected_)destination_id", "default_bundle"):
            assert not re.search(forbidden, src), f"{rel} must not carry allocation data ({forbidden})"
        assert "/orders" in src


def test_every_choice_a_channel_sends_is_validated_by_the_core_before_payment():
    create = _called_names(_function("apps/api/melorin/modules/orders/service/create.py", "create_order"))
    assert create.index("plan_sale") < create.index("pay_with_wallet")
    plan = _called_names(_function("apps/api/melorin/modules/catalog/allocation/sale.py", "plan_sale"))
    assert plan.index("resolve_order_group") < plan.index("requested_account_name") < plan.index("bundle_product")


def test_bot_and_site_share_one_core_order_endpoint():
    router = read("apps/api/melorin/modules/orders/router.py")
    assert "service.create_order(" in router


def _called_names(func: ast.AsyncFunctionDef) -> list[str]:
    calls = []
    for node in ast.walk(func):
        if isinstance(node, ast.Call):
            f = node.func
            calls.append((node.lineno, node.col_offset, f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")))
    return [name for _, _, name in sorted(calls)]  # source order


def _function(rel, name):
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))  # AST needs raw source
    return next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == name)


def test_purchase_and_test_orders_use_core_group_rule_before_any_payment():
    create = _called_names(_function("apps/api/melorin/modules/orders/service/create.py", "create_order"))
    assert "plan_sale" in create
    assert create.index("plan_sale") < create.index("pay_with_wallet")
    assert "resolve_order_group" in _called_names(_function("apps/api/melorin/modules/orders/service/create.py", "create_test_order"))


def test_provisioning_places_accounts_only_through_the_core():
    svc = read("apps/api/melorin/modules/orders/provisioning.py")
    assert "resolve_allocation(" in svc
    assert "def choose_server" not in svc and "def choose_bundle_panel" not in svc
    assert "select(Server" not in svc


def test_server_has_no_product_codes_anywhere():
    for rel in (
        "apps/api/melorin/kernel/models/vpn.py",
        "apps/api/melorin/modules/admin/schemas.py",
        "apps/api/melorin/modules/admin/panels.py",
        "apps/api/melorin/modules/catalog/allocation/routing.py",
    ):
        assert "product_codes" not in read(rel), rel
