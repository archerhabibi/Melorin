"""Admin API composition root.

The former 1,900-line router now lives in one module per route family
(overview, products, panels, bundles, payments, orders, directory, tickets,
reseller_applications, settings, coupons, identity_reviews). Paths, methods and
schemas are unchanged; this module only assembles them under ``/admin``.
"""

from fastapi import APIRouter

from melorin.modules.admin.admins import router as admins_router
from melorin.modules.admin.backups import router as backups_router
from melorin.modules.admin.integrations import router as integrations_router
from melorin.modules.admin.resellers import router as resellers_router
from melorin.modules.admin.overview import router as overview_router
from melorin.modules.reports.admin_router import router as reports_admin_router
from melorin.modules.admin.products import router as products_router
from melorin.modules.admin.panels import router as panels_router
from melorin.modules.admin.panel_admins import router as panel_admins_router
from melorin.modules.admin.panel_reconciliation import router as panel_reconciliation_router
from melorin.modules.admin.panel_orphans import router as panel_orphans_router
from melorin.modules.admin.store_vpn_notices import router as store_vpn_notices_router
from melorin.modules.admin.panel_live_events import router as panel_live_events_router
from melorin.modules.admin.panel_operations import router as panel_operations_router
from melorin.modules.admin.panel_monitoring import router as panel_monitoring_router
from melorin.modules.admin.bundles import router as bundles_router
from melorin.modules.admin.targets import router as targets_router
from melorin.modules.admin.capacity import router as capacity_router
from melorin.modules.admin.templates import router as templates_router
from melorin.modules.admin.payments import router as payments_router
from melorin.modules.admin.orders import router as orders_router
from melorin.modules.admin.directory import router as directory_router
from melorin.modules.admin.tickets import router as tickets_router
from melorin.modules.admin.manual_tasks import router as manual_tasks_router
from melorin.modules.admin.broadcasts import router as broadcasts_router
from melorin.modules.admin.reseller_applications import router as reseller_applications_router
from melorin.modules.admin.settings import router as settings_router
from melorin.modules.admin.coupons import router as coupons_router
from melorin.modules.admin.identity_reviews import router as identity_reviews_router
from melorin.modules.admin.identity_auto import router as identity_auto_router
from melorin.modules.admin.identity_persons import router as identity_persons_router
from melorin.modules.admin.button_styles import router as button_styles_router
from melorin.modules.admin.channel_join import router as channel_join_router
from melorin.modules.admin.wallet_adjustments import router as wallet_adjustments_router

router = APIRouter(prefix="/admin", tags=["admin"])
router.include_router(integrations_router)
router.include_router(resellers_router)
# The route families already carry the /admin prefix and tag; their routes are attached directly (not wrapped) so
# ``router.routes`` lists every admin endpoint with its final path, exactly as before the split.
for _family in (
    admins_router,
    overview_router,
    reports_admin_router,
    products_router,
    panels_router,
    panel_admins_router,
    panel_reconciliation_router,
    panel_orphans_router,
    store_vpn_notices_router,
    panel_live_events_router,
    panel_operations_router,
    panel_monitoring_router,
    targets_router,
    capacity_router,
    templates_router,
    bundles_router,
    payments_router,
    orders_router,
    directory_router,
    tickets_router,
    reseller_applications_router,
    manual_tasks_router,
    broadcasts_router,
    settings_router,
    coupons_router,
    identity_reviews_router,
    identity_auto_router,
    identity_persons_router,
    button_styles_router,
    channel_join_router,
    wallet_adjustments_router,
    backups_router,
):
    router.routes.extend(_family.routes)
