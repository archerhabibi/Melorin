import { useMemo, useRef, useState } from 'react';
import { AlertTriangle, ChevronDown, Layers, MapPin, Plus, RefreshCw, Save, Server } from 'lucide-react';
import { typedClient } from '../../api/api.ts';
import { Badge, dt, sid } from '../../shared/ui.tsx';
import {
  Drawer,
  Field,
  NumInput,
  Section,
  Segmented,
  Switch,
  Toggle,
  DeleteButton,
  errText,
  num,
  tint,
} from '../../shared/kit.tsx';
import { RelChip, Warn, destinationState } from '../panel-operations/infra.tsx';
import { TargetPicker } from './TargetPicker.tsx';
import { ago, capacityLabel, describeTarget, needsTarget } from './targets.ts';
import type { Json, Rec, Toast } from '../../shared/types.ts';

// A destination is a capacity slot of ONE panel, so this form never asks "which panel":
// the panel is the context it is opened from (PanelsView). Moving a destination to another panel is
// kept as an advanced edit, allowed only while the destination has no accounts.
const PRESETS = [50, 100, 250, 500, 1000];
// Who fills a one-group destination (capacity_source). Other kinds are always counted from Melorin's own accounts.
const SOURCES = [
  ['panel', 'همهٔ کاربران گروه در پنل'],
  ['melorin', 'فقط اکانت‌های فعال Melorin'],
];
const SOURCE_NOTES: Record<string, string> = {
  panel: 'کاربران منقضی، تمام‌حجم و کاربرانی که بیرون از Melorin ساخته شده‌اند هم جا می‌گیرند.',
  melorin:
    'فقط اکانت‌های فعال و در حال ساخت Melorin و خریدهای در انتظار ساخت شمرده می‌شوند. کاربرانی که بیرون از Melorin روی این گروه ساخته شده‌اند دیده نمی‌شوند.',
};
const EMPTY = (panel: Json, name = '') => ({
  name,
  panel_id: panel?.id || '',
  location: '',
  capacity: '500',
  allow_test: true,
  target: null,
  capacity_source: 'panel',
});
const fromDestination = (s: Json) => ({
  name: s.name,
  panel_id: s.panel_id,
  location: s.location || '',
  capacity: String(s.capacity),
  allow_test: !!s.allow_test,
  target: s.target || null,
  // For other kinds the server answers «melorin» whatever is stored; a group picked now starts from the default.
  capacity_source: s.target_type === 'group' ? s.capacity_source || 'panel' : 'panel',
});
const payload = (f: Json) => ({
  name: f.name.trim(),
  panel_id: f.panel_id,
  location: f.location.trim() || null,
  capacity: Number(f.capacity),
  allow_test: f.allow_test,
  target: f.target,
  capacity_source: f.capacity_source,
});

function validate(f: Json, mustPick: boolean) {
  const e: Rec = {};
  if (!f.name.trim()) e.name = 'نام مقصد را وارد کنید';
  const t = f.target;
  const one = t && (t.user_template_id > 0 || t.group_ids?.length === 1 || t.inbound_ids?.length === 1);
  if (mustPick && !one) e.target = 'دقیقاً یک گروه، تمپلیت یا اینباند انتخاب کنید';
  const c = Number(f.capacity);
  if (!(c >= 1 && c <= 100000)) e.capacity = 'ظرفیت باید بین ۱ تا ۱۰۰٬۰۰۰ باشد';
  return e;
}

/**
 * Add / edit a destination of `panel` (POST /admin/destinations, PATCH /admin/destinations/{id}).
 * `destination` null = add. Edit sends only the fields that changed.
 */
export function DestinationForm({
  api,
  infra,
  panel: panelProp,
  destination,
  locations = [],
  toggling,
  onToggle,
  onDelete,
  toast,
  onClose,
  onSaved,
}: {
  api?: Json;
  infra?: Json;
  panel?: Json;
  destination?: Json;
  locations?: Json;
  toggling?: Json;
  onToggle?: Json;
  onDelete?: Json;
  toast: Toast;
  onClose?: Json;
  onSaved?: Json;
}) {
  const edit = !!destination;
  const panels = infra.panels.rows || [],
    products = infra.products.failed ? [] : infra.products.rows,
    idx = infra.idx;
  const siblings = panelProp ? (idx.destinationsByPanel.get(panelProp.id) || []).length : 0;
  const [f, setF] = useState(() =>
    destination
      ? fromDestination(destination)
      : EMPTY(panelProp, siblings ? `${panelProp.name} ${num(siblings + 1)}` : panelProp?.name || ''),
  );
  const base = useRef(JSON.stringify(f));
  const [tried, setTried] = useState(false);
  const [busy, setBusy] = useState(false);
  const [srvErr, setSrvErr] = useState('');
  const [adv, setAdv] = useState(false);
  const first = useRef<Json>(undefined);
  const set = (k: Json) => (v: Json) => {
    setSrvErr('');
    setF((x) => ({ ...x, [k]: v }));
  };
  const dirty = JSON.stringify(f) !== base.current;
  const panel = panels.find((p: Json) => p.id === f.panel_id) || panelProp;
  const needs = needsTarget(panel?.kind);
  // An old destination keeps its target until the admin touches it; a new one, or a changed one, names one object.
  const mustPick =
    needs &&
    (!edit ||
      f.panel_id !== destination.panel_id ||
      JSON.stringify(f.target) !== JSON.stringify(fromDestination(destination).target));
  const err = useMemo(() => validate(f, mustPick), [f, mustPick]);
  const canMove = edit && !(destination.total_accounts > 0) && panels.length > 1;
  const oneGroup = f.target ? f.target.group_ids?.length === 1 : edit && destination.target_type === 'group';
  const showErr = (k: Json) => tried && err[k];
  const active = destination?.active_accounts || 0,
    cap = Number(f.capacity) || 0;

  const submit = async (another: Json) => {
    setTried(true);
    if (Object.keys(err).length) {
      return;
    }
    const now = payload(f);
    let body: Json = now;
    if (edit) {
      const was: Rec = payload(fromDestination(destination));
      body = Object.fromEntries(Object.entries(now).filter(([k, v]) => JSON.stringify(v) !== JSON.stringify(was[k])));
      // A newly picked group takes the choice on screen, not whatever was stored for the old object.
      if (body.target && destination.target_type !== 'group') body.capacity_source = f.capacity_source;
      if (!Object.keys(body).length) {
        onClose();
        return;
      }
    }
    // Only a group has a choice to send; a new destination already defaults to the panel.
    if (!oneGroup || (!edit && body.capacity_source === 'panel')) {
      const { capacity_source: _unsent, ...rest } = body;
      body = rest;
    }
    setBusy(true);
    setSrvErr('');
    try {
      const client = typedClient(api.base);
      const { response: r, error } = edit
        ? await client.patch('/api/v1/admin/destinations/{destination_id}', {
            params: { path: { destination_id: destination.id } },
            body,
          })
        : await client.post('/api/v1/admin/destinations', { body });
      if (!r.ok) {
        setSrvErr(
          await errText({ json: async () => error }, edit ? 'ذخیره تغییرات ناموفق بود' : 'ثبت مقصد ناموفق بود'),
        );
        return;
      }
      toast(edit ? 'تغییرات مقصد ذخیره شد' : 'مقصد ثبت شد');
      await onSaved();
      if (another && !edit) {
        const next = {
          ...EMPTY(panel),
          location: f.location,
          capacity: f.capacity,
          allow_test: f.allow_test,
          target: null,
          capacity_source: f.capacity_source,
        };
        base.current = JSON.stringify(next);
        setF(next);
        setTried(false);
        first.current?.focus();
      } else onClose();
    } catch {
      setSrvErr('ارتباط با سرور برقرار نشد');
    } finally {
      setBusy(false);
    }
  };

  const st = destinationState(
    { is_enabled: destination ? destination.is_enabled : true, capacity: cap, active_accounts: active },
    panel,
  );
  const groups = edit ? idx.groupsByDestination.get(destination.id) || [] : [];

  return (
    <Drawer
      help={{ slug: 'panels', anchor: 'destination-drawer' }}
      title={edit ? `ویرایش «${destination.name}»` : 'افزودن مقصد'}
      subtitle={`روی پنل «${panel?.name || '—'}»${edit ? ` · شناسه ${sid(destination.id)}` : ''}`}
      icon={
        <span
          className="grid h-11 w-11 shrink-0 place-items-center rounded-xl"
          style={tint(edit && !destination.is_enabled ? 'mu' : 'in')}
        >
          <Server size={20} />
        </span>
      }
      dirty={dirty}
      busy={busy}
      onClose={onClose}
      error={srvErr}
      danger={edit && onDelete && <DeleteButton label="حذف مقصد" busy={busy} onClick={() => onDelete(destination)} />}
      footer={
        <>
          <button className="btn" disabled={busy || (edit && !dirty)} onClick={() => submit(false)}>
            {busy ? <RefreshCw size={15} className="animate-spin" /> : <Save size={15} />}
            {edit ? 'ذخیره تغییرات' : 'ثبت مقصد'}
          </button>
          {!edit && (
            <button className="btn btn-g !py-2 !text-sm" disabled={busy} onClick={() => submit(true)}>
              <Plus size={14} />
              ثبت و افزودن دیگری
            </button>
          )}
        </>
      }
    >
      {edit && (
        <Section title="وضعیت">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span className="flex items-center gap-2">
              <Badge s={destination.is_enabled ? 'active' : 'disabled'} />
              <span className="text-xs text-[var(--mu)]">
                {num(destination.active_accounts)} اکانت فعال از {num(destination.capacity)} ظرفیت
              </span>
            </span>
            <label className="flex items-center gap-2 text-xs font-bold">
              <Switch
                checked={destination.is_enabled}
                disabled={toggling}
                onChange={(v: Json) => onToggle(destination, v)}
                label="فعال بودن مقصد"
              />
              {destination.is_enabled ? 'فعال' : 'غیرفعال'}
            </label>
          </div>
          {!destination.is_enabled && (
            <p className="text-[11px] leading-5 text-[var(--mu)]">
              مقصد غیرفعال برای اکانت جدید انتخاب نمی‌شود؛ اکانت‌های موجود حذف نمی‌شوند.
            </p>
          )}
          <p className="text-[11px] text-[var(--mu)]">
            ایجاد: {dt(destination.created_at)} · آخرین ویرایش: {dt(destination.updated_at)}
          </p>
        </Section>
      )}

      <Section
        title="مشخصات"
        hint="مقصد یعنی یک گروه یا اینباند مشخص روی همین پنل با ظرفیت خودش؛ وقتی پر شود، فروش بعدی به مقصد بعدی می‌رود. تمدید همیشه روی مقصد قبلی می‌ماند."
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="نام مقصد" error={showErr('name')}>
            <input
              ref={first}
              data-autofocus
              className="inp"
              value={f.name}
              maxLength={100}
              placeholder="مثلاً Germany-1"
              onChange={(e) => set('name')(e.target.value)}
            />
          </Field>
          <Field label="موقعیت (اختیاری)" hint="فقط برای نمایش و سازمان‌دهی">
            <div className="relative">
              <MapPin
                size={15}
                className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-[var(--mu)]"
              />
              <input
                list="destination-locations"
                className="inp !pr-9"
                value={f.location}
                maxLength={100}
                placeholder="مثلاً آلمان"
                onChange={(e) => set('location')(e.target.value)}
              />
              <datalist id="destination-locations">
                {locations.map((l: Json) => (
                  <option key={l} value={l} />
                ))}
              </datalist>
            </div>
          </Field>
        </div>
      </Section>

      {needs && (
        <Section
          title="مقصد اتصال"
          hint="هر مقصد دقیقاً یک گروه، تمپلیت یا اینباند است. اکانت‌های موجود هرگز جابه‌جا نمی‌شوند."
        >
          {edit && destination.target_type === 'legacy' && (
            <Warn>
              این مقصد از قبل مانده و مقصد مشخصی ندارد، پس فروخته نمی‌شود. اگر اکانت ندارد یک مورد انتخاب کنید؛ اگر
              دارد، مقصد تازه بسازید و این را خاموش کنید.
            </Warn>
          )}
          <TargetPicker
            key={f.panel_id}
            api={api}
            panel={panel}
            value={f.target}
            onChange={set('target')}
            note={(listing) => (
              <>
                {showErr('target') && <p className="text-[11px] text-[var(--bd)]">{err.target}</p>}
                {edit && (
                  <p className="text-[11px] text-[var(--mu)]">
                    فعلاً:{' '}
                    {describeTarget(
                      destination.effective_target && Object.keys(destination.effective_target).length
                        ? destination.effective_target
                        : destination.target,
                      listing,
                    )}{' '}
                    · آخرین تخصیص: {ago(destination.last_assigned_at)}
                  </p>
                )}
              </>
            )}
          />
          {edit && (destination.warnings || []).map((w: Json) => <Warn key={w}>{w}</Warn>)}
        </Section>
      )}

      <Section title={capacityLabel(panel?.kind, f.target)} hint="سقف اکانت‌های فعال روی این مقصد.">
        <Field label="تعداد اکانت فعال" error={showErr('capacity')}>
          <NumInput value={f.capacity} onChange={set('capacity')} suffix="اکانت" placeholder="500" />
        </Field>
        <div className="flex flex-wrap gap-1.5">
          {PRESETS.map((n) => (
            <button
              key={n}
              type="button"
              onClick={() => set('capacity')(String(n))}
              className={`btn btn-g ${Number(f.capacity) === n ? '!border-[var(--ac)]' : ''}`}
            >
              {num(n)}
            </button>
          ))}
        </div>
        {oneGroup && (
          <div className="space-y-2">
            <p className="text-xs font-bold">چه اکانت‌هایی جا می‌گیرند؟</p>
            <Segmented
              label="چه اکانت‌هایی جا می‌گیرند"
              value={f.capacity_source}
              onChange={set('capacity_source')}
              options={SOURCES}
            />
            <p className="text-[11px] leading-5 text-[var(--mu)]">{SOURCE_NOTES[f.capacity_source]}</p>
          </div>
        )}
        {edit && cap > 0 && cap < active && (
          <p className="flex items-start gap-2 rounded-lg bg-[var(--wnb)] p-3 text-xs leading-6 text-[var(--wn)]">
            <AlertTriangle size={15} className="mt-1 shrink-0" />
            ظرفیت از تعداد اکانت‌های فعال ({num(active)}) کمتر است؛ اکانت جدید ساخته نمی‌شود ولی اکانت‌های موجود
            دست‌نخورده می‌مانند.
          </p>
        )}
        <Toggle checked={f.allow_test} onChange={set('allow_test')} label="اکانت تست روی این مقصد مجاز باشد" />
      </Section>

      <section>
        <button
          type="button"
          className="flex items-center gap-1.5 text-xs font-bold text-[var(--mu)]"
          aria-expanded={adv}
          onClick={() => setAdv(!adv)}
        >
          <ChevronDown size={14} className={adv ? '' : '-rotate-90'} />
          تنظیمات پیشرفته
        </button>
        {adv && (
          <div className="mt-3 space-y-4">
            {canMove && (
              <Section title="انتقال به پنل دیگر" hint="فقط تا وقتی مقصد هیچ اکانتی ندارد ممکن است.">
                <select
                  aria-label="پنل مقصد"
                  className="inp"
                  value={f.panel_id}
                  onChange={(e) => setF((x) => ({ ...x, panel_id: e.target.value, target: null }))}
                >
                  {panels.map((p: Json) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              </Section>
            )}
          </div>
        )}
      </section>

      <div className="space-y-2 rounded-xl bg-[var(--sf2)] p-3 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-bold text-[var(--mu)]">وضعیت فروش:</span>
          <span className={`badge b-${st.tone}`}>{st.label}</span>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="font-bold text-[var(--mu)]">بسته‌های این مقصد:</span>
          {groups.length ? (
            groups.map((g: Json) => (
              <RelChip key={g.id} to="bundles" params={{ q: g.name }} tone="wn" Icon={Layers} dim={!g.is_enabled}>
                {g.name}
              </RelChip>
            ))
          ) : (
            <span className="text-[var(--mu)]">هیچ — تا در «بسته‌های فروش» به یک بسته اضافه نشود فروخته نمی‌شود</span>
          )}
        </div>
        {panel && panel.health_status !== 'healthy' && (
          <Warn>
            پنل «{panel.name}» {panel.is_enabled ? 'سالم نیست یا هنوز بررسی نشده' : 'غیرفعال است'}؛ تا آن موقع روی این
            مقصد اکانت جدید ساخته نمی‌شود.
          </Warn>
        )}
      </div>
    </Drawer>
  );
}
