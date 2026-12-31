import { useEffect, useState } from 'react';
import {
  Bell,
  Gauge,
  KeyRound,
  Link2,
  LifeBuoy,
  Package,
  Wallet as WalletIcon,
  RefreshCw,
  Undo2,
  Loader2,
  X,
} from 'lucide-react';
import AccountInquiry from '../AccountInquiry.tsx';
import { Empty, Loading, StatusBadge, fa, fd } from '../ui.tsx';
import { msgOf } from './DashboardTickets.tsx';
import { submitOrder } from '../orderRequest.ts';
import { usePendingOrders } from '../usePendingOrders.ts';
import type { PendingOrder } from '../orderRequest.ts';
import type { Json } from '../types';

export const J = { 'Content-Type': 'application/json' };
export const tabs = [
  ['orders', 'سفارش‌ها', Package],
  ['vpn', 'اکانت‌های VPN', Gauge],
  ['wallet', 'کیف پول', WalletIcon],
  ['tickets', 'تیکت‌ها', LifeBuoy],
  ['notifications', 'اعلان‌ها', Bell],
  ['profile', 'پروفایل و امنیت', KeyRound],
  ['linking', 'اتصال حساب‌ها', Link2],
];
export const card = 'card';
export const btn = 'btn-primary';
export const inp = 'input';

export function Orders({ orders }: { orders?: Json }) {
  if (!orders.length) return <Empty text="هنوز سفارشی ثبت نشده است." />;
  return (
    <div className="space-y-3">
      {orders.map((o: Json) => (
        <div key={o.id} className={`${card} flex flex-wrap items-center justify-between gap-3`}>
          <div>
            <div className="latin font-extrabold">{o.number}</div>
            <div className="mt-1 text-xs text-muted">{fd(o.created_at)}</div>
          </div>
          <div className="font-bold">
            {fa(o.total)} {o.currency}
          </div>
          <StatusBadge status={o.status} />
        </div>
      ))}
    </div>
  );
}

function Renew({
  account,
  coreFetch,
  storeId,
  userId,
  pendingAttempts,
  pendingReady,
  onPendingChange,
  notify,
  reload,
  onClose,
}: {
  account?: Json;
  coreFetch?: Json;
  storeId?: Json;
  userId?: string;
  pendingAttempts: PendingOrder[];
  pendingReady: boolean;
  onPendingChange: () => void;
  notify?: Json;
  reload?: Json;
  onClose?: Json;
}) {
  // Core decides everything (admin-configured grace window, package and current price); this card only shows its answer and pays.
  const [info, setInfo] = useState<Json>(null);
  const [quote, setQuote] = useState<Json>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const r = await coreFetch(`/api/v1/stores/${storeId}/accounts/${account.id}/renewal`);
        if (!r.ok) throw r;
        const d = await r.json();
        if (!live) return;
        setInfo(d);
        if (!d.renewable) return;
        const q = await coreFetch(`/api/v1/stores/${storeId}/checkout/quote`, {
          method: 'POST',
          headers: J,
          body: JSON.stringify({ product_id: d.package.product_id, vpn_account_id: account.id }),
        });
        if (!q.ok) return notify(await msgOf(q, 'پیش‌فاکتور دریافت نشد'));
        if (live) setQuote(await q.json());
      } catch (r: Json) {
        if (live) {
          setInfo({
            renewable: false,
            message: r?.json ? await msgOf(r, 'اطلاعات تمدید دریافت نشد') : 'اطلاعات تمدید دریافت نشد',
          });
        }
      }
    })();
    return () => {
      live = false;
    };
  }, [account.id, coreFetch, notify, storeId]);
  async function buy(attempt?: PendingOrder) {
    setBusy(true);
    try {
      const { response } = await submitOrder({
        coreFetch,
        storeId,
        accountId: userId,
        body: attempt?.body || {
          product_id: info.package.product_id,
          payment_method: 'wallet',
          kind: 'renewal',
          vpn_account_id: account.id,
        },
        expectedKey: attempt?.key,
      });
      if (!response.ok) {
        onPendingChange();
        return notify(await msgOf(response, 'تمدید ناموفق بود'));
      }
      onPendingChange();
      notify('تمدید ثبت شد');
      reload?.();
      onClose();
    } catch (error: Json) {
      onPendingChange();
      notify(error?.message || 'تمدید ناموفق بود');
    } finally {
      setBusy(false);
    }
  }
  const after = quote?.renewal || info?.after;
  return (
    <div className="mt-4 rounded-xl bg-surface2 p-3 text-sm">
      <div className="flex items-center justify-between">
        <b>تمدید اکانت</b>
        <button onClick={onClose} aria-label="بستن" className="text-muted">
          <X size={16} />
        </button>
      </div>
      {info === null ? (
        <Loading rows={1} />
      ) : !info.renewable ? (
        <p className="mt-2 text-xs text-muted">{info.message || 'این اکانت قابل تمدید نیست.'}</p>
      ) : (
        <div className="mt-2 space-y-1">
          <div>
            <b>{info.package.name}</b>
          </div>
          {after && (
            <div className="text-xs text-muted">
              پس از تمدید: {fa(after.duration_days)} روز ·{' '}
              {after.traffic_gb ? `${fa(after.traffic_gb)} گیگ` : 'نامحدود'} (مثل یک اکانت جدید همین پکیج)
            </div>
          )}
          {after?.remaining_days_replaced > 0 && (
            <div className="text-xs text-muted">
              {fa(after.remaining_days_replaced)} روز باقی‌مانده فعلی جایگزین می‌شود و به آن اضافه نمی‌شود.
            </div>
          )}
        </div>
      )}
      {pendingAttempts.length > 0 && (
        <div className="mt-3 border-t border-line pt-3">
          <p className="text-xs text-muted">
            نتیجه تمدید قبلی مشخص نیست؛ همان درخواست را دوباره ارسال کنید. اگر ثبت نشده باشد، هزینه با قیمت فعلی محاسبه
            می‌شود.
          </p>
          {pendingAttempts.map((attempt, index) => (
            <button
              key={attempt.key}
              disabled={busy || !userId || !pendingReady}
              onClick={() => buy(attempt)}
              className="btn-primary mt-2 !px-4 !py-2 text-xs"
            >
              تلاش مجدد تمدید قبلی{pendingAttempts.length > 1 ? ' ' + (index + 1) : ''}
            </button>
          ))}
        </div>
      )}
      {quote && pendingAttempts.length === 0 && (
        <div className="mt-3 flex items-center justify-between gap-3 border-t border-line pt-3">
          <span>
            مبلغ نهایی:{' '}
            <b>
              {fa(quote.total)} {quote.currency}
            </b>
            {!quote.sufficient_funds && <span className="mr-2 text-xs text-danger">موجودی کافی نیست</span>}
          </span>
          <button
            disabled={busy || !quote.sufficient_funds || !userId || !pendingReady}
            onClick={() => buy()}
            className="btn-primary !px-4 !py-2 text-xs"
          >
            پرداخت از کیف پول و تمدید
          </button>
        </div>
      )}
    </div>
  );
}

// Customer return: Core supplies the live estimate and owns the final disable/read/refund/delete saga.
function ReturnAccount({
  account,
  coreFetch,
  storeId,
  notify,
  reload,
  onClose,
}: {
  account?: Json;
  coreFetch?: Json;
  storeId?: Json;
  notify?: Json;
  reload?: Json;
  onClose?: Json;
}) {
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState<Json>(null);
  const [rules, setRules] = useState('');
  const [reason, setReason] = useState('');
  const [error, setError] = useState('');
  useEffect(() => {
    let live = true;
    (async () => {
      try {
        const [p, r] = await Promise.all([
          coreFetch(`/api/v1/stores/${storeId}/vpn-accounts/${account.id}/return-preview`),
          coreFetch(`/api/v1/stores/${storeId}/vpn-accounts/return-rules`),
        ]);
        const policy = r.ok ? await r.json() : null;
        if (!p.ok) {
          const d = await p.json().catch(() => ({}));
          throw new Error(d?.error?.message || 'این اکانت در حال حاضر قابل مرجوعی نیست.');
        }
        const estimate = await p.json();
        if (live) {
          setPreview(estimate);
          setRules(policy?.text || '');
        }
      } catch (e: Json) {
        if (live) setError(e?.message || 'بررسی شرایط مرجوعی ناموفق بود.');
      }
    })();
    return () => {
      live = false;
    };
  }, [account.id, coreFetch, storeId]);
  const go = async () => {
    if (!reason || !preview) return;
    setBusy(true);
    try {
      const r = await coreFetch(`/api/v1/stores/${storeId}/vpn-accounts/${account.id}/return`, {
        method: 'POST',
        headers: J,
        body: JSON.stringify({ reason, confirm: true }),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d?.error?.message || 'مرجوعی انجام نشد');
      notify?.(d.message || 'درخواست مرجوعی ثبت شد');
      onClose();
      reload?.();
    } catch (e: Json) {
      notify?.(e.message || 'مرجوعی انجام نشد');
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="mt-2 rounded-xl bg-surface2 p-3 text-xs leading-6" role="alertdialog" aria-label="مرجوعی اکانت">
      <p className="font-bold text-ink">مرجوعی اکانت «{account.username}»</p>
      {error ? (
        <p role="alert" className="mt-2 text-danger">
          {error}
        </p>
      ) : !preview ? (
        <p role="status" className="mt-2 text-muted">
          در حال بررسی وضعیت پنل و محاسبه مبلغ تقریبی…
        </p>
      ) : (
        <>
          <div className="mt-3 rounded-xl border border-line bg-surface p-3">
            <div className="flex justify-between gap-3">
              <span className="text-muted">مبلغ تقریبی برگشت</span>
              <b className="text-mint">
                {fa(preview.estimated_refund)} {preview.currency}
              </b>
            </div>
            <div className="mt-2 flex justify-between gap-3">
              <span className="text-muted">کسر بابت مصرف</span>
              <b>
                {fa(preview.estimated_deduction)} {preview.currency}
              </b>
            </div>
          </div>
          <p className="mt-2 text-muted">{preview.notice}</p>
          {rules && <p className="mt-2 text-muted">{rules}</p>}
          <label className="mt-3 block font-bold text-ink" htmlFor="account-return-reason">
            دلیل مرجوعی
          </label>
          <select
            id="account-return-reason"
            className={`${inp} mt-1 w-full`}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          >
            <option value="">انتخاب کنید…</option>
            <option value="not_connecting">وصل نشد</option>
            <option value="slow_speed">سرعت کم</option>
            <option value="wrong_purchase">اشتباه خرید</option>
            <option value="other">سایر</option>
          </select>
          <p className="mt-2 text-muted">
            با تأیید، اکانت ابتدا در پنل غیرفعال و مصرف نهایی دوباره بررسی می‌شود. در صورت خطا پیش از استرداد، وضعیت
            قبلی اکانت بازیابی می‌شود و مبلغی جابه‌جا نخواهد شد.
          </p>
        </>
      )}
      <div className="mt-3 flex gap-2">
        <button
          onClick={go}
          disabled={busy || !preview || !reason || Boolean(error)}
          className="btn-primary flex-1 !py-2 text-xs"
        >
          {busy ? <Loader2 size={14} className="animate-spin" /> : <Undo2 size={14} />}تأیید و ثبت مرجوعی
        </button>
        <button onClick={onClose} disabled={busy} className="btn-soft flex-1 !py-2 text-xs">
          انصراف
        </button>
      </div>
    </div>
  );
}

export function Vpn({
  coreFetch,
  storeId,
  userId,
  notify,
  reload,
}: {
  coreFetch?: Json;
  storeId?: Json;
  userId?: string;
  notify?: Json;
  reload?: Json;
}) {
  const [renew, setRenew] = useState<Json>(null);
  const [giveBack, setGiveBack] = useState<Json>(null);
  const [tick, setTick] = useState(0);
  const pending = usePendingOrders('renewal', storeId, userId);
  const pendingFor = (account: Json) =>
    pending.attempts.filter((attempt) => attempt.body.vpn_account_id === account.id);
  return (
    <>
      {pending.error && <p role="status">بررسی درخواست‌های قبلی ممکن نیست؛ ذخیره‌سازی مرورگر را بررسی کنید.</p>}
      <AccountInquiry
        coreFetch={coreFetch}
        base={`/api/v1/stores/${storeId}/vpn-accounts`}
        notify={notify}
        reloadKey={tick}
        emptyText="اکانتی ندارید. از بخش سرویس‌ها خرید کنید."
        emptyAction={
          <a href="#plans" className="btn-primary mt-5">
            دیدن سرویس‌ها
          </a>
        }
        renderExtra={(a: Json) => (
          <>
            {a.can_renew || pendingFor(a).length > 0 ? (
              <button onClick={() => setRenew(renew === a.id ? null : a.id)} className="btn-soft mt-2 w-full">
                <RefreshCw size={16} />
                {a.can_renew ? 'تمدید' : 'پیگیری تمدید قبلی'}
              </button>
            ) : (
              a.renew_note && !a.is_test && <p className="mt-2 text-xs text-muted">{a.renew_note}</p>
            )}
            {!a.is_test && (
              <>
                <button
                  onClick={() =>
                    a.can_return
                      ? setGiveBack(giveBack === a.id ? null : a.id)
                      : notify?.(a.return_note || 'این اکانت قابل مرجوع نیست.')
                  }
                  aria-disabled={!a.can_return || undefined}
                  className={`btn-soft mt-2 w-full ${a.can_return ? '' : 'opacity-60'}`}
                >
                  <Undo2 size={16} />
                  مرجوعی اکانت
                </button>
                {!a.can_return && a.return_note && <p className="mt-1 text-xs text-muted">{a.return_note}</p>}
              </>
            )}
            {giveBack === a.id && (
              <ReturnAccount
                account={a}
                coreFetch={coreFetch}
                storeId={storeId}
                notify={notify}
                reload={() => {
                  reload?.();
                  setTick((t) => t + 1);
                }}
                onClose={() => setGiveBack(null)}
              />
            )}
            {renew === a.id && (
              <Renew
                account={a}
                coreFetch={coreFetch}
                storeId={storeId}
                userId={userId}
                pendingAttempts={pendingFor(a)}
                pendingReady={pending.ready}
                onPendingChange={pending.refresh}
                notify={notify}
                reload={() => {
                  reload?.();
                  setTick((t) => t + 1);
                }}
                onClose={() => setRenew(null)}
              />
            )}
          </>
        )}
      />
    </>
  );
}
