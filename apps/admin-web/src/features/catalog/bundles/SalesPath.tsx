import { num } from '../../../shared/kit.tsx';
import { balancingText } from '../../panels/targets.ts';
import type { Rec } from '../../../shared/types.ts';

interface Props {
  selectionMode: string;
  /** The distribution method of an automatic bundle. */
  balancing?: string;
  namingMode: string;
  enabled: boolean;
  destinationIds: string[];
  labels: Record<string, string>;
  /** The saved memberships: a switched off one is not offered or numbered, a sold out one is not offered. */
  members?: Rec[];
  /** The bundle's own sales limit is reached. */
  soldOut?: boolean;
  /** The same answer the destination rows show (checkout's rule). */
  isReady: (id: string) => boolean;
}

/** The core's labels: the given name, else the position; a repeated name is numbered so no two buttons look alike. */
function customerLabels(ids: string[], labels: Record<string, string>) {
  const seen = new Map<string, number>();
  return ids.map((id, i) => {
    const label = (labels[id] || '').trim() || `گزینه ${i + 1}`;
    const n = (seen.get(label) || 0) + 1;
    seen.set(label, n);
    return { id, label: n === 1 ? label : `${label} (${n})` };
  });
}

/** What a customer goes through when buying from this bundle, worked out from the form as it stands now. */
export function SalesPath(props: Props) {
  const {
    selectionMode,
    balancing,
    namingMode,
    enabled,
    destinationIds,
    labels,
    members = [],
    soldOut,
    isReady,
  } = props;
  const saved = new Map(members.map((m) => [m.destination_id, m]));
  const full = (id: string) => {
    const m = saved.get(id);
    return m?.sales_limit != null && (m.sold_count || 0) >= m.sales_limit;
  };
  // Same fallback label as the core: the position in the bundle, never the destination's or panel's own name.
  const ready = customerLabels(
    destinationIds.filter((id) => saved.get(id)?.is_enabled !== false),
    labels,
  ).filter((d) => !full(d.id) && isReady(d.id));
  const manual = selectionMode === 'manual';
  const hidden = !enabled
    ? 'بسته خاموش است و به مشتری نشان داده نمی‌شود.'
    : soldOut
      ? 'سقف فروش بسته تکمیل شده و به مشتری نشان داده نمی‌شود.'
      : !ready.length
        ? 'مقصد آماده‌ای در این بسته نیست؛ تا رفع آن، بسته به مشتری نشان داده نمی‌شود.'
        : null;
  const where = !manual
    ? `مقصد خودکار از میان ${num(ready.length)} مقصد آماده و با روش «${balancingText(balancing)}» انتخاب می‌شود.`
    : ready.length === 1
      ? `چیزی درباره مقصد پرسیده نمی‌شود؛ تنها گزینه آماده «${ready[0].label}» است.`
      : `مقصد را خودش انتخاب می‌کند: ${ready.map((d) => d.label).join('، ')}`;

  return (
    <section aria-label="مسیر خرید مشتری" className="rounded-xl bg-[var(--sf2)] px-4 py-3">
      <h3 className="text-xs font-bold">مسیر خرید مشتری</h3>
      {hidden ? (
        <p className="mt-1 text-xs leading-6 text-[var(--wn)]">{hidden}</p>
      ) : (
        <ol className="mt-1 list-inside list-decimal text-xs leading-6 text-[var(--mu)]">
          <li>{where}</li>
          <li>پکیج را انتخاب می‌کند.</li>
          <li>
            {namingMode === 'custom'
              ? 'نام کاربری دلخواه می‌دهد (یا نام خودکار را برمی‌گزیند).'
              : 'نام کاربری خودکار ساخته می‌شود.'}
          </li>
          <li>با پرداخت، جای مقصد رزرو می‌شود؛ اگر جا نباشد وجهی برداشت نمی‌شود.</li>
        </ol>
      )}
    </section>
  );
}
