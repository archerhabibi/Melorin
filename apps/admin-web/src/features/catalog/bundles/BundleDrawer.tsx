import { useMemo, useRef, useState } from 'react';
import { BALANCING } from '../../panels/targets.ts';
import { ArrowDown, ArrowUp, ChevronDown, Layers, Plus, Search, X } from 'lucide-react';
import { Drawer, Field, NumInput, Section, Segmented, Toggle, DeleteButton, num, tint } from '../../../shared/kit.tsx';
import {
  Dot,
  Warn,
  free,
  health as hs,
  infraHref,
  memberIds,
  destinationState,
} from '../../panel-operations/infra.tsx';
import { focusOnMount } from '../../../shared/useDialog.ts';
import { MODES } from './BundleParts.tsx';
import { SalesPath } from './SalesPath.tsx';
import type { CallFn, Json, Rec, Toast } from '../../../shared/types.ts';
import { BundlePackages } from './BundlePackages';
import { ResellerPrices } from './ResellerPrices';

const EMPTY = {
  name: '',
  selection_mode: 'automatic',
  balancing: 'round_robin',
  naming_mode: 'automatic',
  kind_label: '',
  sales_limit: '',
  is_enabled: true,
  reseller_enabled: true,
  destination_ids: [],
  destination_labels: {},
};
const fromGroup = (g: Json) => ({
  name: g.name,
  selection_mode: g.selection_mode,
  balancing: g.balancing || 'round_robin',
  naming_mode: g.naming_mode,
  kind_label: g.kind_label || '',
  sales_limit: g.sales_limit ? String(g.sales_limit) : '',
  is_enabled: g.is_enabled,
  reseller_enabled: g.reseller_enabled,
  destination_ids: memberIds(g),
  destination_labels: Object.fromEntries((g.destinations || []).map((m: Json) => [m.destination_id, m.label || ''])),
});

export function GroupDrawer({
  group,
  panels,
  destinations,
  products,
  hasResellers,
  resellerStores,
  call,
  toast,
  onChanged,
  onClose,
  onSubmit,
  onDelete,
}: {
  group?: Json;
  panels?: Json;
  destinations?: Json;
  products?: Json;
  hasResellers?: Json;
  resellerStores?: Json;
  call: CallFn;
  toast: Toast;
  onChanged?: Json;
  onClose?: Json;
  onSubmit?: Json;
  onDelete?: Json;
}) {
  const edit = !!group;
  const [f, setF] = useState(() => (group ? fromGroup(group) : EMPTY));
  const base = useRef(JSON.stringify(f));
  const [tried, setTried] = useState(false),
    [busy, setBusy] = useState(false),
    [srv, setSrv] = useState(''),
    [pq, setPq] = useState('');
  const [adv, setAdv] = useState(
    () => !!group && (group.naming_mode !== 'automatic' || !!group.sales_limit || !!group.kind_label),
  );
  const set = (k: Json) => (v: Json) => {
    setSrv('');
    setF((x) => ({ ...x, [k]: v }));
  };
  const dirty = JSON.stringify(f) !== base.current;
  const panelById = useMemo(() => Object.fromEntries(panels.map((p: Json) => [p.id, p])), [panels]);
  const byId = useMemo(() => Object.fromEntries(destinations.map((d: Json) => [d.id, d])), [destinations]);
  const stateOf = (d: Json) => destinationState(d, panelById[d.panel_id]);
  const err: Rec = {};
  if (f.name.trim().length < 2) err.name = 'نام بسته حداقل ۲ نویسه باشد';
  if (f.selection_mode === 'manual' && !f.destination_ids.length)
    err.destinations = 'بسته دستی باید حداقل یک مقصد داشته باشد';
  if (f.sales_limit !== '' && Number(f.sales_limit) < 1) err.limit = 'سقف باید عدد مثبت باشد یا خالی بماند';
  const toggleD = (id: Json) =>
    set('destination_ids')(
      f.destination_ids.includes(id) ? f.destination_ids.filter((x: Json) => x !== id) : [...f.destination_ids, id],
    );
  const setLabel = (id: Json, v: Json) => set('destination_labels')({ ...f.destination_labels, [id]: v });
  const move = (i: Json, d: Json) => {
    const a = [...f.destination_ids];
    const j = i + d;
    if (j < 0 || j >= a.length) return;
    [a[i], a[j]] = [a[j], a[i]];
    set('destination_ids')(a);
  };
  const needle = pq.trim().toLowerCase();
  const avail = destinations.filter(
    (d: Json) =>
      !f.destination_ids.includes(d.id) &&
      `${d.name} ${d.panel_name || ''} ${d.location || ''}`.toLowerCase().includes(needle),
  );
  // Everything the search shows that can sell now: a panel of dozens of groups is added in one step.
  const addable = avail.filter((d: Json) => stateOf(d).ok);
  const addAll = () => set('destination_ids')([...f.destination_ids, ...addable.map((d: Json) => d.id)]);
  // Fewest-in-service compares like with like only when every destination counts the same accounts: a panel group
  // counts all its users, any other target only the accounts Melorin sold there.
  const mixedCounts =
    f.selection_mode === 'automatic' &&
    f.balancing === 'least_active' &&
    new Set(f.destination_ids.map((id: Json) => byId[id]?.capacity_info?.source).filter(Boolean)).size > 1;
  // The number «کمترین اکانت فعال» compares, shown only while that method is chosen.
  const live = (d: Json) => {
    if (f.selection_mode !== 'automatic' || f.balancing !== 'least_active') return '';
    const n = d.capacity_info?.live_accounts;
    return n == null ? ' · فعال: نامعلوم' : ` · ${num(n)} فعال`;
  };
  const submit = async () => {
    setTried(true);
    if (Object.keys(err).length) return;
    setBusy(true);
    const msg = await onSubmit(
      { ...f, name: f.name.trim(), sales_limit: f.sales_limit === '' ? null : Number(f.sales_limit) },
      group,
    );
    setBusy(false);
    if (msg) setSrv(msg);
  };
  const notReady = f.destination_ids.filter((id: Json) => byId[id] && !stateOf(byId[id]).ok);
  return (
    <Drawer
      help={{ slug: 'bundles', anchor: 'bundle-drawer' }}
      title={edit ? `ویرایش «${group.name}»` : 'افزودن بسته فروش VPN'}
      subtitle={edit ? `${num(group.sold_count || 0)} فروش ثبت‌شده` : 'نام، مقصدها و قیمت پکیج‌ها'}
      icon={
        <span className="grid h-11 w-11 shrink-0 place-items-center rounded-xl" style={tint('in')}>
          <Layers size={20} />
        </span>
      }
      dirty={dirty}
      busy={busy}
      onClose={onClose}
      error={srv}
      footer={
        <button className="btn !py-2 !text-sm" disabled={busy} onClick={submit}>
          {busy ? 'در حال ذخیره…' : edit ? 'ذخیره تغییرات' : 'ساخت بسته'}
        </button>
      }
      danger={edit && <DeleteButton label="حذف بسته" busy={busy} onClick={() => onDelete(group)} />}
    >
      <Section title="اطلاعات">
        <Field label="نام بسته" error={tried && err.name}>
          <input
            ref={focusOnMount}
            className="inp"
            maxLength={120}
            value={f.name}
            placeholder="مثلاً: آلمان - پرسرعت"
            onChange={(e) => set('name')(e.target.value)}
          />
        </Field>
        <Toggle
          checked={f.is_enabled}
          onChange={set('is_enabled')}
          label="فعال در فروشگاه اصلی"
          hint={
            hasResellers
              ? 'با غیرفعال‌کردن، برای نمایندگان هم نمایش داده نمی‌شود.'
              : 'بسته غیرفعال برای فروش جدید استفاده نمی‌شود.'
          }
        />
        {hasResellers && (
          <div className={f.is_enabled ? '' : 'pointer-events-none opacity-50'}>
            <Toggle
              checked={f.is_enabled && f.reseller_enabled}
              onChange={set('reseller_enabled')}
              label="فعال برای نمایندگان"
              hint={
                f.is_enabled
                  ? 'خاموش = فقط فروشگاه اصلی از این بسته می‌فروشد.'
                  : 'ابتدا بسته را در فروشگاه اصلی فعال کنید.'
              }
            />
          </div>
        )}
      </Section>

      <Section
        title="مقصدهای بسته"
        hint={
          f.selection_mode === 'manual'
            ? 'ترتیب فهرست = ترتیب نمایش برای مشتری؛ نام نمایشی را شما می‌دهید و نام داخلی مقصد و پنل به مشتری نشان داده نمی‌شود.'
            : 'هر فروش جدید با «روش توزیع» روی یکی از مقصدهای آماده ساخته می‌شود. ظرفیت هر مقصد بین همه بسته‌ها مشترک است.'
        }
      >
        <Segmented
          label="نحوه‌ی انتخاب مقصد"
          value={f.selection_mode}
          onChange={set('selection_mode')}
          options={Object.entries(MODES).map(([k, [t]]) => [k, t])}
        />
        <p className="text-[11px] leading-5 text-[var(--mu)]">{(MODES as Rec)[f.selection_mode][1]}</p>
        {f.selection_mode === 'automatic' && (
          <>
            <Segmented
              label="روش توزیع"
              value={f.balancing}
              onChange={set('balancing')}
              options={Object.entries(BALANCING).map(([k, [t]]) => [k, t])}
            />
            <p className="text-[11px] leading-5 text-[var(--mu)]">{BALANCING[f.balancing][1]}</p>
            {mixedCounts && (
              <Warn>
                بعضی مقصدهای این بسته همه‌ی کاربران پنل را می‌شمارند و بعضی فقط اکانت‌های ملورین را؛ دسته‌ی دوم خالی‌تر
                دیده می‌شود و فروش بیشتری می‌گیرد. برای مقایسه‌ی درست، مقصدهای یک‌جنس را در یک بسته بگذارید.
              </Warn>
            )}
          </>
        )}
        {f.destination_ids.length > 0 && (
          <div className="flex items-center justify-between text-xs text-[var(--mu)]">
            <span>{num(f.destination_ids.length)} مقصد در بسته</span>
            <button type="button" className="btn btn-g !py-1 !text-xs" onClick={() => set('destination_ids')([])}>
              برداشتن همه
            </button>
          </div>
        )}
        {f.destination_ids.length > 0 && (
          <ol className="max-h-80 space-y-1.5 overflow-y-auto">
            {f.destination_ids.map((id: Json, i: Json) => {
              const d = byId[id];
              const st = d ? stateOf(d) : null;
              return (
                <li
                  key={id}
                  className="flex items-center gap-2 rounded-xl border border-[var(--ln)] bg-[var(--sf2)] px-3 py-2"
                >
                  <span className="grid h-6 w-6 shrink-0 place-items-center rounded-md bg-[var(--mb)] text-[11px] font-extrabold">
                    {num(i + 1)}
                  </span>
                  <Dot s={hs(d && panelById[d.panel_id])} />
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-sm font-bold">{d?.name || 'مقصد حذف‌شده'}</div>
                    {d && (
                      <div className="text-[11px] text-[var(--mu)]">
                        {d.panel_name} · {num(free(d))} آزاد{live(d)} ·{' '}
                        <span className={st?.ok ? '' : 'text-[var(--wn)]'}>{st?.label}</span>
                      </div>
                    )}
                  </div>
                  {f.selection_mode === 'manual' && (
                    <input
                      aria-label="نام نمایشی برای مشتری"
                      className="inp !w-36 !py-1 !text-xs"
                      maxLength={80}
                      placeholder="نام نمایشی (مثلاً آلمان)"
                      value={(f.destination_labels as Rec)[id] || ''}
                      onChange={(e) => setLabel(id, e.target.value)}
                    />
                  )}
                  <button
                    type="button"
                    className="btn btn-g !px-1.5"
                    aria-label="بالاتر"
                    disabled={i === 0}
                    onClick={() => move(i, -1)}
                  >
                    <ArrowUp size={13} />
                  </button>
                  <button
                    type="button"
                    className="btn btn-g !px-1.5"
                    aria-label="پایین‌تر"
                    disabled={i === f.destination_ids.length - 1}
                    onClick={() => move(i, 1)}
                  >
                    <ArrowDown size={13} />
                  </button>
                  <button
                    type="button"
                    className="btn btn-g btn-d !px-1.5"
                    aria-label="حذف از بسته"
                    onClick={() => toggleD(id)}
                  >
                    <X size={13} />
                  </button>
                </li>
              );
            })}
          </ol>
        )}
        {tried && err.destinations && <p className="text-[11px] text-[var(--bd)]">{err.destinations}</p>}
        <div>
          <label className="relative block">
            <Search
              size={15}
              className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 text-[var(--mu)]"
            />
            <input
              aria-label="جستجوی مقصد"
              className="inp !pr-9"
              placeholder="افزودن مقصد… (نام مقصد یا پنل)"
              value={pq}
              onChange={(e) => setPq(e.target.value)}
            />
          </label>
          {addable.length > 1 && (
            <button type="button" className="btn btn-g mt-2 !py-1 !text-xs" onClick={addAll}>
              <Plus size={13} /> افزودن همهٔ {num(addable.length)} مقصد آماده
            </button>
          )}
          <div className="mt-2 max-h-48 space-y-1 overflow-y-auto">
            {!destinations.length ? (
              <p className="p-4 text-center text-xs text-[var(--mu)]">
                هنوز مقصدی ثبت نشده؛ ابتدا در «پنل‌ها» مقصدهای فروش را از گروه‌های پنل بسازید.
              </p>
            ) : !avail.length ? (
              <p className="p-3 text-center text-xs text-[var(--mu)]">
                {pq ? 'مقصدی پیدا نشد' : 'همه‌ی مقصدها به بسته اضافه شده‌اند'}
              </p>
            ) : (
              avail.map((d: Json) => (
                <button
                  key={d.id}
                  type="button"
                  onClick={() => toggleD(d.id)}
                  className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-right text-sm transition hover:bg-[var(--mb)]"
                >
                  <Dot s={hs(panelById[d.panel_id])} />
                  <span className="min-w-0 flex-1 truncate font-bold">{d.name}</span>
                  <span className="text-[11px] text-[var(--mu)]">
                    {stateOf(d).ok ? `${num(free(d))} آزاد${live(d)}` : stateOf(d).label}
                  </span>
                  <Plus size={14} className="text-[var(--ac)]" />
                </button>
              ))
            )}
          </div>
        </div>
        {notReady.length > 0 && (
          <Warn>
            {num(notReady.length)} مقصد این بسته فعلاً آماده فروش نیست و تا رفع مشکل، اکانتی روی آن‌ها ساخته نمی‌شود.{' '}
            <a className="underline" href={infraHref('panels')}>
              بررسی مقصدها
            </a>
          </Warn>
        )}
        {edit && (
          <p className="text-[11px] leading-5 text-[var(--mu)]">
            حذف یا تغییر ترتیب مقصدها، آمار فروش مقصدهای باقی‌مانده را حفظ می‌کند.
          </p>
        )}
      </Section>

      <SalesPath
        balancing={f.balancing}
        selectionMode={f.selection_mode}
        namingMode={f.naming_mode}
        enabled={f.is_enabled}
        destinationIds={f.destination_ids}
        labels={f.destination_labels as Record<string, string>}
        members={group?.destinations}
        soldOut={f.sales_limit !== '' && (group?.sold_count || 0) >= Number(f.sales_limit)}
        isReady={(id) => !!byId[id] && stateOf(byId[id]).ok}
      />

      {edit ? (
        <BundlePackages
          group={group}
          products={products}
          hasResellers={hasResellers}
          call={call}
          toast={toast}
          onChanged={onChanged}
        />
      ) : (
        <p className="rounded-xl bg-[var(--sf2)] px-4 py-3 text-xs leading-6 text-[var(--mu)]">
          همه‌ی پکیج‌ها به‌صورت پیش‌فرض در بسته‌ی جدید فعال‌اند؛ بعد از ساخت، قیمت هر پکیج را همین‌جا تنظیم کنید.
        </p>
      )}

      {edit && resellerStores.length > 0 && <ResellerPrices group={group} stores={resellerStores} call={call} />}

      <section>
        <button
          type="button"
          className="flex items-center gap-1.5 text-xs font-bold text-[var(--mu)]"
          aria-expanded={adv}
          onClick={() => setAdv(!adv)}
        >
          <ChevronDown size={14} className={adv ? '' : '-rotate-90'} />
          تنظیمات بیشتر
        </button>
        {adv && (
          <div className="mt-3 space-y-4">
            <Section title="نمایش و سقف">
              <Field label="برچسب بسته" hint="اختیاری. متنی که کنار نام بسته به مشتری نشان داده می‌شود (مثلاً مستقیم).">
                <input
                  className="inp"
                  maxLength={40}
                  value={f.kind_label}
                  placeholder="مثلاً: مستقیم"
                  onChange={(e) => set('kind_label')(e.target.value)}
                />
              </Field>
              <Field
                label="سقف فروش بسته"
                error={tried && err.limit}
                hint="خالی = نامحدود؛ با رسیدن به سقف، فروش از این بسته متوقف می‌شود"
              >
                <NumInput value={f.sales_limit} onChange={set('sales_limit')} placeholder="نامحدود" suffix="اکانت" />
              </Field>
            </Section>
            <Section title="نام کاربری اکانت‌ها">
              <Field
                hint={
                  f.naming_mode === 'custom'
                    ? 'مشتری می‌تواند نام کاربری بدهد (اختیاری، حداقل ۳ نویسه)؛ اگر ندهد خودکار ساخته می‌شود'
                    : 'نام کاربری به‌صورت خودکار ساخته می‌شود'
                }
              >
                <Segmented
                  label="نام‌گذاری"
                  value={f.naming_mode}
                  onChange={set('naming_mode')}
                  options={[
                    ['automatic', 'خودکار'],
                    ['custom', 'دلخواه مشتری'],
                  ]}
                />
              </Field>
            </Section>
          </div>
        )}
      </section>
    </Drawer>
  );
}
