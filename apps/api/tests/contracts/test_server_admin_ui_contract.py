from pathlib import Path

from _source import read_source, read_web_source

SRC = Path(__file__).parents[4].joinpath("apps", "admin-web", "src")
ALLOCATION = read_source(Path(__file__).parents[2].joinpath("melorin", "modules", "catalog", "allocation.py"))
ROUTER = read_source(Path(__file__).parents[2].joinpath("melorin", "modules", "admin", "router.py"))


def _ui(name: str) -> str:
    return read_web_source(SRC.joinpath(name))


def test_servers_ui_uses_only_endpoints_that_exist():
    ui = _ui("PanelsView.tsx") + _ui("DestinationForm.tsx")
    for route, decorator in (
        ("/api/v1/admin/destinations", '@router.get("/destinations"'),
        ("/api/v1/admin/destinations", '@router.post("/destinations"'),
        ("/api/v1/admin/destinations/{destination_id}", '@router.patch("/destinations/{destination_id}"'),
        ("/api/v1/admin/destinations/{destination_id}/state", '@router.post("/destinations/{destination_id}/state"'),
    ):
        assert route in ui and decorator in ROUTER
    infra = _ui("infra.tsx")
    assert "/api/v1/admin/products" in infra and "/api/v1/admin/panels" in infra and "useInfra" in ui


def test_servers_live_inside_their_panel_screen():
    """A server is only a capacity slot of one panel: no separate Servers screen, one merged page."""
    assert not SRC.joinpath("ServersView.tsx").exists()
    panels = _ui("PanelsView.tsx") + _ui("PanelsOverlays.tsx")  # overlays split out of PanelsView
    assert "DestinationForm" in panels and "TargetWizard" in panels
    extra = _ui("AdminExtra.tsx")
    assert '"پنل‌ها و مقصدهای فروش": PanelsView' in extra and "ServersView" not in extra
    app = _ui("adminNav.ts")  # menu groups live in adminNav.ts since the App.tsx split
    assert '["پنل‌ها و مقصدهای فروش", PanelTop, "panels"]' in app and '"servers"' not in app
    # menu regroup: the panel screen leads the infrastructure group; bundles and products are catalog entries next to marketing
    infra_group = app[app.index('"زیرساخت و عملیات پنل"') : app.index('"سیستم و امنیت"')]
    assert '"panels"' in infra_group and '"bundles"' not in infra_group
    catalog_group = app[app.index('"کاتالوگ و بازاریابی"') : app.index('"اعلان‌ها، ارتباطات و پشتیبانی"')]
    assert catalog_group.index('"bundles"') < catalog_group.index('"products"')
    # r15: Melorin has never been released, so no legacy hash aliases are kept
    assert "legacyHash" not in app and "legacyHash" not in _ui("infra.tsx") and "legacyHash" not in _ui("App.tsx")


def test_infra_screens_share_one_dependency_model():
    infra = _ui("infra.tsx")
    for endpoint in ("/api/v1/admin/panels", "/api/v1/admin/destinations", "/api/v1/admin/bundles", "/api/v1/admin/products"):
        assert endpoint in infra
    for page in ("PanelsView.tsx", "BundlesView.tsx", "ProductsView.tsx"):
        ui = _ui(page)
        assert "useInfra" in ui and "InfraChain" in ui, page
    # an unknown panel health blocks allocation in the core, so the UI must treat it as not ready; ``degraded`` (a node fails, the
    # panel still serves) sells, so the UI must not block it (PG-01)
    assert "panel.health_status in SELLABLE_STATES" in ALLOCATION and 'h === "unknown"' in infra and '"degraded"' in infra


def test_server_edit_never_resends_unchanged_fields():
    form = _ui("DestinationForm.tsx")
    assert 'client.patch("/api/v1/admin/destinations/{destination_id}"' in form and "JSON.stringify(v) !== JSON.stringify(was[k])" in form


def test_group_membership_is_saved_with_the_field_the_api_reads():
    """Regression: a form once PATCHed a field the API ignores. Membership is ``destination_ids``, saved by the bundle screen only."""
    schemas = read_source(Path(__file__).parents[2].joinpath("melorin", "modules", "admin", "schemas.py"))
    update = schemas[schemas.index("class UpdateBundle") : schemas.index("class UpdateBundleDestination")]
    assert "destination_ids" in update and "panel_ids" not in update
    screen = _ui("BundlesView.tsx")
    assert "destination_ids" in screen and "destination_labels" in screen
    for name in ("BundlesView.tsx", "infra.tsx", "PanelsView.tsx", "PanelDrawer.tsx"):
        assert "panel_ids" not in _ui(name) and "member_labels" not in _ui(name), name


def test_bundle_screen_manages_packages_through_bundle_endpoints():
    """The bundle screen edits packages (and per-bundle prices) via /bundles/{id}/products, never via the product PATCH."""
    groups = (
        _ui("BundlesView.tsx") + _ui("bundles/BundleDrawer.tsx") + _ui("bundles/BundleParts.tsx") + _ui("bundles/BundlePackages.tsx")
    )  # split by T31 and the r22 pass
    assert "/products/" in groups and "kind_label" in groups and "destination_labels" in groups
    assert "default_bundle_id" not in groups
    assert "PRODUCT_DEFAULT_BUNDLE" in ROUTER and "/bundles/{bundle_id}/products" in ROUTER
