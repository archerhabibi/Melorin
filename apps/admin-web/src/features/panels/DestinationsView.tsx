// The «مقصدهای فروش» tab: every destination of every panel in one list, with what it creates accounts on, how full it
// is and why it takes no new sale. The reason comes from the server (`sale_blocker`), the same rule checkout uses.
import { useState } from 'react';
import { Pencil, Search, ServerCog } from 'lucide-react';
import { Empty, Switch, num, tint } from '../../shared/kit.tsx';
import { describeTarget, storedListing } from './targets.ts';
import { destinationState, used } from '../panel-operations/infra.tsx';
import type { Json } from '../../shared/types.ts';

const VIEWS = [
  ['all', 'همه'],
  ['ready', 'آماده فروش'],
  ['blocked', 'غیرقابل فروش'],
] as const;

/** «۱۲ از ۵۰۰»; a count the panel has not reported is said to be unknown, never shown as free room. */
function fill(d: Json) {
  const info = d.capacity_info || {};
  if (info.usage_unknown) return `نامعلوم از ${num(d.capacity)}`;
  const reserved = info.reserved ? ` (${num(info.reserved)} رزرو در انتظار ساخت)` : '';
  // What «کمترین اکانت فعال» compares; absent until the panel has been asked.
  const live = info.live_accounts == null ? '' : ` · ${num(info.live_accounts)} فعال`;
  return `${num(used(d))} از ${num(d.capacity)}${reserved}${live}`;
}

export function DestinationsView({
  rows,
  panelById,
  bundlesOf,
  busy,
  onEdit,
  onToggle,
  onPanels,
}: {
  rows: Json[];
  panelById: Map<Json, Json>;
  bundlesOf: Map<Json, Json[]>;
  busy: Set<Json>;
  onEdit: (d: Json) => void;
  onToggle: (d: Json, next: boolean) => void;
  onPanels: () => void;
}) {
  const [q, setQ] = useState('');
  const [view, setView] = useState<string>('all');
  const term = q.trim().toLowerCase();
  const all = rows.map((d) => {
    const panel = panelById.get(d.panel_id);
    const target = describeTarget(d.effective_target || d.target, storedListing(d.destination_health), 3);
    return { d, panel, target, state: destinationState(d, panel) };
  });
  const shown = all.filter(
    (r) =>
      (view === 'all' || (view === 'ready') === r.state.ok) &&
      (!term || [r.d.name, r.panel?.name, r.d.location, r.target].join(' ').toLowerCase().includes(term)),
  );
  if (!rows.length)
    return (
      <Empty
        Icon={ServerCog}
        title="هنوز مقصد فروشی ثبت نشده"
        text="در «پنل‌های متصل»، گروه‌ها یا اینباندهای قابل فروش هر پنل را به‌عنوان مقصد ثبت کنید."
      >
        <button className="btn" onClick={onPanels}>
          رفتن به پنل‌های متصل
        </button>
      </Empty>
    );
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-[12rem] flex-1">
          <Search
            size={14}
            className="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-[var(--mu)]"
          />
          <input
            type="search"
            className="inp h-10 !pr-9"
            aria-label="جستجوی مقصد"
            placeholder="نام مقصد، پنل، گروه یا موقعیت…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </div>
        <span role="group" aria-label="وضعیت فروش" className="flex flex-wrap gap-1">
          {VIEWS.map(([id, label]) => (
            <button
              key={id}
              type="button"
              aria-pressed={view === id}
              className={`btn btn-g ${view === id ? '!border-[var(--ac)] !bg-[var(--acb)]' : ''}`}
              onClick={() => setView(id)}
            >
              {label} ({num(id === 'all' ? all.length : all.filter((r) => (id === 'ready') === r.state.ok).length)})
            </button>
          ))}
        </span>
      </div>
      <ul aria-label="مقصدهای فروش" className="card divide-y divide-[var(--ln)] overflow-hidden">
        {shown.map(({ d, panel, target, state }) => (
          <li
            key={d.id}
            className="grid gap-2 px-4 py-3 md:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_auto] md:items-center"
          >
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <b className="truncate" title={d.name}>
                  {d.name}
                </b>
                <span className="badge" style={tint(state.tone)}>
                  {state.label}
                </span>
              </div>
              <p className="mt-1 text-[11px] text-[var(--mu)]">
                {panel?.name || d.panel_name} · {target}
              </p>
            </div>
            <p className="text-[11px] text-[var(--mu)]">
              ظرفیت مصرف‌شده: <b className="text-[var(--tx)]">{fill(d)}</b>
              <br />
              {bundlesOf.get(d.id)?.length
                ? `در بسته‌ها: ${bundlesOf
                    .get(d.id)!
                    .map((g: Json) => g.name)
                    .join('، ')}`
                : 'در هیچ بسته‌ای نیست'}
            </p>
            <div className="flex items-center justify-end gap-2">
              <Switch
                checked={d.is_enabled}
                disabled={busy.has(d.id)}
                onChange={(v: boolean) => onToggle(d, v)}
                label={`${d.is_enabled ? 'غیرفعال‌سازی' : 'فعال‌سازی'} ${d.name}`}
              />
              <button className="btn btn-g" onClick={() => onEdit(d)}>
                <Pencil size={13} />
                ویرایش
              </button>
            </div>
          </li>
        ))}
        {!shown.length && <li className="p-6 text-center text-xs text-[var(--mu)]">مقصدی با این فیلتر پیدا نشد.</li>}
      </ul>
    </div>
  );
}
