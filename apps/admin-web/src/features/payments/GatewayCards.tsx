// «درگاه‌ها» — one editable card per way the main store receives money (card-to-card, Zarinpal). Every field of a destination
// is editable here: details, purchase limits, display order, the on/off switch and the write-only secrets. The server stays the
// authority (422 `details.fields` come back as inline errors); the checks below only spare the admin an obvious round trip.
import { useState } from 'react';
import type { ReactNode } from 'react';
import { Field, Switch } from '../../shared/kit.tsx';

export type FieldErrors = Record<string, string>;

/** A row of GET /api/v1/admin/payment-destinations (PaymentDestinationOut). Secrets are never part of it. */
export interface Destination {
  provider: string;
  is_enabled: boolean;
  public_config: Record<string, unknown>;
  has_secret: boolean;
  secret_fields?: string[];
  /** zarinpal only */
  has_merchant_id?: boolean;
  merchant_id_hint?: string;
  has_access_token?: boolean;
}

export interface SaveInput {
  public_config: Record<string, unknown>;
  secret?: Record<string, unknown>;
}
export type SaveOutcome = { ok: true } | { ok: false; fields: FieldErrors };

interface PanelProps {
  row: Destination | undefined;
  busy: boolean;
  onSave: (provider: string, input: SaveInput) => Promise<SaveOutcome>;
  onToggle: (provider: string, enabled: boolean) => void;
}

export const PROVIDERS = ['manual_card', 'zarinpal'] as const;

const FA_DIGITS = '۰۱۲۳۴۵۶۷۸۹';
const AR_DIGITS = '٠١٢٣٤٥٦٧٨٩';
const toAscii = (s: string) =>
  s.replace(/[۰-۹٠-٩]/g, (d) => String(FA_DIGITS.includes(d) ? FA_DIGITS.indexOf(d) : AR_DIGITS.indexOf(d)));
const asText = (v: unknown) => (v === undefined || v === null ? '' : String(v));

/** '' -> null (no limit); "۱٬۵۰۰" -> 1500; anything that is not a whole number -> NaN. */
export function toInt(s: string): number | null {
  const t = toAscii(s).replace(/[\s,٬،]/g, '');
  if (!t) return null;
  return /^\d+$/.test(t) ? Number(t) : Number.NaN;
}

export const maskCard = (n: unknown) => {
  const d = asText(n).replace(/\D/g, '');
  return d.length >= 8 ? `${d.slice(0, 4)} •••• •••• ${d.slice(-4)}` : '';
};

interface Limits {
  min_amount: string;
  max_amount: string;
  sort_order: string;
}
const limitsOf = (pc: Record<string, unknown>): Limits => ({
  min_amount: asText(pc.min_amount),
  max_amount: asText(pc.max_amount),
  sort_order: asText(pc.sort_order ?? 0),
});

/** The numbers of a form, or the first problem per field. */
export function readLimits(f: Limits) {
  const min = toInt(f.min_amount);
  const max = toInt(f.max_amount);
  const order = toInt(f.sort_order);
  const errors: FieldErrors = {};
  const whole = 'یک عدد صحیح و بدون اعشار وارد کنید.';
  if (Number.isNaN(min)) errors.min_amount = whole;
  if (Number.isNaN(max)) errors.max_amount = whole;
  if (Number.isNaN(order)) errors.sort_order = whole;
  else if (order !== null && order > 9999) errors.sort_order = 'ترتیب نمایش حداکثر ۹۹۹۹ است.';
  if (min && max && max < min) errors.max_amount = 'حداکثر مبلغ نباید از حداقل مبلغ کمتر باشد.';
  return { min, max, order: order ?? 0, errors };
}

function LimitFields<T extends Limits>({ f, set, errors }: { f: T; set: (v: T) => void; errors: FieldErrors }) {
  return (
    <>
      <div className="grid grid-cols-2 gap-3">
        <Field label="حداقل مبلغ" error={errors.min_amount} hint="۰ یا خالی = بدون محدودیت">
          <input
            dir="ltr"
            inputMode="numeric"
            className="inp"
            value={f.min_amount}
            onChange={(e) => set({ ...f, min_amount: e.target.value })}
          />
        </Field>
        <Field label="حداکثر مبلغ" error={errors.max_amount} hint="۰ یا خالی = بدون محدودیت">
          <input
            dir="ltr"
            inputMode="numeric"
            className="inp"
            value={f.max_amount}
            onChange={(e) => set({ ...f, max_amount: e.target.value })}
          />
        </Field>
      </div>
      <Field
        label="ترتیب نمایش"
        error={errors.sort_order}
        hint="عدد کوچک‌تر در لیست روش‌های پرداخت بالاتر دیده می‌شود."
      >
        <input
          dir="ltr"
          inputMode="numeric"
          className="inp"
          value={f.sort_order}
          onChange={(e) => set({ ...f, sort_order: e.target.value })}
        />
      </Field>
    </>
  );
}

function PanelHead({
  title,
  provider,
  row,
  busy,
  onToggle,
  children,
}: {
  title: string;
  provider: string;
  row: Destination | undefined;
  busy: boolean;
  onToggle: PanelProps['onToggle'];
  children?: ReactNode;
}) {
  return (
    <div className="mb-3 flex items-center justify-between gap-2">
      <h4 className="font-bold">{title}</h4>
      <span className="flex items-center gap-2">
        {children}
        <span className="text-[11px] text-[var(--mu)]">
          {row?.is_enabled ? 'فعال' : row ? 'غیرفعال' : 'ذخیره نشده'}
        </span>
        <Switch
          checked={!!row?.is_enabled}
          disabled={!row || busy}
          title={row ? undefined : 'ابتدا اطلاعات را ذخیره کنید'}
          label={`فعال بودن ${title}`}
          onChange={(v: boolean) => onToggle(provider, v)}
        />
      </span>
    </div>
  );
}

function CardPanel({ row, busy, onSave, onToggle }: PanelProps) {
  const pc = row?.public_config ?? {};
  const [f, setF] = useState({
    card_number: asText(pc.card_number),
    holder: asText(pc.holder),
    bank: asText(pc.bank),
    ...limitsOf(pc),
  });
  const [serverErrors, setServerErrors] = useState<FieldErrors>({});
  const lim = readLimits(f);
  const errors = { ...serverErrors, ...lim.errors };
  const valid = !!f.card_number.trim() && !!f.holder.trim() && Object.keys(lim.errors).length === 0;
  const save = async () => {
    const out = await onSave('manual_card', {
      public_config: {
        card_number: f.card_number.trim(),
        holder: f.holder.trim(),
        bank: f.bank.trim(),
        min_amount: lim.min,
        max_amount: lim.max,
        sort_order: lim.order,
      },
    });
    setServerErrors(out.ok ? {} : out.fields);
  };
  const masked = maskCard(pc.card_number);
  return (
    <div className="rounded-2xl border border-[var(--ln)] p-4">
      <PanelHead title="کارت‌به‌کارت" provider="manual_card" row={row} busy={busy} onToggle={onToggle}>
        {masked && (
          <span dir="ltr" className="font-mono text-[11px] text-[var(--mu)]">
            {masked}
          </span>
        )}
      </PanelHead>
      <div className="grid gap-3">
        <Field label="شماره کارت" error={errors.card_number}>
          <input
            dir="ltr"
            inputMode="numeric"
            className="inp"
            value={f.card_number}
            onChange={(e) => setF({ ...f, card_number: e.target.value })}
          />
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="نام صاحب کارت" error={errors.holder}>
            <input className="inp" value={f.holder} onChange={(e) => setF({ ...f, holder: e.target.value })} />
          </Field>
          <Field label="بانک" error={errors.bank}>
            <input className="inp" value={f.bank} onChange={(e) => setF({ ...f, bank: e.target.value })} />
          </Field>
        </div>
        <LimitFields f={f} set={setF} errors={errors} />
      </div>
      <button className="btn mt-4" disabled={!valid || busy} onClick={save}>
        ذخیره اطلاعات کارت
      </button>
    </div>
  );
}

function ZarinpalPanel({ row, busy, onSave, onToggle }: PanelProps) {
  const pc = row?.public_config ?? {};
  const [f, setF] = useState({
    merchant_id: '', // write-only: the server only sends a masked hint
    access_token: '',
    clear_access_token: false,
    sandbox: !!pc.sandbox,
    ...limitsOf(pc),
  });
  const [serverErrors, setServerErrors] = useState<FieldErrors>({});
  const lim = readLimits(f);
  const errors = { ...serverErrors, ...lim.errors };
  const hasMerchant = !!row?.has_merchant_id;
  const valid =
    (!!f.merchant_id.trim() || hasMerchant) &&
    !(f.clear_access_token && f.access_token.trim()) &&
    Object.keys(lim.errors).length === 0;
  const save = async () => {
    const secret: Record<string, unknown> = {};
    if (f.merchant_id.trim()) secret.merchant_id = f.merchant_id.trim(); // blank keeps the stored one
    if (f.access_token.trim()) secret.access_token = f.access_token.trim(); // blank keeps the stored one
    if (f.clear_access_token) secret.clear_access_token = true;
    const out = await onSave('zarinpal', {
      public_config: { sandbox: f.sandbox, min_amount: lim.min, max_amount: lim.max, sort_order: lim.order },
      ...(Object.keys(secret).length ? { secret } : {}),
    });
    setServerErrors(out.ok ? {} : out.fields);
  };
  return (
    <div className="rounded-2xl border border-[var(--ln)] p-4">
      <PanelHead title="زرین‌پال" provider="zarinpal" row={row} busy={busy} onToggle={onToggle}>
        {f.sandbox && <span className="badge b-in">Sandbox</span>}
      </PanelHead>
      <div className="grid gap-3">
        <Field
          label="Merchant ID"
          error={errors.merchant_id || errors.secret}
          hint={
            hasMerchant
              ? `Merchant ID ذخیره شده است (${row?.merchant_id_hint}) و نمایش داده نمی‌شود؛ برای حفظ آن خالی بگذارید.`
              : undefined
          }
        >
          <input
            dir="ltr"
            className="inp font-mono text-xs"
            value={f.merchant_id}
            placeholder={hasMerchant ? 'برای حفظ مقدار فعلی خالی بگذارید' : ''}
            onChange={(e) => setF({ ...f, merchant_id: e.target.value })}
          />
        </Field>
        <Field label="Access Token (محرمانه و فقط نوشتنی)">
          <input
            dir="ltr"
            type="password"
            autoComplete="new-password"
            className="inp font-mono text-xs"
            value={f.access_token}
            placeholder={row?.has_access_token ? 'توکن ذخیره شده؛ برای حفظ آن خالی بگذارید' : 'توکن دسترسی زرین‌پال'}
            onChange={(e) => setF({ ...f, access_token: e.target.value, clear_access_token: false })}
          />
          <span className="mt-1 block text-xs text-[var(--mu)]">
            {row?.has_access_token
              ? 'توکن فعلی ذخیره است و هرگز نمایش داده نمی‌شود؛ استرداد خودکار فعال است.'
              : 'هنوز توکنی ذخیره نشده است؛ بدون آن استرداد خودکار زرین‌پال انجام نمی‌شود.'}
          </span>
        </Field>
        {row?.has_access_token && (
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={f.clear_access_token}
              onChange={(e) => setF({ ...f, clear_access_token: e.target.checked, access_token: '' })}
            />
            حذف توکن ذخیره‌شده
          </label>
        )}
        <div className="flex items-center justify-between rounded-xl bg-[var(--sf2)] px-3.5 py-3 text-sm font-bold">
          حالت آزمایشی (Sandbox)
          <Switch checked={f.sandbox} onChange={(v: boolean) => setF({ ...f, sandbox: v })} label="حالت Sandbox" />
        </div>
        <LimitFields f={f} set={setF} errors={errors} />
      </div>
      <button className="btn mt-4" disabled={!valid || busy} onClick={save}>
        ذخیره تنظیمات زرین‌پال
      </button>
    </div>
  );
}

/** What makes a panel's inputs start over: a saved change to the destination (not the on/off switch, so a toggle keeps unsaved typing). */
const signature = (r: Destination | undefined) =>
  JSON.stringify([r?.public_config, r?.has_merchant_id, r?.merchant_id_hint, r?.has_access_token]);

export default function GatewayCards({
  rows,
  rev,
  busy,
  onSave,
  onToggle,
}: {
  rows: Destination[];
  /** bumped per provider after every successful save: the inputs start over, so typed secrets never linger in a field */
  rev: Record<string, number>;
  busy: string | null;
  onSave: PanelProps['onSave'];
  onToggle: PanelProps['onToggle'];
}) {
  const by = (p: string) => rows.find((r) => r.provider === p);
  // display order = the order customers see: configured destinations by their sort_order (the server sorts), the rest after
  const order = [
    ...rows
      .map((r) => r.provider)
      .filter((p): p is (typeof PROVIDERS)[number] => (PROVIDERS as readonly string[]).includes(p)),
    ...PROVIDERS.filter((p) => !by(p)),
  ];
  const card = by('manual_card');
  const zp = by('zarinpal');
  const cardBadge = !card
    ? ['b-mu', 'کارت: تنظیم نشده']
    : card.is_enabled
      ? ['b-ok', 'کارت فعال']
      : ['b-mu', 'کارت غیرفعال'];
  const zpBadge = !zp
    ? ['b-mu', 'زرین‌پال: تنظیم نشده']
    : zp.is_enabled && zp.has_merchant_id
      ? ['b-ok', 'زرین‌پال فعال']
      : ['b-mu', 'زرین‌پال غیرفعال'];
  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="font-extrabold">روش‌های دریافت فروشگاه اصلی</h3>
          <p className="text-xs text-[var(--mu)]">
            کارت‌به‌کارت و زرین‌پال؛ نمایندگان روش‌های دریافت خودشان را در پنل خودشان تنظیم می‌کنند.
          </p>
        </div>
        <span className="flex flex-wrap gap-1.5">
          <span className={`badge ${cardBadge[0]}`}>{cardBadge[1]}</span>
          <span className={`badge ${zpBadge[0]}`}>{zpBadge[1]}</span>
        </span>
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        {order.map((p) => {
          const row = by(p);
          const props = { row, busy: busy === p, onSave, onToggle };
          return p === 'manual_card' ? (
            <CardPanel key={`${p}-${rev[p] ?? 0}-${signature(row)}`} {...props} />
          ) : (
            <ZarinpalPanel key={`${p}-${rev[p] ?? 0}-${signature(row)}`} {...props} />
          );
        })}
      </div>
    </section>
  );
}
