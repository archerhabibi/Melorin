import type { Json, Rec } from '../../shared/types.ts';
// Destination ("مقصد") helpers shared by the server form, the wizard, the panel list and the account drawer.
// A destination is a server slot's `target`: {group_ids} | {user_template_id} | {inbound_ids}; null = the panel's own config.

export const BALANCING: Rec = {
  round_robin: ['چرخشی', 'هر فروش جدید به مقصدِ بعدی می‌رود؛ همه‌ی مقصدها سهم برابر دارند.'],
  least_fill: ['کمترین پُری', 'مقصدی که نسبت «اکانت فعال ÷ ظرفیت» آن کمتر است انتخاب می‌شود.'],
  fill_first: ['پُر کردن به ترتیب', 'اول مقصد اول تا پر شدن، بعد مقصد بعدی.'],
};

export const balancingText = (v: Json) => (BALANCING[v] || BALANCING.round_robin)[0];

/** Which kind of destination a target (or a panel kind) is: group | template | inbound | mixed. */
export function targetKind(panelKind: Json, target: Json) {
  if (target?.user_template_id != null) return 'template';
  if (Array.isArray(target?.inbound_ids)) return 'inbound';
  if (Array.isArray(target?.group_ids)) return 'group';
  return panelKind === 'sanaei' ? 'inbound' : panelKind === 'pasarguard' ? 'group' : 'mixed';
}

/** One central place for the capacity label (D7): گروه / تمپلیت / اینباند, or مقصد when unknown. */
export function capacityLabel(panelKind: Json, target: Json) {
  const k = targetKind(panelKind, target);
  return k === 'group'
    ? 'ظرفیت گروه'
    : k === 'template'
      ? 'ظرفیت تمپلیت'
      : k === 'inbound'
        ? 'ظرفیت اینباند'
        : 'ظرفیت مقصد';
}

const faNum = (n: Json) => Number(n).toLocaleString('fa-IR');

type Named = { id: number; name?: string; remark?: string };
type StoredNames = { group_names?: Record<string, string>; template_names?: Record<string, string> };

/**
 * Short human text for a target, e.g. «گروه VIP1، VIP2». Names come from `listing`; an id stands in for an unknown one.
 * `max` shortens a long list to its first entries plus a count.
 */
export function describeTarget(target: Json, listing?: Json, max = Infinity) {
  if (!target) return 'ارث‌بری از تنظیمات پنل';
  // Panel names are usually Latin: isolate each one so it cannot reorder the Persian sentence around it.
  const label = (rows: Named[] | undefined, id: number, key: 'name' | 'remark') => {
    const name = rows?.find((r) => r.id === id)?.[key];
    return name ? `\u2068${name}\u2069` : faNum(id);
  };
  const list = (ids: number[], rows: Named[] | undefined, key: 'name' | 'remark') =>
    ids
      .slice(0, max)
      .map((i) => label(rows, i, key))
      .join('، ') + (ids.length > max ? ` و ${faNum(ids.length - max)} مورد دیگر` : '');
  if (target.user_template_id != null) return `تمپلیت ${label(listing?.templates, target.user_template_id, 'name')}`;
  if (Array.isArray(target.inbound_ids)) return `اینباند ${list(target.inbound_ids, listing?.inbounds, 'remark')}`;
  if (Array.isArray(target.group_ids)) return `گروه ${list(target.group_ids, listing?.groups, 'name')}`;
  return 'ارث‌بری از تنظیمات پنل';
}

/** The destination a server without its own target gets from the panel's config (a template decides over groups). */
export function inheritedTarget(config?: Json) {
  if (config?.user_template_id != null) return { user_template_id: Number(config.user_template_id) };
  if (config?.group_ids?.length) return { group_ids: config.group_ids };
  const inbounds = config?.inbound_ids?.length ? config.inbound_ids : config?.inbound_id ? [config.inbound_id] : [];
  return inbounds.length ? { inbound_ids: inbounds } : null;
}

/** The names the last health check read for a server's destination, as a listing for `describeTarget`. */
export function storedListing(health?: StoredNames | null) {
  const rows = (names: Record<string, string> = {}) =>
    Object.entries(names).map(([id, name]) => ({ id: Number(id), name }));
  return { groups: rows(health?.group_names), templates: rows(health?.template_names) };
}

/** True when the destination points at a group or template that `listing` cannot name. */
export function lacksNames(
  target: { group_ids?: number[]; user_template_id?: number } | null | undefined,
  listing: { groups: Named[]; templates: Named[] },
) {
  const unknown = (rows: Named[], id: number) => !rows.some((r) => r.id === id && r.name);
  if (target?.user_template_id != null) return unknown(listing.templates, target.user_template_id);
  return !!target?.group_ids?.some((id) => unknown(listing.groups, id));
}

/** The first line a support agent needs from an account's creation snapshot. */
export function placementSummary(p: Json) {
  if (!p) return null;
  return {
    // Snapshots are written once and never rewritten: accounts created before the rename carry `server`.
    where: `${p.panel?.name || '—'} · ${(p.destination || p.server)?.name || '—'}`,
    target: describeTarget(p.target, storedListing(p)),
    how: `${p.selected_by === 'manual' ? 'انتخاب مشتری' : 'خودکار'} · ${balancingText(p.balancing)}`,
  };
}

export const ago = (iso: Json) => {
  if (!iso) return 'هنوز تخصیص نیافته';
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 90) return 'همین الان';
  if (s < 5400) return `${faNum(Math.round(s / 60))} دقیقه پیش`;
  if (s < 129600) return `${faNum(Math.round(s / 3600))} ساعت پیش`;
  return `${faNum(Math.round(s / 86400))} روز پیش`;
};
