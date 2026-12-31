// سفارش‌ها و مرجوعی: the reseller refunds his own sales and decides the account returns of his customers. Core computes every
// amount and enforces the rules; this screen shows the quote before money moves and sends the decision.
import { useCallback, useEffect, useState } from 'react';
import { RotateCcw, Undo2 } from 'lucide-react';
import { Empty, Loading, Modal, fa, fd } from './ui.tsx';
import type { Json, Rec } from './types';

const J = { 'Content-Type': 'application/json' };
const CUR: Rec = { IRT: 'تومان', IRR: 'ریال' };
const money = (n: Json, c: Json) => `${fa(n)} ${CUR[c] || c}`;
const gb = (bytes: Json) => `${fa(Math.round((Number(bytes || 0) / 1024 ** 3) * 100) / 100)} گیگ`;
const card = 'rounded-3xl border border-line bg-surface p-5 shadow-soft';
const ORDER_STATUS: Rec = {
  completed: 'تحویل‌شده',
  provisioning_failed: 'ساخت ناموفق',
  refunded: 'استردادشده',
  partially_refunded: 'استرداد جزئی',
  refund_pending: 'در انتظار استرداد',
  paid: 'در حال ساخت',
  provisioning: 'در حال ساخت',
  manual_review: 'بررسی دستی',
  pending: 'پرداخت‌نشده',
  payment_failed: 'پرداخت ناموفق',
  cancelled: 'لغوشده',
};
const RETURN_STATUS: Rec = {
  pending_admin: 'منتظر تصمیم شما',
  disabling: 'در حال غیرفعال‌سازی',
  refunding: 'برگشت وجه ثبت شد؛ حذف اکانت مانده',
  restoring: 'در حال فعال‌سازی دوباره',
  restore_failed: 'فعال‌سازی دوباره ناموفق',
  refunded: 'تکمیل‌شده',
  rejected: 'ردشده',
  failed: 'ناموفق',
};
const REASON: Rec = {
  not_connecting: 'وصل نمی‌شود',
  slow_speed: 'سرعت پایین',
  wrong_purchase: 'خرید اشتباه',
  other: 'دلیل دیگر',
};

async function failure(r: Json, fallback: string) {
  const d = await r.json().catch(() => ({}));
  return d?.error?.message || fallback;
}

function ReasonBox({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  return (
    <label className="mt-4 block text-sm font-bold">
      {label}
      <textarea
        className="input mt-2 w-full"
        rows={2}
        maxLength={500}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
    </label>
  );
}

function RefundDialog({ order, coreFetch, base, notify, onClose, onDone }: Json) {
  const [quote, setQuote] = useState<Json>(null);
  const [error, setError] = useState('');
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let alive = true;
    coreFetch(`${base}/orders/${order.id}/refund-quote`)
      .then(async (r: Json) => {
        if (!alive) return;
        if (r.ok) setQuote(await r.json());
        else setError(await failure(r, 'محاسبهٔ استرداد ممکن نشد.'));
      })
      .catch(() => alive && setError('ارتباط با سرور برقرار نشد.'));
    return () => {
      alive = false;
    };
  }, [coreFetch, base, order.id]);
  const submit = async () => {
    setBusy(true);
    const r = await coreFetch(`${base}/orders/${order.id}/refund`, {
      method: 'POST',
      headers: J,
      body: JSON.stringify({ reason: reason.trim() }),
    });
    setBusy(false);
    if (!r.ok) return setError(await failure(r, 'استرداد ناموفق بود.'));
    notify('استرداد ثبت شد');
    onDone();
  };
  return (
    <Modal onClose={onClose} title={`استرداد سفارش ${order.number}`}>
      {error && (
        <p role="alert" className="mt-4 text-sm text-danger">
          {error}
        </p>
      )}
      {!quote && !error && <Loading rows={1} />}
      {quote && (
        <>
          <dl className="mt-4 space-y-2 text-sm">
            <div className="flex justify-between gap-3">
              <dt className="text-muted">برگشت به کیف پول مشتری</dt>
              <dd className="font-bold">{money(quote.customer_refund, quote.currency)}</dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-muted">برگشت هزینهٔ عمده به موجودی شما</dt>
              <dd className="font-bold">
                {money(quote.cost_returned, quote.currency)} از {money(quote.reseller_cost, quote.currency)}
              </dd>
            </div>
          </dl>
          <p className="mt-3 text-xs text-muted">{quote.message}</p>
          <p className="mt-2 text-xs text-danger">
            استرداد قابل بازگشت نیست؛ اکانت این سفارش باطل می‌شود (در تمدید، به حالت قبل برمی‌گردد).
          </p>
          <ReasonBox label="دلیل استرداد" value={reason} onChange={setReason} />
          <button className="btn-primary mt-4 w-full" disabled={busy || reason.trim().length < 2} onClick={submit}>
            {busy ? 'در حال ثبت…' : 'استرداد'}
          </button>
        </>
      )}
    </Modal>
  );
}

function RejectDialog({ item, coreFetch, base, notify, onClose, onDone }: Json) {
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    setBusy(true);
    const r = await coreFetch(`${base}/account-returns/${item.id}/reject`, {
      method: 'POST',
      headers: J,
      body: JSON.stringify({ reason: reason.trim() }),
    });
    setBusy(false);
    if (!r.ok) return notify(await failure(r, 'رد درخواست ناموفق بود.'));
    notify('درخواست رد شد');
    onDone();
  };
  return (
    <Modal onClose={onClose} title="رد درخواست مرجوعی">
      <p className="mt-3 text-sm text-muted">اکانت {item.username} دوباره فعال می‌شود و پولی جابه‌جا نمی‌شود.</p>
      <ReasonBox label="دلیل رد" value={reason} onChange={setReason} />
      <button className="btn-primary mt-4 w-full" disabled={busy || reason.trim().length < 2} onClick={submit}>
        {busy ? 'در حال ثبت…' : 'رد درخواست'}
      </button>
    </Modal>
  );
}

function Returns({ coreFetch, base, notify, version, onChanged }: Json) {
  const [rows, setRows] = useState<Json>(null);
  const [failed, setFailed] = useState(false);
  const [rejecting, setRejecting] = useState<Json>(null);
  const [busy, setBusy] = useState('');
  const load = useCallback(() => {
    setFailed(false);
    coreFetch(`${base}/account-returns`)
      .then(async (r: Json) => (r.ok ? setRows(await r.json()) : setFailed(true)))
      .catch(() => setFailed(true));
  }, [coreFetch, base]);
  useEffect(load, [load, version]);
  const act = async (item: Json, action: 'approve' | 'retry') => {
    if (action === 'approve' && !window.confirm(`${money(item.refund_amount, item.currency)} به مشتری برگردد؟`)) return;
    setBusy(item.id);
    const r = await coreFetch(`${base}/account-returns/${item.id}/${action}`, { method: 'POST' });
    setBusy('');
    notify(r.ok ? 'ثبت شد' : await failure(r, 'عملیات ناموفق بود.'));
    load();
    onChanged();
  };
  return (
    <section className={card} aria-label="درخواست‌های مرجوعی">
      <h3 className="mb-3 text-lg font-extrabold">درخواست‌های مرجوعی</h3>
      {failed ? (
        <Empty text="دریافت درخواست‌ها ناموفق بود.">
          <button className="btn-soft btn-pill mt-3" onClick={load}>
            تلاش دوباره
          </button>
        </Empty>
      ) : !rows ? (
        <Loading rows={1} />
      ) : !rows.length ? (
        <Empty text="درخواستی منتظر تصمیم نیست." icon={Undo2} />
      ) : (
        <ul className="space-y-3">
          {rows.map((x: Json) => (
            <li key={x.id} className="rounded-2xl border border-line p-3 text-sm">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0 space-y-1">
                  <b dir="ltr">{x.username}</b>
                  <div className="text-xs text-muted">
                    {x.customer_name || '—'} · سفارش {x.order_number} · {fd(x.requested_at)}
                  </div>
                  <div className="text-xs text-muted">
                    دلیل: {REASON[x.reason] || x.reason} · مصرف {gb(x.used_bytes)} از {gb(x.limit_bytes)} · مرجوعی در
                    بازه: {fa(x.returns_in_window)}
                  </div>
                  <div className="text-xs">
                    برگشت به مشتری: <b>{money(x.refund_amount, x.currency)}</b> · کسر:{' '}
                    {money(x.deducted_amount, x.currency)}
                  </div>
                  <div className="text-xs font-bold">{RETURN_STATUS[x.status] || x.status}</div>
                  {x.error && <div className="text-xs text-danger">{x.error}</div>}
                </div>
                <div className="flex flex-wrap gap-2">
                  {x.status === 'pending_admin' && (
                    <>
                      <button
                        className="btn-primary btn-pill !py-2"
                        disabled={busy === x.id}
                        onClick={() => act(x, 'approve')}
                      >
                        تأیید
                      </button>
                      <button
                        className="btn-soft btn-pill !py-2"
                        disabled={busy === x.id}
                        onClick={() => setRejecting(x)}
                      >
                        رد
                      </button>
                    </>
                  )}
                  {['restore_failed', 'refunding'].includes(x.status) && (
                    <button
                      className="btn-soft btn-pill !py-2"
                      disabled={busy === x.id}
                      onClick={() => act(x, 'retry')}
                    >
                      <RotateCcw size={14} /> تلاش دوباره
                    </button>
                  )}
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}
      {rejecting && (
        <RejectDialog
          item={rejecting}
          coreFetch={coreFetch}
          base={base}
          notify={notify}
          onClose={() => setRejecting(null)}
          onDone={() => {
            setRejecting(null);
            load();
            onChanged();
          }}
        />
      )}
    </section>
  );
}

const PAGE = 30;

export default function ResellerSales({ coreFetch, base, notify }: { coreFetch?: Json; base?: Json; notify?: Json }) {
  const [rows, setRows] = useState<Json>(null);
  const [failed, setFailed] = useState(false);
  const [query, setQuery] = useState('');
  const [applied, setApplied] = useState('');
  const [page, setPage] = useState(0);
  const [refunding, setRefunding] = useState<Json>(null);
  const [version, setVersion] = useState(0);
  const changed = useCallback(() => setVersion((v) => v + 1), []);
  useEffect(() => {
    let alive = true;
    setFailed(false);
    const params = new URLSearchParams({ limit: String(PAGE), offset: String(page * PAGE) });
    if (applied) params.set('q', applied);
    coreFetch(`${base}/orders?${params}`)
      .then(async (r: Json) => {
        if (!alive) return;
        if (r.ok) setRows(await r.json());
        else setFailed(true);
      })
      .catch(() => alive && setFailed(true));
    return () => {
      alive = false;
    };
  }, [coreFetch, base, applied, page, version]);
  return (
    <div className="space-y-4">
      <Returns coreFetch={coreFetch} base={base} notify={notify} version={version} onChanged={changed} />
      <section className={card} aria-label="سفارش‌های فروشگاه">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <h3 className="text-lg font-extrabold">سفارش‌ها</h3>
          <form
            role="search"
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              setPage(0);
              setApplied(query.trim());
            }}
          >
            <input
              className="input"
              aria-label="جستجوی سفارش"
              placeholder="شماره، مشتری یا نام اکانت"
              maxLength={100}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
            <button className="btn-soft btn-pill !py-2" type="submit">
              جستجو
            </button>
          </form>
        </div>
        {failed ? (
          <Empty text="دریافت سفارش‌ها ناموفق بود." />
        ) : !rows ? (
          <Loading rows={2} />
        ) : !rows.length ? (
          <Empty text={applied ? 'سفارشی با این جستجو پیدا نشد.' : 'هنوز سفارشی ثبت نشده است.'} />
        ) : (
          <ul className="divide-y divide-line">
            {rows.map((o: Json) => (
              <li key={o.id} className="flex flex-wrap items-center justify-between gap-3 py-3 text-sm">
                <div className="min-w-0 space-y-1">
                  <b dir="ltr">{o.number}</b>
                  <div className="text-xs text-muted">
                    {o.customer_name || '—'}
                    {o.username ? ` · ${o.username}` : ''} · {o.kind === 'renewal' ? 'تمدید' : 'خرید'} ·{' '}
                    {fd(o.created_at)}
                  </div>
                  <div className="text-xs">
                    {money(o.total, o.currency)} · هزینهٔ عمده {money(o.reseller_cost, o.currency)} ·{' '}
                    <b>{ORDER_STATUS[o.status] || o.status}</b>
                    {o.return_open && <span className="text-danger"> · مرجوعی باز</span>}
                  </div>
                </div>
                {o.refundable && (
                  <button className="btn-soft btn-pill !py-2" onClick={() => setRefunding(o)}>
                    استرداد
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
        {(page > 0 || rows?.length === PAGE) && (
          <div className="mt-3 flex justify-between">
            <button className="btn-soft btn-pill !py-2" disabled={page === 0} onClick={() => setPage((p) => p - 1)}>
              قبلی
            </button>
            <button
              className="btn-soft btn-pill !py-2"
              disabled={!rows || rows.length < PAGE}
              onClick={() => setPage((p) => p + 1)}
            >
              بعدی
            </button>
          </div>
        )}
      </section>
      {refunding && (
        <RefundDialog
          order={refunding}
          coreFetch={coreFetch}
          base={base}
          notify={notify}
          onClose={() => setRefunding(null)}
          onDone={() => {
            setRefunding(null);
            changed();
          }}
        />
      )}
    </div>
  );
}
