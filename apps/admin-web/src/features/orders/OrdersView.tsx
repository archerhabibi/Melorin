import { useMemo, useState } from 'react';
import AttachAccountForm from '../vpn-accounts/AttachAccountForm.tsx';
import { AlertTriangle, CheckCircle2, Hourglass, Package } from 'lucide-react';
import {
  Empty,
  ErrorBar,
  KpiBar,
  Paginator,
  SearchBox,
  SortSelect,
  Stat,
  errText,
  useRows,
} from '../../shared/kit.tsx';
import { typedClient } from '../../api/api.ts';
import { Badge, confirmDialog, promptDialog, sid } from '../../shared/ui.tsx';
import { can } from '../../app/adminAccess.ts';
import {
  Cell2,
  DataGrid,
  PAGE_SIZE,
  ScreenHead,
  Toolbar,
  When,
  downloadCsv,
  indexBy,
  matches,
  money,
  pageOf,
  useCall,
} from '../../shared/dataKit.tsx';
import { AdminOrderRow, Json, Toast } from '../../shared/types.ts';
import { RETRYABLE, CAP, needsAttention, GROUPS, SORTS } from './OrderParts.tsx';
import { OrderDrawer } from './OrderDrawer.tsx';

export default function OrdersView({ api, toast }: { api?: Json; toast: Toast }) {
  const call = useCall(api);
  const orders = useRows<AdminOrderRow>(call, '/api/v1/admin/orders');
  const stores = useRows(call, '/api/v1/admin/stores');
  const users = useRows(call, '/api/v1/admin/users');
  const [group, setGroup] = useState('all');
  const [q, setQ] = useState('');
  const [store, setStore] = useState('all');
  const [sort, setSort] = useState('new');
  const [page, setPage] = useState(0);
  const [selId, setSelId] = useState<Json>(null);
  const [busy, setBusy] = useState(false);
  const [subview, setSubview] = useState<'orders' | 'returns'>('orders');

  const storeMap = useMemo(() => indexBy(stores.rows), [stores.rows]);
  const userMap = useMemo(() => indexBy(users.rows), [users.rows]);
  const loading = orders.rows === null;
  const all = useMemo(() => orders.rows || [], [orders.rows]);

  const storeName = (id: Json) => storeMap[id]?.name || sid(id);
  const who = (id: Json) => userMap[id]?.display_name || userMap[id]?.email || sid(id);
  const mail = (id: Json) => (userMap[id]?.display_name ? userMap[id]?.email : '');

  const counts: Record<string, number | string> = useMemo(() => {
    const c: Record<string, number> = Object.fromEntries(
      Object.keys(GROUPS).map((k) => [k, all.filter(GROUPS[k]).length]),
    );
    const rev: Record<string, number> = {};
    all.filter(GROUPS.done).forEach((o) => {
      rev[o.currency || ''] = (rev[o.currency || ''] || 0) + Number(o.total || 0);
    });
    return {
      ...c,
      revenue: Object.entries(rev)
        .map(([cur, v]) => money(v, cur))
        .join(' · '),
    };
  }, [all]);

  const filtered = useMemo(
    () =>
      all
        .filter(GROUPS[group])
        .filter((o) => store === 'all' || o.store_id === store)
        .filter((o) => matches(q, o.number, who(o.user_id), mail(o.user_id), storeName(o.store_id)))
        .sort(SORTS[sort]),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [all, group, store, q, sort, storeMap, userMap],
  );
  const shown = pageOf(filtered, page);
  const sel = all.find((o) => o.id === selId) || null;

  const reset = (setter: Json) => (v: Json) => {
    setter(v);
    setPage(0);
  };
  const filtersOn = group !== 'all' || store !== 'all' || q.trim() !== '';
  const clear = () => {
    setGroup('all');
    setStore('all');
    setQ('');
    setPage(0);
  };

  const act = async (o: Json, kind: Json, label: Json) => {
    let reason: string | null = '';
    if (kind !== 'retry') {
      reason = await promptDialog(`دلیل ${label} را وارد کنید.`, {
        help: { slug: 'orders', anchor: 'order-drawer' },
        title: 'ثبت دلیل',
      });
      if (reason === null) return;
    }
    if (
      kind === 'refund' &&
      !(await confirmDialog('استرداد این سفارش انجام شود؟ این عملیات مالی است و قابل بازگشت نیست.', {
        help: { slug: 'orders', anchor: 'refund-order' },
        title: `استرداد سفارش ${o.number}`,
        danger: true,
        ok: 'استرداد',
      }))
    )
      return;
    setBusy(true);
    try {
      // typed api-client (same transport rules as authFetch); one literal path per action so the schema checks each body
      const client = typedClient(api.base);
      const params = { params: { path: { order_id: o.id } } };
      const { response: r, error } =
        kind === 'retry'
          ? await client.post('/api/v1/admin/orders/{order_id}/retry', params)
          : kind === 'manual-review'
            ? await client.post('/api/v1/admin/orders/{order_id}/manual-review', { ...params, body: { reason } })
            : await client.post('/api/v1/admin/orders/{order_id}/refund', { ...params, body: { reason } });
      if (r.ok) {
        toast(`${label} ثبت شد`);
        await orders.load();
        setSelId(null);
      } else toast(await errText({ json: async () => error }, `${label} ناموفق بود`)); // the client already consumed the body
    } catch {
      toast('ارتباط با سرور برقرار نشد');
    } finally {
      setBusy(false);
    }
  };

  const exportCsv = () =>
    downloadCsv(
      'orders',
      ['شماره', 'مشتری', 'ایمیل', 'فروشگاه', 'مبلغ', 'ارز', 'وضعیت', 'نیازمند بررسی', 'تاریخ'],
      filtered.map((o) => [
        o.number,
        who(o.user_id),
        userMap[o.user_id]?.email || '',
        storeName(o.store_id),
        o.total,
        o.currency,
        o.status,
        o.needs_review ? 'بله' : 'خیر',
        o.created_at,
      ]),
    );

  const columns = [
    {
      key: 'number',
      label: 'شماره',
      render: (o: AdminOrderRow) => (
        <span className="flex items-center gap-1.5">
          <span className="num font-extrabold" dir="ltr">
            {o.number}
          </span>
          {needsAttention(o) && <AlertTriangle size={14} className="text-[var(--wn)]" aria-label="نیازمند بررسی" />}
        </span>
      ),
    },
    {
      key: 'user',
      label: 'مشتری',
      render: (o: AdminOrderRow) => <Cell2 main={who(o.user_id)} sub={mail(o.user_id)} />,
    },
    {
      key: 'store',
      label: 'فروشگاه',
      render: (o: AdminOrderRow) => <span className="text-[13px]">{storeName(o.store_id)}</span>,
    },
    {
      key: 'total',
      label: 'مبلغ',
      render: (o: AdminOrderRow) => <span className="num font-bold">{money(o.total, o.currency)}</span>,
    },
    { key: 'status', label: 'وضعیت', m: 'head', render: (o: AdminOrderRow) => <Badge s={o.status} /> },
    { key: 'at', label: 'ثبت', render: (o: AdminOrderRow) => <When v={o.created_at} /> },
  ];

  return (
    <div className="space-y-4">
      <ScreenHead
        title={subview === 'orders' ? 'سفارش‌ها' : 'مرجوعی اکانت‌ها'}
        count={subview === 'orders' ? all.length : undefined}
        hint={
          subview === 'orders'
            ? 'همه سفارش‌های فروشگاه‌ها؛ برای مشاهده جزئیات و اقدام، روی هر سفارش بزنید.'
            : 'درخواست‌های مرجوعی مشتریان، تأیید مدیر و عملیات بازیابی اکانت.'
        }
        onRefresh={subview === 'orders' ? orders.load : undefined}
        busy={loading}
        onExport={subview === 'orders' ? exportCsv : undefined}
        exportDisabled={!filtered.length}
      />
      <div
        className="flex gap-2 rounded-xl border border-line bg-surface2 p-1"
        role="tablist"
        aria-label="بخش سفارش‌ها"
      >
        <button
          role="tab"
          aria-selected={subview === 'orders'}
          className={`flex-1 rounded-lg px-3 py-2 text-xs font-bold ${subview === 'orders' ? 'bg-surface text-ink shadow-sm' : 'text-muted'}`}
          onClick={() => setSubview('orders')}
        >
          سفارش‌ها
        </button>
        <button
          role="tab"
          aria-selected={subview === 'returns'}
          className={`flex-1 rounded-lg px-3 py-2 text-xs font-bold ${subview === 'returns' ? 'bg-surface text-ink shadow-sm' : 'text-muted'}`}
          onClick={() => setSubview('returns')}
        >
          مرجوعی اکانت‌ها
        </button>
      </div>
      {subview === 'returns' ? (
        <AccountReturnsPanel
          api={api}
          toast={toast}
          canReview={can(api?.perms as string[] | undefined, 'payments', true)}
        />
      ) : (
        <>
          <KpiBar cols={4}>
            <Stat
              Icon={Package}
              tone="in"
              label="همه سفارش‌ها"
              value={counts.all}
              active={group === 'all'}
              onClick={() => reset(setGroup)('all')}
            />
            <Stat
              Icon={CheckCircle2}
              tone="ok"
              label="تکمیل‌شده"
              value={counts.done}
              sub={counts.revenue || undefined}
              active={group === 'done'}
              onClick={() => reset(setGroup)(group === 'done' ? 'all' : 'done')}
            />
            <Stat
              Icon={Hourglass}
              tone="in"
              label="در جریان"
              value={counts.progress}
              active={group === 'progress'}
              onClick={() => reset(setGroup)(group === 'progress' ? 'all' : 'progress')}
            />
            <Stat
              Icon={AlertTriangle}
              tone={counts.attention ? 'wn' : 'mu'}
              label="نیازمند توجه"
              value={counts.attention}
              sub={counts.closed ? `${counts.closed.toLocaleString('fa-IR')} لغو/مسترد` : undefined}
              active={group === 'attention'}
              onClick={() => reset(setGroup)(group === 'attention' ? 'all' : 'attention')}
            />
          </KpiBar>
          <Toolbar>
            <SearchBox
              value={q}
              onChange={reset(setQ)}
              hotkey
              label="جستجوی سفارش"
              placeholder="شماره سفارش، نام یا ایمیل مشتری، فروشگاه…"
            />
            <select
              aria-label="فیلتر فروشگاه"
              className="inp !w-auto !py-2 !text-xs font-bold"
              value={store}
              onChange={(e) => reset(setStore)(e.target.value)}
            >
              <option value="all">همه فروشگاه‌ها</option>
              {(stores.rows || []).map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
            <SortSelect
              value={sort}
              onChange={reset(setSort)}
              options={[
                ['new', 'جدیدترین'],
                ['old', 'قدیمی‌ترین'],
                ['high', 'بیشترین مبلغ'],
              ]}
            />
            {filtersOn && (
              <button className="btn btn-g !py-2 !text-xs" onClick={clear}>
                پاک‌کردن فیلترها
              </button>
            )}
          </Toolbar>
          {orders.failed && <ErrorBar onRetry={orders.load}>دریافت سفارش‌ها ناموفق بود.</ErrorBar>}
          <DataGrid
            caption="فهرست سفارش‌ها"
            columns={columns}
            rows={shown}
            loading={loading}
            onRowClick={(o: AdminOrderRow) => setSelId(o.id)}
            emptyNode={
              <Empty
                Icon={Package}
                title={filtersOn ? 'سفارشی با این فیلتر پیدا نشد' : 'هنوز سفارشی ثبت نشده'}
                text={
                  filtersOn
                    ? 'جستجو یا فیلترها را تغییر دهید.'
                    : 'با اولین خرید مشتری، سفارش در این فهرست نمایش داده می‌شود.'
                }
              >
                {filtersOn && (
                  <button className="btn btn-g" onClick={clear}>
                    نمایش همه سفارش‌ها
                  </button>
                )}
              </Empty>
            }
          />
          <Paginator page={page} setPage={setPage} total={filtered.length} pageSize={PAGE_SIZE} />
          {all.length >= CAP && (
            <p className="text-center text-[11px] text-[var(--mu)]">
              فقط {CAP.toLocaleString('fa-IR')} سفارش اخیر نمایش داده می‌شود؛ برای تاریخچه کامل از «خروجی CSV سفارش‌ها»
              در پالت فرمان (Ctrl+K) استفاده کنید.
            </p>
          )}
          {sel && (
            <OrderDrawer
              o={sel}
              busy={busy}
              customer={who(sel.user_id)}
              email={userMap[sel.user_id]?.email}
              store={storeName(sel.store_id)}
              onClose={() => setSelId(null)}
              act={act}
              attach={
                RETRYABLE.includes(sel.status) && sel.kind !== 'renewal' ? (
                  <AttachAccountForm
                    call={call}
                    orderId={sel.id}
                    toast={toast}
                    onDone={async () => {
                      await orders.load();
                      setSelId(null);
                    }}
                  />
                ) : null
              }
            />
          )}
        </>
      )}
    </div>
  );
}

type AccountReturnRow = {
  id: string;
  status: string;
  reason: string;
  automatic: boolean;
  customer_name: string;
  username: string;
  order_number: string;
  gross_paid: number;
  refund_amount: number;
  deducted_amount: number;
  currency: string;
  used_bytes: number;
  limit_bytes: number;
  returns_in_window: number;
  requested_at: string;
  error?: string | null;
};

function AccountReturnsPanel({ api, toast, canReview }: { api?: Json; toast: Toast; canReview: boolean }) {
  const call = useCall(api);
  const rows = useRows<AccountReturnRow>(call, '/api/v1/admin/account-returns');
  const [busyId, setBusyId] = useState<string | null>(null);
  const reasonLabel: Record<string, string> = {
    not_connecting: 'وصل نشد',
    slow_speed: 'سرعت کم',
    wrong_purchase: 'اشتباه خرید',
    other: 'سایر',
  };
  const act = async (row: AccountReturnRow, action: 'approve' | 'reject' | 'retry') => {
    let reason: string | null = null;
    if (
      action === 'approve' &&
      !(await confirmDialog('مرجوعی تأیید شود؟ مبلغ محاسبه‌شده به کیف پول مشتری و سهم نماینده مسترد می‌شود.', {
        title: `تأیید مرجوعی ${row.order_number}`,
        ok: 'تأیید مرجوعی',
        danger: true,
        help: { slug: 'orders', anchor: 'account-return-policy' },
      }))
    )
      return;
    if (action === 'reject') {
      reason = await promptDialog('دلیل رد درخواست را وارد کنید.', {
        title: 'رد مرجوعی',
        help: { slug: 'orders', anchor: 'account-return-policy' },
      });
      if (reason === null) return;
    }
    setBusyId(row.id);
    try {
      const path = `/api/v1/admin/account-returns/${row.id}/${action}`;
      const r = await call(
        path,
        action === 'reject'
          ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ reason }) }
          : { method: 'POST' },
      );
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d?.error?.message || d?.detail?.message || 'عملیات ناموفق بود');
      toast(
        action === 'approve'
          ? 'مرجوعی تأیید شد؛ حذف اکانت در حال تکمیل است.'
          : action === 'reject'
            ? 'درخواست رد و بازیابی اکانت آغاز شد.'
            : 'تلاش مجدد در صف قرار گرفت.',
      );
      await rows.load();
    } catch (e: Json) {
      toast(e?.message || 'ارتباط با سرور برقرار نشد');
    } finally {
      setBusyId(null);
    }
  };
  const gb = (n: number) => `${(Number(n || 0) / 1024 ** 3).toFixed(2)} GB`;
  const columns = [
    {
      key: 'customer',
      label: 'مشتری / اکانت',
      render: (r: AccountReturnRow) => <Cell2 main={r.customer_name} sub={r.username} />,
    },
    {
      key: 'order',
      label: 'سفارش',
      render: (r: AccountReturnRow) => <span className="num font-bold">{r.order_number}</span>,
    },
    {
      key: 'refund',
      label: 'برگشت / کسر',
      render: (r: AccountReturnRow) => (
        <Cell2 main={money(r.refund_amount, r.currency)} sub={`کسر: ${money(r.deducted_amount, r.currency)}`} />
      ),
    },
    {
      key: 'usage',
      label: 'مصرف نهایی',
      render: (r: AccountReturnRow) => <Cell2 main={gb(r.used_bytes)} sub={`از ${gb(r.limit_bytes)}`} />,
    },
    {
      key: 'count',
      label: 'مرجوعی در بازه',
      render: (r: AccountReturnRow) => (
        <span className="num font-extrabold">{r.returns_in_window.toLocaleString('fa-IR')}</span>
      ),
    },
    { key: 'reason', label: 'دلیل', render: (r: AccountReturnRow) => reasonLabel[r.reason] || r.reason },
    { key: 'status', label: 'وضعیت', render: (r: AccountReturnRow) => <Badge s={r.status} /> },
    { key: 'at', label: 'درخواست', render: (r: AccountReturnRow) => <When v={r.requested_at} /> },
    {
      key: 'actions',
      label: 'اقدام',
      render: (r: AccountReturnRow) => (
        <div className="flex flex-wrap gap-1">
          {canReview && r.status === 'pending_admin' && (
            <>
              <button
                disabled={busyId === r.id}
                className="btn btn-g !px-2 !py-1 text-[11px]"
                onClick={() => act(r, 'approve')}
              >
                تأیید
              </button>
              <button
                disabled={busyId === r.id}
                className="btn btn-d !px-2 !py-1 text-[11px]"
                onClick={() => act(r, 'reject')}
              >
                رد
              </button>
            </>
          )}
          {canReview && ['restore_failed', 'refunding'].includes(r.status) && (
            <button
              disabled={busyId === r.id}
              className="btn btn-g !px-2 !py-1 text-[11px]"
              onClick={() => act(r, 'retry')}
            >
              تلاش مجدد
            </button>
          )}
          {!canReview && ['pending_admin', 'restore_failed', 'refunding'].includes(r.status) && (
            <span className="text-[10px] text-muted">نیازمند دسترسی مالی</span>
          )}
          {busyId === r.id && <span className="text-[10px] text-muted">در حال انجام…</span>}
        </div>
      ),
    },
  ];
  return (
    <div className="space-y-3">
      <ScreenHead
        title="صف مرجوعی اکانت‌ها"
        count={(rows.rows || []).length}
        hint="شمارنده مرجوعی هر مشتری فقط برای مدیر نمایش داده می‌شود."
        onRefresh={rows.load}
        busy={rows.rows === null}
      />
      {rows.failed && <ErrorBar onRetry={rows.load}>دریافت درخواست‌های مرجوعی ناموفق بود.</ErrorBar>}
      <DataGrid
        caption="درخواست‌های مرجوعی اکانت"
        columns={columns}
        rows={rows.rows || []}
        loading={rows.rows === null}
        emptyNode={
          <Empty
            Icon={Package}
            title="درخواست مرجوعی بازی وجود ندارد"
            text="درخواست‌های نیازمند بررسی یا عملیات ناموفق در این فهرست ظاهر می‌شوند."
          />
        }
      />
      {(rows.rows || []).some((r) => r.error) && (
        <div className="rounded-xl border border-line bg-surface2 p-3 text-xs text-muted">
          برای موارد دارای خطا، جزئیات فنی در سوابق عملیات ثبت شده است. خطاهای بازیابی و حذف از همین صف قابل تلاش مجدد
          هستند.
        </div>
      )}
    </div>
  );
}

export { OrderFlow } from './OrderParts.tsx';
