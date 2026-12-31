// The read-only record of a reseller store's customer payments, inside that store's information. The reseller alone decides
// on them, so there is nothing to approve, reject or open here.
import { ErrorBar, useRows } from '../../shared/kit.tsx';
import { PAGE_SIZE, money, useCall } from '../../shared/dataKit.tsx';
import { Badge, dt } from '../../shared/ui.tsx';
import { PROVIDERS } from '../payments/paymentsShared.tsx';
import type { ViewApi } from '../../shared/types.ts';

interface ArchivedPayment {
  id: string;
  amount: number | string;
  currency: string;
  provider: string;
  status: string;
  has_receipt: boolean;
  created_at: string;
}

export default function StorePaymentArchive({ api, storeId }: { api: ViewApi; storeId: string }) {
  const call = useCall(api);
  const { rows, failed, load } = useRows<ArchivedPayment>(call, `/api/v1/admin/stores/${storeId}/payment-archive`);
  return (
    <details className="card p-4">
      <summary className="cursor-pointer text-sm font-bold">آرشیو پرداخت‌های مشتریان</summary>
      <p className="mt-2 text-xs text-[var(--mu)]">
        فقط برای سابقه است. بررسی و تأیید این پرداخت‌ها با خود نماینده است. آخرین {PAGE_SIZE} مورد نمایش داده می‌شود.
      </p>
      {failed && <ErrorBar onRetry={load}>دریافت آرشیو ناموفق بود.</ErrorBar>}
      {rows === null ? (
        <div className="skel mt-3 h-20" />
      ) : !rows.length ? (
        <p className="mt-3 text-xs text-[var(--mu)]">پرداختی ثبت نشده است.</p>
      ) : (
        <ul className="mt-3 divide-y divide-[var(--ln)]">
          {rows.slice(0, PAGE_SIZE).map((p) => (
            <li key={p.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-[13px]">
              <span>
                <b className="num">{money(p.amount, p.currency)}</b>
                <span className="block text-[11px] text-[var(--mu)]">
                  {PROVIDERS[p.provider]?.label || p.provider} · {dt(p.created_at)}
                  {p.has_receipt ? ' · با رسید' : ''}
                </span>
              </span>
              <Badge s={p.status} />
            </li>
          ))}
        </ul>
      )}
    </details>
  );
}
