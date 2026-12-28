// Users screen — KPI filters, search, sorting and a detail drawer (incl. the stores a user owns).
// Data: GET /api/v1/admin/users and /stores; Main Store wallet adjustments are permission-gated.
import { useEffect, useMemo, useState } from 'react';
import { MinusCircle, PlusCircle, ShieldCheck, Store, UserCheck, UserX, Users, Wallet } from 'lucide-react';
import {
  Drawer,
  Empty,
  ErrorBar,
  KpiBar,
  Paginator,
  SearchBox,
  SortSelect,
  Stat,
  tint,
  useRows,
} from '../../shared/kit.tsx';
import { Badge, confirmDialog, dt, promptDialog } from '../../shared/ui.tsx';
import {
  Avatar,
  Cell2,
  DataGrid,
  Facts,
  PAGE_SIZE,
  ScreenHead,
  Toolbar,
  When,
  downloadCsv,
  matches,
  money,
  pageOf,
  useCall,
} from '../../shared/dataKit.tsx';
import type { Json, Rec, Toast } from '../../shared/types.ts';
import { can } from '../../app/adminAccess.ts';

const CAP = 500;
const FILTERS: Rec = {
  all: () => true,
  active: (u: Json) => u.is_active,
  inactive: (u: Json) => !u.is_active,
  admin: (u: Json) => u.is_super_admin,
};
const SORTS: Rec = {
  new: (a: Json, b: Json) => String(b.created_at).localeCompare(String(a.created_at)),
  old: (a: Json, b: Json) => String(a.created_at).localeCompare(String(b.created_at)),
  name: (a: Json, b: Json) =>
    String(a.display_name || a.email || '').localeCompare(String(b.display_name || b.email || ''), 'fa'),
};
const title = (u: Json) => u.display_name || u.email || 'بدون نام';

const Role = ({ u }: { u?: Json }) =>
  u.is_super_admin ? (
    <span className="badge b-in">
      <ShieldCheck size={12} />
      ادمین کل
    </span>
  ) : (
    <span className="badge b-mu">کاربر</span>
  );

export default function UsersView({ api, toast }: { api?: Json; toast?: Toast }) {
  const call = useCall(api);
  const users = useRows(call, '/api/v1/admin/users');
  const stores = useRows(call, '/api/v1/admin/stores');
  const [filter, setFilter] = useState('all');
  const [q, setQ] = useState('');
  const [sort, setSort] = useState('new');
  const [page, setPage] = useState(0);
  const [selId, setSelId] = useState<Json>(null);

  const loading = users.rows === null;
  const all = useMemo(() => users.rows || [], [users.rows]);
  const owned = useMemo(() => {
    const m: Rec = {};
    (stores.rows || []).forEach((s) => {
      if (s.owner_user_id) (m[s.owner_user_id] ||= []).push(s);
    });
    return m;
  }, [stores.rows]);

  const counts = useMemo(
    () => Object.fromEntries(Object.keys(FILTERS).map((k) => [k, all.filter(FILTERS[k]).length])),
    [all],
  );
  const filtered = useMemo(
    () =>
      all
        .filter(FILTERS[filter])
        .filter((u) => matches(q, u.email, u.display_name))
        .sort(SORTS[sort]),
    [all, filter, q, sort],
  );
  const shown = pageOf(filtered, page);
  const sel = all.find((u) => u.id === selId) || null;
  const reset = (setter: Json) => (v: Json) => {
    setter(v);
    setPage(0);
  };
  const toggle = (k: Json) => reset(setFilter)(filter === k ? 'all' : k);
  const filtersOn = filter !== 'all' || q.trim() !== '';

  const exportCsv = () =>
    downloadCsv(
      'users',
      ['نام', 'ایمیل', 'فعال', 'ادمین کل', 'تعداد فروشگاه', 'تاریخ عضویت'],
      filtered.map((u) => [
        u.display_name || '',
        u.email || '',
        u.is_active ? 'بله' : 'خیر',
        u.is_super_admin ? 'بله' : 'خیر',
        (owned[u.id] || []).length,
        u.created_at,
      ]),
    );

  const columns = [
    {
      key: 'user',
      label: 'کاربر',
      render: (u: Json) => (
        <span className="flex items-center gap-2.5">
          <Avatar name={title(u)} tone={u.is_super_admin ? 'ac' : 'in'} />
          <Cell2 main={title(u)} sub={u.display_name ? u.email : ''} dir="auto" />
        </span>
      ),
    },
    { key: 'role', label: 'نقش', render: (u: Json) => <Role u={u} /> },
    {
      key: 'status',
      label: 'وضعیت',
      m: 'head',
      render: (u: Json) => <Badge s={u.is_active ? 'active' : 'disabled'} />,
    },
    {
      key: 'stores',
      label: 'فروشگاه‌ها',
      render: (u: Json) => {
        const n = (owned[u.id] || []).length;
        return n ? (
          <span className="num inline-flex items-center gap-1 text-[13px] font-bold">
            <Store size={13} className="text-[var(--mu)]" />
            {n.toLocaleString('fa-IR')}
          </span>
        ) : (
          <span className="text-[var(--mu)]">—</span>
        );
      },
    },
    { key: 'at', label: 'عضویت', render: (u: Json) => <When v={u.created_at} /> },
  ];

  return (
    <div className="space-y-4">
      <ScreenHead
        title="کاربران"
        count={all.length}
        hint="حساب‌های ثبت‌شده در پلتفرم؛ برای دیدن جزئیات و فروشگاه‌های هر کاربر روی ردیف بزنید."
        onRefresh={users.load}
        busy={loading}
        onExport={exportCsv}
        exportDisabled={!filtered.length}
      />
      <KpiBar cols={4}>
        <Stat
          Icon={Users}
          tone="in"
          label="همه کاربران"
          value={counts.all}
          active={filter === 'all'}
          onClick={() => reset(setFilter)('all')}
        />
        <Stat
          Icon={UserCheck}
          tone="ok"
          label="فعال"
          value={counts.active}
          active={filter === 'active'}
          onClick={() => toggle('active')}
        />
        <Stat
          Icon={UserX}
          tone={counts.inactive ? 'bd' : 'mu'}
          label="غیرفعال"
          value={counts.inactive}
          active={filter === 'inactive'}
          onClick={() => toggle('inactive')}
        />
        <Stat
          Icon={ShieldCheck}
          tone="in"
          label="ادمین کل"
          value={counts.admin}
          active={filter === 'admin'}
          onClick={() => toggle('admin')}
        />
      </KpiBar>
      <Toolbar>
        <SearchBox value={q} onChange={reset(setQ)} hotkey label="جستجوی کاربر" placeholder="نام یا ایمیل…" />
        <SortSelect
          value={sort}
          onChange={reset(setSort)}
          options={[
            ['new', 'جدیدترین'],
            ['old', 'قدیمی‌ترین'],
            ['name', 'نام (الفبا)'],
          ]}
        />
        {filtersOn && (
          <button
            className="btn btn-g !py-2 !text-xs"
            onClick={() => {
              setFilter('all');
              setQ('');
              setPage(0);
            }}
          >
            پاک‌کردن فیلترها
          </button>
        )}
      </Toolbar>
      {users.failed && <ErrorBar onRetry={users.load}>دریافت کاربران ناموفق بود.</ErrorBar>}
      <DataGrid
        caption="فهرست کاربران"
        columns={columns}
        rows={shown}
        loading={loading}
        onRowClick={(u: Json) => setSelId(u.id)}
        emptyNode={
          <Empty
            Icon={Users}
            title={filtersOn ? 'کاربری با این فیلتر پیدا نشد' : 'هنوز کاربری ثبت‌نام نکرده'}
            text={
              filtersOn
                ? 'عبارت جستجو یا فیلترها را تغییر دهید.'
                : 'کاربران پس از اولین ورود یا ثبت‌نام اینجا نمایش داده می‌شوند.'
            }
          />
        }
      />
      <Paginator page={page} setPage={setPage} total={filtered.length} pageSize={PAGE_SIZE} />
      {all.length >= CAP && (
        <p className="text-center text-[11px] text-[var(--mu)]">
          فقط {CAP.toLocaleString('fa-IR')} کاربر اخیر نمایش داده می‌شود.
        </p>
      )}
      {sel && (
        <UserDrawer
          u={sel}
          stores={owned[sel.id] || []}
          api={api}
          toast={toast}
          canAdjust={can(api?.perms as string[] | undefined, 'payments', true)}
          onClose={() => setSelId(null)}
        />
      )}
    </div>
  );
}

function UserDrawer({
  u,
  stores,
  api,
  toast,
  canAdjust,
  onClose,
}: {
  u?: Json;
  stores?: Json;
  api?: Json;
  toast?: Toast;
  canAdjust: boolean;
  onClose?: Json;
}) {
  const call = useCall(api);
  const notify = toast || (() => undefined);
  const [wallet, setWallet] = useState<Json>(null);
  const [walletState, setWalletState] = useState('loading');
  const [walletBusy, setWalletBusy] = useState(false);

  const loadWallet = async () => {
    setWalletState('loading');
    try {
      const r = await call(`/api/v1/admin/users/${u.id}/wallet`);
      if (!r.ok) {
        setWalletState(r.status === 404 ? 'not-member' : 'error');
        return;
      }
      setWallet(await r.json());
      setWalletState('ready');
    } catch {
      setWalletState('error');
    }
  };

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const r = await call(`/api/v1/admin/users/${u.id}/wallet`);
        if (!alive) return;
        if (!r.ok) {
          setWalletState(r.status === 404 ? 'not-member' : 'error');
          return;
        }
        setWallet(await r.json());
        setWalletState('ready');
      } catch {
        if (alive) setWalletState('error');
      }
    })();
    return () => {
      alive = false;
    };
  }, [call, u.id]);

  const adjustWallet = async (direction: 1 | -1) => {
    const raw = await promptDialog('مبلغ را در واحد پول فروشگاه اصلی وارد کنید. فقط عدد مثبت بنویسید.', {
      title: direction > 0 ? 'شارژ دستی کیف پول' : 'کسر دستی از کیف پول',
      ok: 'مرحله بعد',
      help: { slug: 'users', anchor: 'user-drawer' },
    });
    if (raw === null) return;
    const normalised = raw.replace(/[۰-۹]/g, (d) => String('۰۱۲۳۴۵۶۷۸۹'.indexOf(d))).replace(/[٬,\s]/g, '');
    const amount = Number(normalised);
    if (!Number.isSafeInteger(amount) || amount <= 0) {
      notify('مبلغ باید یک عدد صحیح مثبت باشد.');
      return;
    }
    const reason = await promptDialog('دلیل این تغییر موجودی را وارد کنید.', {
      title: 'ثبت دلیل عملیات مالی',
      ok: 'ادامه',
      help: { slug: 'users', anchor: 'user-drawer' },
    });
    if (reason === null) return;
    const signedAmount = direction * amount;
    if (
      !(await confirmDialog(
        `${money(amount, wallet?.currency)} ${direction > 0 ? 'به کیف پول اضافه' : 'از کیف پول کسر'} شود؟\nدلیل: ${reason}`,
        {
          title: 'تأیید عملیات مالی',
          danger: direction < 0,
          ok: direction > 0 ? 'شارژ کیف پول' : 'کسر موجودی',
          help: { slug: 'users', anchor: 'user-drawer' },
        },
      ))
    )
      return;
    setWalletBusy(true);
    try {
      const idempotencyKey =
        globalThis.crypto?.randomUUID?.() || `admin-${Date.now()}-${Math.random().toString(36).slice(2)}`;
      const r = await call(`/api/v1/admin/users/${u.id}/wallet`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ amount: signedAmount, reason, idempotency_key: idempotencyKey }),
      });
      if (!r.ok) {
        const body = await r.json().catch(() => null);
        notify(body?.error?.message || body?.detail || 'تغییر موجودی ناموفق بود.');
        return;
      }
      const result = await r.json();
      setWallet((current: Json) => ({ ...current, balance: result.balance, currency: result.currency }));
      notify(direction > 0 ? 'کیف پول با موفقیت شارژ شد.' : 'موجودی کیف پول با موفقیت کسر شد.');
    } catch {
      notify('ارتباط با سرور برقرار نشد. وضعیت کیف پول را دوباره بررسی کنید.');
    } finally {
      setWalletBusy(false);
    }
  };

  return (
    <Drawer
      help={{ slug: 'users', anchor: 'user-drawer' }}
      title={title(u)}
      subtitle={u.display_name ? u.email : undefined}
      icon={<Avatar name={title(u)} tone={u.is_super_admin ? 'ac' : 'in'} size={40} />}
      onClose={onClose}
    >
      <div className="card flex flex-wrap items-center gap-2 p-4">
        <Badge s={u.is_active ? 'active' : 'disabled'} />
        <Role u={u} />
      </div>
      <Facts
        items={[
          { label: 'نام نمایشی', value: u.display_name },
          { label: 'ایمیل', value: u.email, ltr: true, copy: true },
          { label: 'تاریخ عضویت', value: dt(u.created_at) },
          { label: 'شناسه کاربر', value: u.id, ltr: true, copy: true },
        ]}
      />
      <section className="card space-y-3 p-4">
        <h3 className="flex items-center gap-2 text-[13px] font-extrabold">
          <span className="tile h-8 w-8" style={tint('ok')}>
            <Wallet size={15} />
          </span>
          کیف پول فروشگاه اصلی
        </h3>
        {walletState === 'loading' ? <p className="text-xs text-[var(--mu)]">در حال دریافت موجودی…</p> : null}
        {walletState === 'not-member' ? (
          <p className="text-xs text-[var(--mu)]">این کاربر مشتری فعال فروشگاه اصلی نیست.</p>
        ) : null}
        {walletState === 'error' ? (
          <div className="flex items-center justify-between gap-2 text-xs">
            <span className="text-[var(--mu)]">دریافت موجودی ناموفق بود.</span>
            <button className="btn btn-g !py-1.5" onClick={loadWallet}>
              تلاش دوباره
            </button>
          </div>
        ) : null}
        {walletState === 'ready' ? (
          <>
            <div className="rounded-xl bg-[var(--sf2)] px-3 py-3">
              <span className="block text-[11px] text-[var(--mu)]">موجودی فعلی</span>
              <strong className="num mt-1 block text-xl">{money(wallet?.balance, wallet?.currency)}</strong>
            </div>
            {canAdjust ? (
              <div className="flex flex-wrap gap-2">
                <button className="btn btn-p" disabled={walletBusy} onClick={() => adjustWallet(1)}>
                  <PlusCircle size={15} />
                  شارژ دستی
                </button>
                <button className="btn btn-g" disabled={walletBusy} onClick={() => adjustWallet(-1)}>
                  <MinusCircle size={15} />
                  کسر دستی
                </button>
              </div>
            ) : (
              <p className="text-[11px] text-[var(--mu)]">برای تغییر موجودی، دسترسی نوشتن در بخش مالی لازم است.</p>
            )}
          </>
        ) : null}
      </section>
      <section className="card p-4">
        <h3 className="mb-3 flex items-center gap-2 text-[13px] font-extrabold">
          <span className="tile h-8 w-8" style={tint('in')}>
            <Store size={15} />
          </span>
          فروشگاه‌های این کاربر
        </h3>
        {stores.length ? (
          <ul className="space-y-2">
            {stores.map((s: Json) => (
              <li
                key={s.id}
                className="flex items-center justify-between gap-3 rounded-xl bg-[var(--sf2)] px-3 py-2 text-sm"
              >
                <span className="min-w-0">
                  <b className="block truncate">{s.name}</b>
                  <span className="block truncate text-[11px] text-[var(--mu)]" dir="ltr">
                    {s.slug}
                  </span>
                </span>
                <Badge s={s.status} />
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-xs text-[var(--mu)]">این کاربر مالک هیچ فروشگاهی نیست.</p>
        )}
      </section>
    </Drawer>
  );
}
