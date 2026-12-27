import type { ReactNode } from 'react';
import { replaceHash } from '../../shared/location.ts';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, Boxes, Layers, PanelTop } from 'lucide-react';
import { useCall } from '../../api/api.ts';
import { tint, useRows } from '../../shared/kit.tsx';
import type { Json, Rec } from '../../shared/types.ts';

/* ---------- chain definition ---------- */
export const CHAIN = [
  {
    key: 'panels',
    slug: 'panels',
    title: 'پنل‌ها و مقصدهای فروش',
    one: 'پنل',
    Icon: PanelTop,
    tone: 'in',
    hint: 'اتصال به سنایی / پاسارگارد + ظرفیت',
  },
  {
    key: 'groups',
    slug: 'bundles',
    title: 'بسته‌های فروش',
    one: 'بسته',
    Icon: Layers,
    tone: 'wn',
    hint: 'مسیر فروش: مقصدها + پکیج‌ها و قیمت (الزامی)',
  },
  {
    key: 'products',
    slug: 'products',
    title: 'محصولات VPN',
    one: 'محصول',
    Icon: Boxes,
    tone: 'mu',
    hint: 'پلن پایه؛ در بسته‌ها پکیج می‌شود',
  },
];

/* ---------- hash routing helpers (#/panels?id=<id>&add=destination) ---------- */
const readParams = () => new URLSearchParams(window.location.hash.split('?')[1] || '');
export function useHashParams() {
  const [p, setP] = useState(readParams);
  useEffect(() => {
    const f = () => setP(readParams());
    window.addEventListener('hashchange', f);
    return () => window.removeEventListener('hashchange', f);
  }, []);
  return p;
}
export const infraHref = (slug: Json, params: Rec = {}) => {
  const qs = new URLSearchParams(
    Object.entries(params as Rec)
      .filter(([, v]) => v !== undefined && v !== null && v !== '')
      .map(([k, v]): [string, string] => [k, String(v)]),
  ).toString();
  return `#/${slug}${qs ? `?${qs}` : ''}`;
};
/** Drop one-shot params (e.g. add=1) without adding a history entry. */
export const clearParam = (name: Json) => {
  const [path, q = ''] = window.location.hash.split('?');
  const p = new URLSearchParams(q);
  p.delete(name);
  const s = p.toString();
  replaceHash(`${path}${s ? `?${s}` : ''}`);
};

/* ---------- semantics ---------- */
export const KIND = { sanaei: 'سنایی (3x-ui)', pasarguard: 'پاسارگارد', mock: 'Mock' };
export const health = (p: Json) =>
  ['healthy', 'degraded', 'unhealthy'].includes(p?.health_status) ? p.health_status : 'unknown';
export const HCOLOR: Rec = {
  healthy: 'var(--ok)',
  degraded: 'var(--wn)',
  unhealthy: 'var(--bd)',
  unknown: 'var(--mu)',
};
export const HLABEL: Rec = { healthy: 'سالم', degraded: 'مختل (نود خراب)', unhealthy: 'ناسالم', unknown: 'بررسی‌نشده' };

export function Dot({ s, ping }: { s?: Json; ping?: Json }) {
  const c = HCOLOR[s] || HCOLOR.unknown;
  return (
    <span className="relative inline-flex h-2.5 w-2.5 shrink-0" title={HLABEL[s]}>
      <span
        className={`absolute inset-0 rounded-full ${ping && s === 'healthy' ? 'pv-ping' : ''}`}
        style={{ background: c }}
      />
      <span className="relative h-2.5 w-2.5 rounded-full" style={{ background: c }} />
    </span>
  );
}

/** Providers where a destination must name one group / template / inbound before it can sell. */
const NEEDS_TARGET = ['pasarguard', 'sanaei'];
/** Why a destination can / cannot receive a NEW account right now (mirrors ``allocation.eligibility.reject_reason``). */
export function destinationState(s: Json, panel: Json) {
  if (!s.is_enabled) return { key: 'off', tone: 'mu', label: 'مقصد غیرفعال', ok: false };
  if (!panel) return { key: 'nopanel', tone: 'bd', label: 'پنل حذف‌شده', ok: false };
  if (!panel.is_enabled) return { key: 'panel_off', tone: 'wn', label: 'پنل غیرفعال', ok: false };
  const h = health(panel);
  if (h === 'unhealthy') return { key: 'panel_bad', tone: 'bd', label: 'پنل ناسالم', ok: false };
  if (h === 'unknown') return { key: 'panel_unknown', tone: 'wn', label: 'سلامت پنل بررسی نشده', ok: false };
  if (s.target_type === 'legacy' && NEEDS_TARGET.includes(panel.kind))
    return { key: 'no_target', tone: 'bd', label: 'گروه/اینباند مشخص ندارد', ok: false };
  if (s.sellable === false) return { key: 'blocked', tone: 'bd', label: 'روی پنل قابل فروش نیست', ok: false };
  if (s.capacity && used(s) >= s.capacity) return { key: 'full', tone: 'bd', label: 'ظرفیت پر', ok: false };
  // Anything else the server knows (usage unknown, removed on the panel, …) with the same words checkout uses.
  if (s.sale_blocker) return { key: 'blocked', tone: 'wn', label: s.sale_blocker, ok: false };
  return { key: 'ready', tone: 'ok', label: 'آماده فروش', ok: true };
}
/** Places taken, as checkout counts them (own accounts or the panel's count, plus paid places not yet created). */
export const used = (s: Json): number => s.capacity_info?.used ?? s.active_accounts ?? 0;
/** An unknown fill is never free room. */
export const free = (s: Json) => (s.capacity_info?.usage_unknown ? 0 : Math.max(0, (s.capacity || 0) - used(s)));
export const usage = (s: Json) => (s.capacity ? used(s) / s.capacity : 0);

/* ---------- derived index ---------- */
const sumOf = (list: Json, f: (x: Json) => number) => list.reduce((a: number, x: Json) => a + f(x), 0);
function pushUnique(map: Map<Json, Json[]>, key: Json, value: Json) {
  const l = map.get(key) || map.set(key, []).get(key)!;
  if (!l.includes(value)) l.push(value);
}
export function buildIndex(panels: Json, destinations: Json, groups: Json, products: Json) {
  const panelById = new Map(panels.map((p: Json) => [p.id, p]));
  const groupById = new Map(groups.map((g: Json) => [g.id, g]));
  const destinationById = new Map(destinations.map((s: Json) => [s.id, s]));
  const destinationsByPanel = new Map(),
    groupsByPanel = new Map(),
    groupsByDestination = new Map(),
    productsByGroup = new Map();
  destinations.forEach((s: Json) => pushUnique(destinationsByPanel, s.panel_id, s));
  /** The destinations of a bundle that still exist; ``onlyEnabled`` keeps the memberships switched on in that bundle. */
  const membersOf = (g: Json, onlyEnabled = false): Json[] =>
    (g.destinations || [])
      .filter((m: Json) => !onlyEnabled || m.is_enabled)
      .map((m: Json) => destinationById.get(m.destination_id))
      .filter(Boolean);
  groups.forEach((g: Json) =>
    membersOf(g).forEach((s: Json) => {
      pushUnique(groupsByDestination, s.id, g);
      pushUnique(groupsByPanel, s.panel_id, g);
    }),
  );
  const productById = new Map(products.map((p: Json) => [p.id, p]));
  const groupsByProduct = new Map();
  groups.forEach((g: Json) =>
    (g.product_ids || []).forEach((pid: Json) => {
      const p = productById.get(pid);
      if (!p) return;
      (productsByGroup.get(g.id) || productsByGroup.set(g.id, []).get(g.id)).push(p);
      (groupsByProduct.get(pid) || groupsByProduct.set(pid, []).get(pid)).push(g);
    }),
  );

  const isLive = (s: Json) => destinationState(s, panelById.get(s.panel_id)).ok;
  const panelStat = (id: Json) => {
    const l = destinationsByPanel.get(id) || [];
    return {
      n: l.length,
      enabled: l.filter((s: Json) => s.is_enabled).length,
      capacity: sumOf(l, (s) => s.capacity || 0),
      active: sumOf(l, used),
    };
  };
  /** A destination shared by several bundles is shown under each of them; its capacity is still one and the same. */
  const groupStat = (g: Json) => {
    const l = membersOf(g);
    const live = membersOf(g, true).filter(isLive);
    return {
      destinations: l.length,
      live: live.length,
      capacity: sumOf(l, (s) => s.capacity || 0),
      active: sumOf(l, used),
      free: sumOf(live, free),
    };
  };
  /** What the core could actually allocate for a product: bundles listing it → enabled members → live destinations. */
  const reach = (p: Json) => {
    let gs = groupsByProduct.get(p.id) || [];
    if (!gs.length && p.default_bundle_id && groupById.get(p.default_bundle_id))
      gs = [groupById.get(p.default_bundle_id)];
    let issue = '';
    const reachable = new Set<Json>(); // a destination shared by two bundles is one destination
    if (!gs.length) issue = 'در هیچ بسته فروشی نیست؛ قابل فروش نیست';
    else {
      const on = gs.filter((g: Json) => g.is_enabled);
      if (!on.length) issue = 'همه بسته‌های این محصول غیرفعال‌اند';
      else on.forEach((g: Json) => membersOf(g, true).forEach((s: Json) => reachable.add(s)));
      if (!issue && !reachable.size) issue = 'بسته‌های این محصول مقصد فعالی ندارند';
    }
    const cands = [...reachable];
    const live = cands.filter((s: Json) => isLive(s) && free(s) > 0);
    if (!issue && !live.length) issue = 'مقصدهای این بسته‌ها همه غیرفعال، پر یا غیرقابل فروش‌اند';
    return {
      group: gs[0] || null,
      groups: gs,
      direct: false,
      destinations: cands,
      live,
      free: live.reduce((a: Json, s: Json) => a + free(s), 0),
      issue,
      ok: !issue,
    };
  };
  /** Products that can end up on a destination of `panelId`: active products of an enabled bundle that sells one of them. */
  const productsForPanel = (panelId: Json) =>
    products.filter((p: Json) => {
      if (!p.is_active) return false;
      return (groupsByProduct.get(p.id) || []).some(
        (g: Json) => g.is_enabled && membersOf(g, true).some((s: Json) => s.panel_id === panelId),
      );
    });
  return {
    panelById,
    groupById,
    destinationById,
    destinationsByPanel,
    groupsByPanel,
    groupsByDestination,
    membersOf,
    productsByGroup,
    panelStat,
    groupStat,
    reach,
    productsForPanel,
    groupsByProduct,
  };
}

/** Load only the endpoints a screen needs. Pass `{ needs: ["panels","groups"] }` for lazy-loading (#3).
 * Default (no arg) fetches all four — backward-compatible. */
export function useInfra(api: Json, { needs = ['panels', 'destinations', 'groups', 'products'] } = {}) {
  const has = (k: Json) => needs.includes(k);
  const call = useCall(api);
  const panels = useRows(call, '/api/v1/admin/panels', { skip: !has('panels') });
  const destinations = useRows(call, '/api/v1/admin/destinations', { skip: !has('destinations') });
  const groups = useRows(call, '/api/v1/admin/bundles', { skip: !has('groups') });
  const products = useRows(call, '/api/v1/admin/products', { skip: !has('products') });
  // Track loading/failed only for requested endpoints (skip initialises rows to [])
  const needed = [panels, destinations, groups, products].filter((_, i) =>
    has(['panels', 'destinations', 'groups', 'products'][i]),
  );
  const idx = useMemo(
    () => buildIndex(panels.rows || [], destinations.rows || [], groups.rows || [], products.rows || []),
    [panels.rows, destinations.rows, groups.rows, products.rows],
  );
  const _loaderRef = useRef<Json>(null);
  _loaderRef.current = {
    panels: panels.load,
    destinations: destinations.load,
    groups: groups.load,
    products: products.load,
  };
  const reload = useCallback(
    () => Promise.all(needs.map((k) => _loaderRef.current[k]())),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- T-W08: reviewed, dependency list intentionally limited (adding the flagged value risks refetch loops); verify in a browser before changing
    [], // stable; ref updated each render above
  );
  return {
    call,
    panels,
    destinations,
    groups,
    products,
    idx,
    reload,
    loading: needed.some((l) => l.rows === null),
    failed: needed.some((l) => l.failed),
  };
}

/* ---------- UI: links ---------- */
/** Small clickable chip that jumps to a related item in another screen. */
export function RelChip({
  to,
  params,
  tone = 'mu',
  Icon,
  children,
  title,
  dim,
}: {
  to?: Json;
  params?: Json;
  tone?: Json;
  Icon?: Json;
  children?: ReactNode;
  title?: Json;
  dim?: Json;
}) {
  return (
    <a
      href={infraHref(to, params)}
      title={title}
      className={`inline-flex max-w-full items-center gap-1.5 rounded-lg px-2 py-1 text-[11px] font-bold transition hover:ring-1 hover:ring-[var(--ac)] ${dim ? 'opacity-60' : ''}`}
      style={tint(tone)}
    >
      {Icon && <Icon size={12} className="shrink-0" />}
      <span className="truncate">{children}</span>
    </a>
  );
}

export const Warn = ({ children, tone = 'wn' }: { children?: ReactNode; tone?: Json }) => (
  <p className="flex items-start gap-2 rounded-lg px-3 py-2 text-[11px] font-bold leading-5" style={tint(tone)}>
    <AlertTriangle size={13} className="mt-0.5 shrink-0" />
    {children}
  </p>
);

/* ---------- bundle membership (edited only on the bundle screen) ---------- */
/** Destination ids of a bundle in priority order. */
export const memberIds = (g: Json) =>
  (g?.destinations || [])
    .slice()
    .sort((a: Json, b: Json) => a.sort - b.sort)
    .map((m: Json) => m.destination_id);
