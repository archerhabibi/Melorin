// Choosing a PasarGuard group or user template by name. Presentation only: the panel form feeds it from
// targets-preview, the server form and the wizard from /panels/{id}/targets, so all of them look and behave the same.
import { useId, useRef, useState } from 'react';
import { AlertTriangle, ChevronDown, Search, X } from 'lucide-react';
import { num } from '../../shared/kit.tsx';
import { toEn } from '../../shared/kitFormat.ts';

export type UsedBy = { id: string; name: string }[];
export type GroupItem = {
  id: number;
  name: string;
  disabled?: boolean | null;
  total_users?: number | null;
  inbound_tags?: string[] | null;
  host_ids?: number[] | null;
  used_by?: UsedBy;
  legacy_of?: UsedBy;
  health?: { status?: string; reasons?: string[] } | null;
};
export type TemplateItem = {
  id: number;
  name: string;
  disabled?: boolean;
  group_ids?: number[];
  used_by?: UsedBy;
  legacy_of?: UsedBy;
};

const HEALTH: Record<string, [string, string]> = {
  degraded: ['مختل', 'b-wn'],
  blocked: ['مسدود', 'b-bd'],
};

export const Notice = ({ children }: { children: React.ReactNode }) => (
  <div className="flex items-start gap-2 rounded-lg bg-[var(--wnb)] p-3 text-xs leading-6 text-[var(--wn)]">
    <AlertTriangle size={15} className="mt-1 shrink-0" />
    <div className="min-w-0 flex-1">{children}</div>
  </div>
);

const Empty = ({ children }: { children: React.ReactNode }) => (
  <p className="rounded-xl border border-dashed border-[var(--ln)] p-4 text-center text-xs leading-6 text-[var(--mu)]">
    {children}
  </p>
);

const Tag = ({ children }: { children: React.ReactNode }) => (
  <bdi
    dir="ltr"
    className="max-w-full rounded-md bg-[var(--mb)] px-1.5 py-0.5 text-[10px] font-semibold [overflow-wrap:anywhere]"
  >
    {children}
  </bdi>
);

const usedText = (used: UsedBy, as = 'در مقصد') =>
  `${as} «${used[0].name}»${used.length > 1 ? ` و ${num(used.length - 1)} مورد دیگر` : ''}`;

/** The destination that owns a row, and old (never sold) destinations that only cover it. */
function Usage({ item }: { item: GroupItem | TemplateItem }) {
  const lines = [
    item.used_by?.length ? usedText(item.used_by) : '',
    item.legacy_of?.length ? usedText(item.legacy_of, 'زیر پوشش مقصد قدیمیِ فروخته‌نشدنی') : '',
  ].filter(Boolean);
  return lines.map((line) => (
    <span key={line} className="mt-1 block text-[11px] text-[var(--mu)]">
      {line}
    </span>
  ));
}

/** The inbounds a new account would actually get: the union over the chosen, enabled groups. */
export function reachedInbounds(groups: GroupItem[], ids: number[]) {
  const tags = groups.filter((g) => ids.includes(g.id) && !g.disabled).flatMap((g) => g.inbound_tags || []);
  return [...new Set(tags)].sort();
}

// A panel may have dozens of groups: cards flow into as many columns as fit, one on a phone.
const scrollClass = 'max-h-[min(30rem,60dvh)] overflow-y-auto rounded-xl border border-[var(--ln)] p-1.5';
const listClass = `grid grid-cols-[repeat(auto-fill,minmax(min(16rem,100%),1fr))] content-start gap-1.5 ${scrollClass}`;
// Compact tiles: the width comes from the names, and the list grows with the form instead of scrolling inside it.
const tilesClass = 'grid grid-cols-[repeat(auto-fill,minmax(min(var(--tile),100%),1fr))] content-start gap-1.5';
const rowClass = (on: boolean) =>
  `flex h-full cursor-pointer items-start gap-3 rounded-lg border px-3 py-2.5 transition has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-[var(--ac)] ${on ? 'border-[var(--ac)] bg-[var(--acb)]' : 'border-[var(--ln)] hover:bg-[var(--sf2)]'}`;

// «VIP2» before «VIP10»: the panel returns groups in creation order, which is no help when looking for one.
const collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });
const byName = <T extends { id: number; name: string }>(items: T[]) =>
  [...items].sort((a, b) => collator.compare(a.name, b.name) || a.id - b.id);

// A handful of groups read well as cards. From here on the admin is looking for names, and they should all fit.
const COMPACT_FROM = 9;
const CHIPS = 8; // chosen names shown before «و N مورد دیگر»
// Beyond this even the compact tiles would push the rest of the form too far down, so the list scrolls by itself.
const CAP_FROM = 97;
const VIEWS = [
  ['compact', 'فشرده'],
  ['detail', 'جزئیات'],
] as const;
type View = (typeof VIEWS)[number][0];
const VIEW_KEY = 'melorin:group-view';
const savedView = () => {
  try {
    const v = localStorage.getItem(VIEW_KEY);
    return VIEWS.find(([id]) => id === v)?.[0];
  } catch {
    return undefined; // storage may be blocked; the default view still works
  }
};
const saveView = (v: View) => {
  try {
    localStorage.setItem(VIEW_KEY, v);
  } catch {
    // only a convenience: the choice then lasts as long as the form
  }
};

/** A row is a label around its checkbox: with Shift, a click anywhere on it takes a range. */
const rangeClick = (onToggle: (range: boolean) => void) => ({
  onMouseDown: (e: React.MouseEvent) => e.shiftKey && e.preventDefault(), // picking a range must not select text
  onClick: (e: React.MouseEvent) => {
    // Not every browser passes a Shift-click on a label on to its checkbox.
    if (!e.shiftKey || (e.target as HTMLElement).tagName === 'INPUT') return;
    e.preventDefault();
    onToggle(true);
  },
});

/** The compact row: name first, #id under it, and only what needs attention next to the id. */
function GroupTile({
  group,
  on,
  single,
  onToggle,
}: {
  group: GroupItem;
  on: boolean;
  single?: boolean;
  onToggle: (range: boolean) => void;
}) {
  const health = group.disabled ? undefined : HEALTH[group.health?.status || ''];
  const used = !!group.used_by?.length;
  const note = group.disabled
    ? ['غیرفعال', 'font-bold text-[var(--wn)]']
    : health
      ? [health[0], 'font-bold text-[var(--wn)]']
      : used
        ? ['دارای مقصد', '']
        : null;
  // Everything the card would say, for a pointer; touch screens switch to «جزئیات» instead.
  const details = [
    group.name,
    group.inbound_tags?.join(', '),
    group.host_ids?.length ? `${num(group.host_ids.length)} هاست` : '',
    group.total_users != null ? `${num(group.total_users)} کاربر` : '',
    group.used_by?.length ? usedText(group.used_by) : '',
    group.legacy_of?.length ? usedText(group.legacy_of, 'زیر پوشش مقصد قدیمیِ فروخته‌نشدنی') : '',
  ]
    .filter(Boolean)
    .join('\n');
  return (
    <li className="min-w-0">
      <label className={`${rowClass(on)} !items-center !gap-2 !px-2 !py-1.5`} title={details} {...rangeClick(onToggle)}>
        <input
          type={single ? 'radio' : 'checkbox'}
          className="h-4 w-4 shrink-0 accent-[var(--ac)]"
          checked={on}
          onChange={(e) => onToggle(!!(e.nativeEvent as MouseEvent).shiftKey)}
        />
        <span className="min-w-0 flex-1">
          <bdi className="block truncate text-[13px] leading-5 font-extrabold text-[var(--tx)]">{group.name}</bdi>
          <span className="flex min-w-0 items-center gap-1.5 text-[10px] leading-4 text-[var(--mu)]">
            <bdi dir="ltr">#{group.id}</bdi>
            {note && <span className={`truncate ${note[1]}`}>{note[0]}</span>}
          </span>
        </span>
      </label>
    </li>
  );
}

/** Name, #id and state of one row; the same for groups and templates. */
function Title({ item }: { item: GroupItem | TemplateItem }) {
  const health = !item.disabled && 'health' in item ? HEALTH[item.health?.status || ''] : undefined;
  return (
    <span className="flex min-w-0 flex-wrap items-center gap-2">
      <bdi className="min-w-0 max-w-full text-sm font-extrabold [overflow-wrap:anywhere] text-[var(--tx)]">
        {item.name}
      </bdi>
      <bdi dir="ltr" className="text-[11px] text-[var(--mu)]">
        #{item.id}
      </bdi>
      {item.disabled && <span className="badge b-wn">غیرفعال در پنل</span>}
      {health && <span className={`badge ${health[1]}`}>{health[0]}</span>}
    </span>
  );
}

function GroupRow({
  group,
  on,
  match,
  single,
  onToggle,
}: {
  group: GroupItem;
  on: boolean;
  match: string;
  single?: boolean;
  onToggle: (range: boolean) => void;
}) {
  // While searching, the inbound that matched comes first, so it never hides behind «و N مورد دیگر».
  const hit = (t: string) => Number(!!match && t.toLowerCase().includes(match));
  const tags = group.inbound_tags && [...group.inbound_tags].sort((a, b) => hit(b) - hit(a));
  const hosts = group.host_ids?.length || 0;
  const reason = !group.disabled && HEALTH[group.health?.status || ''] ? group.health?.reasons?.[0] : undefined;
  return (
    <li>
      <label className={rowClass(on)} {...rangeClick(onToggle)}>
        <input
          type={single ? 'radio' : 'checkbox'}
          className="mt-1 h-4 w-4 shrink-0 accent-[var(--ac)]"
          checked={on}
          onChange={(e) => onToggle(!!(e.nativeEvent as MouseEvent).shiftKey)}
        />
        <span className="min-w-0 flex-1">
          <Title item={group} />
          {(tags || hosts > 0) && (
            <span className="mt-1.5 flex flex-wrap items-center gap-1 text-[var(--mu)]">
              {hosts > 0 && <span className="text-[10px] font-bold">{num(hosts)} هاست</span>}
              {tags?.slice(0, 4).map((t) => (
                <Tag key={t}>{t}</Tag>
              ))}
              {tags && tags.length > 4 && <span className="text-[10px]">و {num(tags.length - 4)} مورد دیگر</span>}
              {tags && !tags.length && !hosts && <span className="text-[10px]">بدون inbound</span>}
            </span>
          )}
          {reason && <span className="mt-1 block text-[11px] leading-5 text-[var(--wn)]">{reason}</span>}
          <Usage item={group} />
        </span>
        {group.total_users != null && (
          <span className="shrink-0 text-[11px] text-[var(--mu)]">{num(group.total_users)} کاربر</span>
        )}
      </label>
    </li>
  );
}

/**
 * Choose groups by name. `values` are group ids; ids the panel does not list are reported, never dropped silently.
 * `reach` adds the inbounds the chosen set gives together (wrong where every group becomes its own destination).
 * `single` picks exactly one group (a destination is one panel object).
 */
export function GroupList({
  groups,
  detailsAvailable = true,
  values,
  onChange,
  reach = true,
  single = false,
  selectAll = 'انتخاب همه',
  eligible = (g: GroupItem) => !g.disabled,
}: {
  groups: GroupItem[];
  detailsAvailable?: boolean;
  values: number[];
  onChange: (ids: number[]) => void;
  reach?: boolean;
  single?: boolean;
  selectAll?: string;
  eligible?: (g: GroupItem) => boolean;
}) {
  const [query, setQuery] = useState('');
  const [allChips, setAllChips] = useState(false);
  // «Only the chosen ones»: what was ticked when it was turned on, so unticking a row does not make it vanish.
  const [kept, setKept] = useState<number[] | null>(null);
  const [wanted, setInbound] = useState(''); // the inbound filter
  const anchor = useRef<number | null>(null); // the row clicked last: where a Shift range starts
  const [picked, setPicked] = useState(savedView);
  const view = picked || (groups.length >= COMPACT_FROM ? 'compact' : 'detail');
  const compact = view === 'compact';
  const capped = !compact || groups.length >= CAP_FROM;
  // The tile is as wide as the longest name needs: «VIP12» gives three columns even on a phone.
  const tile = Math.min(18, Math.max(6, Math.max(0, ...groups.map((g) => g.name.length)) * 0.62 + 2.75));
  // A Persian keyboard types Persian digits; ids and ports are Latin.
  const q = toEn(query).trim().toLowerCase().replace(/^#/, '');
  const byInbound = q.length >= 3 ? q : ''; // one or two characters would match nearly every inbound
  const sorted = byName(groups);
  const matches = (g: GroupItem) =>
    toEn(g.name).toLowerCase().includes(q) ||
    String(g.id) === q ||
    (!!byInbound && !!g.inbound_tags?.some((t) => t.toLowerCase().includes(byInbound)));
  const chosen = sorted.filter((g) => values.includes(g.id));
  // How many groups each inbound has, so one inbound's groups can be listed (and taken) at once.
  const counts = new Map<string, number>();
  for (const g of groups) for (const t of new Set(g.inbound_tags || [])) counts.set(t, (counts.get(t) || 0) + 1);
  const options = [...counts.keys()].sort(collator.compare);
  const inbound = counts.has(wanted) ? wanted : ''; // a fresh reading of the panel may no longer have it
  const pool = sorted.filter(
    (g) => (!kept || kept.includes(g.id) || values.includes(g.id)) && (!inbound || g.inbound_tags?.includes(inbound)),
  );
  const shown = q ? pool.filter(matches) : pool;
  // While the list shows only a part, the bulk buttons act on that part and say how many rows they mean.
  const narrowed = !!q || !!kept || !!inbound;
  const missing = values.filter((id) => !groups.some((g) => g.id === id));
  const off = chosen.filter((g) => g.disabled);
  const inbounds = reachedInbounds(groups, values);
  // Some panels build a group from single hosts; then the hosts, not whole inbounds, are what an account gets.
  const active = chosen.filter((g) => !g.disabled);
  const hosts = new Set(active.flatMap((g) => g.host_ids || [])).size;
  const onlyHosts = active.length > 0 && active.every((g) => g.host_ids?.length);
  const toAdd = shown.filter((g) => eligible(g) && !values.includes(g.id)).map((g) => g.id);
  const toRemove = narrowed ? shown.filter((g) => values.includes(g.id)).map((g) => g.id) : values;
  // A click flips one row. With Shift, every row from the previous click to this one takes the same state.
  const toggle = (id: number, range: boolean) => {
    if (single) {
      onChange([id]);
      return;
    }
    const on = !values.includes(id);
    const from = range ? shown.findIndex((g) => g.id === anchor.current) : -1;
    const to = shown.findIndex((g) => g.id === id);
    anchor.current = id;
    const span = from < 0 ? [] : shown.slice(Math.min(from, to), Math.max(from, to) + 1);
    // Adding a range skips what «select all» skips; the row actually clicked always counts.
    const ids = span.filter((g) => g.id !== id && (!on || eligible(g))).map((g) => g.id);
    ids.push(id);
    onChange(on ? [...values, ...ids.filter((x) => !values.includes(x))] : values.filter((x) => !ids.includes(x)));
  };
  const without = (ids: number[]) => onChange(values.filter((x) => !ids.includes(x)));
  const clear = () => {
    without(toRemove);
    if (!q && !inbound) setKept(null); // nothing is left to show in «only the chosen ones»
  };

  if (!groups.length && !missing.length)
    return <Empty>این پنل هنوز گروهی ندارد. در پاسارگارد از بخش Groups یک گروه بسازید و دوباره دریافت کنید.</Empty>;
  return (
    <div className="space-y-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <div
          className={`relative sm:min-w-[10rem] sm:flex-1 sm:basis-0 ${options.length > 1 ? 'basis-full' : 'flex-1 basis-0'}`}
        >
          <Search
            size={14}
            className="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-[var(--mu)]"
          />
          <input
            type="search"
            className="inp h-10 !pr-9"
            aria-label="جست‌وجوی گروه"
            placeholder="نام، شناسه یا inbound"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              // The first Escape only clears the search: the drawer behind must not ask to be closed.
              if (e.key !== 'Escape' || !query) return;
              e.preventDefault();
              e.stopPropagation();
              setQuery('');
            }}
          />
        </div>
        {options.length > 1 && (
          <select
            className="inp h-10 !py-0 min-w-0 flex-1 basis-0 sm:!w-auto sm:max-w-[40%] sm:flex-none sm:basis-auto"
            aria-label="فیلتر بر اساس inbound"
            value={inbound}
            onChange={(e) => setInbound(e.target.value)}
          >
            <option value="">همه‌ی inboundها</option>
            {options.map((t) => (
              <option key={t} value={t}>
                {`\u2068${t}\u2069 — ${num(counts.get(t))} گروه`}
              </option>
            ))}
          </select>
        )}
        {groups.length > 2 && (
          <span
            role="group"
            aria-label="نمای فهرست"
            className="ms-auto inline-flex h-10 overflow-hidden rounded-lg border border-[var(--ln)]"
          >
            {VIEWS.map(([id, label]) => (
              <button
                key={id}
                type="button"
                className={`px-2.5 text-[11px] font-bold ${view === id ? 'bg-[var(--acb)] text-[var(--tx)]' : 'text-[var(--mu)] hover:bg-[var(--sf2)]'}`}
                aria-pressed={view === id}
                onClick={() => {
                  setPicked(id);
                  saveView(id);
                }}
              >
                {label}
              </button>
            ))}
          </span>
        )}
      </div>
      <div className="space-y-2.5">
        <div
          className={`flex flex-wrap items-center gap-2 ${capped ? '' : 'sticky -top-4 z-10 -my-1 bg-[var(--sf)] py-2 sm:-top-5'}`}
        >
          <span role="status" className="text-xs font-bold">
            {num(values.length - missing.length)} از {num(groups.length)} انتخاب شده
          </span>
          <button
            type="button"
            className={`btn btn-g !py-1 !text-[11px] [@media(pointer:coarse)]:!min-h-9 ${kept ? '!border-[var(--ac)] !bg-[var(--acb)]' : ''}`}
            aria-pressed={!!kept}
            disabled={!kept && !chosen.length}
            onClick={() => setKept(kept ? null : values)}
          >
            فقط انتخاب‌شده‌ها
          </button>
          {!single && (
            <span className="ms-auto flex flex-wrap gap-2">
              <button
                type="button"
                className="btn btn-g"
                disabled={!toAdd.length}
                onClick={() => onChange([...values, ...toAdd])}
              >
                {!narrowed ? selectAll : toAdd.length ? `انتخاب ${num(toAdd.length)} نتیجه` : 'انتخاب نتایج'}
              </button>
              <button type="button" className="btn btn-g" disabled={!toRemove.length} onClick={clear}>
                {!narrowed ? 'هیچ‌کدام' : toRemove.length ? `حذف ${num(toRemove.length)} نتیجه` : 'حذف نتایج'}
              </button>
            </span>
          )}
        </div>

        <ul
          aria-label="گروه‌های پنل"
          className={compact ? `${tilesClass} ${capped ? scrollClass : ''}` : listClass}
          style={compact ? ({ '--tile': `${tile}rem` } as React.CSSProperties) : undefined}
        >
          {shown.map((g) =>
            compact ? (
              <GroupTile
                key={g.id}
                group={g}
                on={values.includes(g.id)}
                single={single}
                onToggle={(range) => toggle(g.id, range)}
              />
            ) : (
              <GroupRow
                key={g.id}
                group={g}
                on={values.includes(g.id)}
                match={inbound.toLowerCase() || byInbound}
                single={single}
                onToggle={(range) => toggle(g.id, range)}
              />
            ),
          )}
          {!shown.length && <li className="col-span-full p-4 text-center text-xs text-[var(--mu)]">گروهی پیدا نشد.</li>}
        </ul>
      </div>
      {!single && shown.length > 2 && (
        // A keyboard shortcut: not mentioned on a touch screen.
        <p className="hidden text-[11px] text-[var(--mu)] [@media(pointer:fine)]:block">
          برای انتخاب چند گروه پشت سر هم، روی اولی کلیک کنید و با نگه‌داشتن Shift روی آخری.
        </p>
      )}

      {chosen.length > 0 && (
        <div className="rounded-xl bg-[var(--sf2)] p-3">
          <div className="flex flex-wrap items-center gap-1.5">
            {(allChips ? chosen : chosen.slice(0, CHIPS)).map((g) => (
              <button
                key={g.id}
                type="button"
                className="inline-flex max-w-full min-w-0 items-center gap-1 rounded-full border border-[var(--ac)] px-2.5 py-0.5 text-xs font-bold min-h-7 [@media(pointer:coarse)]:min-h-9"
                aria-label={`حذف گروه ${g.name}`}
                onClick={() => without([g.id])}
              >
                <bdi className="min-w-0 truncate">{g.name}</bdi>
                <X size={12} className="shrink-0" />
              </button>
            ))}
            {chosen.length > CHIPS && (
              <button
                type="button"
                className="px-1.5 py-0.5 text-xs font-bold underline"
                aria-expanded={allChips}
                onClick={() => setAllChips(!allChips)}
              >
                {allChips ? 'نمایش کمتر' : `و ${num(chosen.length - CHIPS)} مورد دیگر`}
              </button>
            )}
          </div>
          {reach && detailsAvailable && (
            <div className="mt-2.5 border-t border-[var(--ln)] pt-2.5 text-[11px] leading-5 text-[var(--mu)]">
              {inbounds.length ? (
                <>
                  <span>
                    {onlyHosts
                      ? `اکانت‌های جدید ${num(hosts)} هاست روی این ${num(inbounds.length)} inbound می‌گیرند:`
                      : `اکانت‌های جدید به این ${num(inbounds.length)} inbound دسترسی می‌گیرند:`}
                  </span>
                  <span className="mt-1.5 flex flex-wrap gap-1">
                    {inbounds.map((t) => (
                      <Tag key={t}>{t}</Tag>
                    ))}
                  </span>
                </>
              ) : hosts ? (
                <span>اکانت‌های جدید به {num(hosts)} هاست انتخاب‌شده‌ی این گروه‌ها دسترسی می‌گیرند.</span>
              ) : (
                <span className="text-[var(--wn)]">
                  این انتخاب هیچ inbound فعالی ندارد؛ اکانت ساخته‌شده سرویسی نمی‌گیرد.
                </span>
              )}
            </div>
          )}
        </div>
      )}

      {missing.length > 0 && (
        <Notice>
          این شناسه‌ها روی پنل پیدا نشدند: <bdi dir="ltr">{missing.map((id) => `#${id}`).join(', ')}</bdi>{' '}
          <button type="button" className="font-bold underline" onClick={() => without(missing)}>
            حذف از انتخاب
          </button>
        </Notice>
      )}
      {off.length > 0 && <Notice>گروه غیرفعال انتخاب شده است؛ تا فعال نشود اکانت از آن سرویس نمی‌گیرد.</Notice>}
      {!detailsAvailable && (
        <p className="text-[11px] leading-5 text-[var(--mu)]">
          نقش این حساب فقط اجازه‌ی دیدن نام گروه‌ها را دارد؛ وضعیت، تعداد کاربر و inboundها نمایش داده نمی‌شود.
        </p>
      )}
    </div>
  );
}

/** Choose a user template by name (several in the wizard, where each one becomes its own destination). */
export function TemplateList({
  templates,
  groups,
  values,
  onChange,
  available = true,
  multiple = false,
}: {
  templates: TemplateItem[];
  groups: GroupItem[];
  values: number[];
  onChange: (ids: number[]) => void;
  available?: boolean;
  multiple?: boolean;
}) {
  const name = useId();
  const names = (ids: number[]) => ids.map((id) => groups.find((g) => g.id === id)?.name || `#${id}`).join('، ');
  if (!available) return <Notice>این حساب اجازه‌ی دیدن قالب‌ها را ندارد؛ شناسه‌ی قالب را دستی وارد کنید.</Notice>;
  if (!templates.length) return <Empty>این پنل هنوز قالب کاربر (User Template) ندارد.</Empty>;
  return (
    <ul aria-label="قالب‌های پنل" role={multiple ? undefined : 'radiogroup'} className={listClass}>
      {byName(templates).map((t) => {
        const on = values.includes(t.id);
        return (
          <li key={t.id}>
            <label className={rowClass(on)}>
              <input
                type={multiple ? 'checkbox' : 'radio'}
                name={name}
                className="mt-1 h-4 w-4 shrink-0 accent-[var(--ac)]"
                checked={on}
                onChange={() =>
                  onChange(!multiple ? [t.id] : on ? values.filter((x) => x !== t.id) : [...values, t.id])
                }
              />
              <span className="min-w-0 flex-1">
                <Title item={t} />
                {!!t.group_ids?.length && (
                  <span className="mt-1 block text-[11px] text-[var(--mu)]">گروه‌ها: {names(t.group_ids)}</span>
                )}
                <Usage item={t} />
              </span>
            </label>
          </li>
        );
      })}
    </ul>
  );
}

/** Typing ids stays possible everywhere: a panel that is down must never block saving. */
export function ManualEntry({ children }: { children: React.ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="space-y-2">
      <button
        type="button"
        className="flex items-center gap-1.5 text-[11px] font-bold text-[var(--mu)]"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <ChevronDown size={13} className={open ? '' : 'rotate-90'} />
        ورود دستی شناسه
      </button>
      {open && children}
    </div>
  );
}
