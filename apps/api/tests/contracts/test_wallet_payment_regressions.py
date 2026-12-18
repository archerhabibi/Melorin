from pathlib import Path

from _source import read_source, read_web_source

ROOT = Path(__file__).resolve().parents[2]


def test_main_payment_settings_have_first_class_forms():
    extra = read_web_source(ROOT.parent / "admin-web/src/app/AdminExtra.tsx")
    payments = "".join(
        read_web_source(ROOT.parent / "admin-web/src" / name)
        for name in ("PaymentsView.tsx", "GatewaysTab.tsx", "GatewayCards.tsx", "PaymentParts.tsx", "paymentsShared.tsx")
    )
    # Payment gateway settings now live inside the redesigned Payments screen.
    assert "پرداخت‌ها: PaymentsView" in extra
    # Gateways tab: one first-class edit form per gateway (card-to-card and Zarinpal), saved with PATCH.
    assert "GatewayCards" in payments and "CardPanel" in payments and "ZarinpalPanel" in payments
    assert "payment-destinations" in payments and "manual_card" in payments and "zarinpal" in payments
    assert "card.info" not in payments and "gateway.zarinpal" not in payments  # the global keys are gone
    assert "تنظیمات پیشرفته سیستم" in read_web_source(ROOT.parent / "admin-web/src/features/settings/SettingsView.tsx")


def test_zarinpal_is_validated_as_a_supported_destination():
    source = read_source(ROOT / "melorin/modules/payments/gateway_catalog.py")
    service = read_source(ROOT / "melorin/modules/payments/service.py")
    assert '"zarinpal"' in source
    assert '_CURRENCY_CHECKED = frozenset({"zarinpal", "external_gateway", "crypto", "telegram_stars"})' in service
    assert "validate_destination(provider, currency)" in service


def test_telegram_topup_surfaces_core_configuration_errors():
    source = read_source(ROOT.parent / "telegram-main/runner.py")
    assert "except CoreError as exc:" in source
    assert "⚠️ {exc.message}" in source


def test_wallet_callback_parses_nested_amount_payload():
    source = read_source(ROOT.parent / "telegram-main/runner.py")
    assert 'prefix, _, raw = value.partition(":")' in source
    assert 'if raw == "custom":' in source
    assert "re.fullmatch" in source


def test_panel_health_job_accepts_sync_or_async_adapter_close():
    source = read_source(ROOT / "melorin/modules/panel_integrations/adapters/lifecycle.py")
    assert "inspect.isawaitable(result)" in source
