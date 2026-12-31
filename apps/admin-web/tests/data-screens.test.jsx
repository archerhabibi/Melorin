import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import OrdersView from '../src/features/orders/OrdersView.tsx';
import VpnAccountsView from '../src/features/vpn-accounts/VpnAccountsView.tsx';
import UsersView from '../src/features/customers/UsersView.tsx';
import StoresView from '../src/features/stores/StoresView.tsx';
import AuditView from '../src/features/settings/AuditView.tsx';
import { DialogHost } from '../src/shared/ui.tsx';
import { csvCell, fmtBytes, matches, relTime } from '../src/shared/dataKit.tsx';

const json = (body, status = 200, headers = {}) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json', ...headers } });
const api = { base: 'http://core.test' };

const USERS = [
  {
    id: 'u1',
    email: 'ali@example.com',
    display_name: 'علی رضایی',
    is_active: true,
    is_super_admin: true,
    created_at: '2026-01-02T10:00:00Z',
  },
  {
    id: 'u2',
    email: 'sara@example.com',
    display_name: null,
    is_active: false,
    is_super_admin: false,
    created_at: '2026-02-03T10:00:00Z',
  },
];
const STORES = [
  {
    id: 's1',
    name: 'ملورین',
    slug: 'melorin',
    kind: 'main',
    status: 'active',
    currency: 'IRT',
    owner_user_id: 'u1',
    domain: 'melorin.example',
    parent_store_id: null,
    bot_username: 'melorin_bot',
  },
  {
    id: 's2',
    name: 'نماینده الف',
    slug: 'rep-a',
    kind: 'reseller',
    status: 'suspended',
    currency: 'IRT',
    owner_user_id: 'u2',
    domain: null,
    parent_store_id: 's1',
    bot_username: null,
  },
];
const ORDERS = [
  {
    id: 'o1',
    number: 'ORD-1001',
    user_id: 'u1',
    store_id: 's1',
    status: 'completed',
    total: 150000,
    currency: 'IRT',
    needs_review: false,
    created_at: '2026-03-01T10:00:00Z',
  },
  {
    id: 'o2',
    number: 'ORD-1002',
    user_id: 'u2',
    store_id: 's2',
    status: 'provisioning_failed',
    total: 90000,
    currency: 'IRT',
    needs_review: true,
    created_at: '2026-03-02T10:00:00Z',
  },
  {
    id: 'o3',
    number: 'ORD-1003',
    user_id: 'u1',
    store_id: 's1',
    status: 'refunded',
    total: 50000,
    currency: 'IRT',
    needs_review: false,
    created_at: '2026-03-03T10:00:00Z',
  },
];

function mockFetch(extra = {}) {
  const calls = [];
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, o = {}) => {
    const path = String(url).replace(/^https?:\/\/[^/]+/, '');
    calls.push([o.method || 'GET', path, o.body]);
    if (extra[path.split('?')[0]]) return extra[path.split('?')[0]](path, o);
    if (/^\/api\/v1\/admin\/users\/[^/]+\/wallet$/.test(path)) return json({ balance: 125000, currency: 'IRT' });
    if (path.startsWith('/api/v1/admin/users')) return json(USERS);
    if (path.startsWith('/api/v1/admin/stores')) return json(STORES);
    if (path.startsWith('/api/v1/admin/orders') && (o.method || 'GET') === 'GET') return json(ORDERS);
    if (path.startsWith('/api/v1/admin/audit')) return json([]);
    return json({ ok: true });
  });
  return calls;
}

afterEach(() => vi.restoreAllMocks());

describe('dataKit helpers', () => {
  it('formats bytes in Persian units', () => {
    expect(fmtBytes(0)).toContain('بایت');
    expect(fmtBytes(5 * 1024 ** 3)).toContain('گیگابایت');
  });
  it('neutralises spreadsheet formulas in CSV cells and escapes quotes', () => {
    expect(csvCell('=SUM(A1)')).toBe(`"'=SUM(A1)"`);
    expect(csvCell('@x')).toBe(`"'@x"`);
    expect(csvCell('a"b')).toBe('"a""b"');
    expect(csvCell(null)).toBe('""');
  });
  it('matches ignoring case and Persian digits', () => {
    expect(matches('۱۰۰۱', 'ORD-1001')).toBe(true);
    expect(matches('SARA', 'sara@example.com')).toBe(true);
    expect(matches('zzz', 'abc', null)).toBe(false);
    expect(matches('', 'anything')).toBe(true);
  });
  it('returns an empty string for an unparsable date', () => {
    expect(relTime('not-a-date')).toBe('');
  });
});

describe('orders screen', () => {
  it('shows customer and store names instead of raw ids and filters by KPI', async () => {
    mockFetch();
    render(<OrdersView api={api} toast={vi.fn()} />);
    expect(await screen.findByText('ORD-1001')).toBeInTheDocument();
    expect(screen.getAllByText('علی رضایی').length).toBeGreaterThan(0);
    expect(screen.getAllByText('نماینده الف').length).toBeGreaterThan(0);
    await userEvent.click(screen.getByRole('button', { name: /نیازمند توجه/ }));
    expect(screen.getByText('ORD-1002')).toBeInTheDocument();
    expect(screen.queryByText('ORD-1001')).not.toBeInTheDocument();
  });

  it('searches by order number', async () => {
    mockFetch();
    render(<OrdersView api={api} toast={vi.fn()} />);
    await screen.findByText('ORD-1001');
    await userEvent.type(screen.getByLabelText('جستجوی سفارش'), '1003');
    expect(screen.getByText('ORD-1003')).toBeInTheDocument();
    expect(screen.queryByText('ORD-1001')).not.toBeInTheDocument();
  });

  it('offers only the actions the state machine allows', async () => {
    mockFetch();
    render(<OrdersView api={api} toast={vi.fn()} />);
    await userEvent.click(await screen.findByText('ORD-1002')); // provisioning_failed
    let dlg = await screen.findByRole('dialog');
    expect(within(dlg).getByRole('button', { name: /تلاش مجدد/ })).toBeInTheDocument();
    expect(within(dlg).getByRole('button', { name: /بررسی دستی/ })).toBeInTheDocument();
    expect(within(dlg).getByRole('button', { name: /استرداد/ })).toBeInTheDocument();
    await userEvent.click(within(dlg).getByRole('button', { name: 'بستن' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    await userEvent.click(screen.getByText('ORD-1003')); // refunded → nothing allowed
    dlg = await screen.findByRole('dialog');
    expect(within(dlg).queryByRole('button', { name: /تلاش مجدد/ })).not.toBeInTheDocument();
    expect(within(dlg).queryByRole('button', { name: /استرداد/ })).not.toBeInTheDocument();
    expect(within(dlg).getByText(/اقدام دستی برای این سفارش مجاز نیست/)).toBeInTheDocument();
  });

  it('retry posts to the retry endpoint and reports success', async () => {
    const calls = mockFetch();
    const toast = vi.fn();
    render(
      <>
        <OrdersView api={api} toast={toast} />
        <DialogHost />
      </>,
    );
    await userEvent.click(await screen.findByText('ORD-1002'));
    await userEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: /تلاش مجدد/ }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('تلاش مجدد ثبت شد'));
    expect(calls.some(([m, p]) => m === 'POST' && p === '/api/v1/admin/orders/o2/retry')).toBe(true);
  });

  it('shows the server message when an action is refused', async () => {
    mockFetch({
      '/api/v1/admin/orders/o2/retry': () => json({ error: { message: 'این سفارش قابل تلاش مجدد نیست.' } }, 409),
    });
    const toast = vi.fn();
    render(<OrdersView api={api} toast={toast} />);
    await userEvent.click(await screen.findByText('ORD-1002'));
    await userEvent.click(within(await screen.findByRole('dialog')).getByRole('button', { name: /تلاش مجدد/ }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('این سفارش قابل تلاش مجدد نیست.'));
  });
});

describe('VPN accounts screen', () => {
  const ACC = (n, over = {}) => ({
    id: `a${n}`,
    user_id: 'u1',
    customer_name: 'علی رضایی',
    store_id: 's1',
    username: `acct-${n}`,
    status: 'active',
    health: 'active',
    days_left: 20,
    expires_at: '2026-12-01T00:00:00Z',
    traffic_limit_bytes: 10 * 1024 ** 3,
    traffic_used_bytes: 2 * 1024 ** 3,
    ...over,
  });

  it('queries the server with q/state and reads the total from X-Total-Count', async () => {
    const calls = mockFetch({
      '/api/v1/admin/vpn-accounts': (path) =>
        json(
          path.includes('limit=1&') || path.endsWith('limit=1')
            ? []
            : [ACC(1), ACC(2, { health: 'expiring', days_left: 2 })],
          200,
          {
            'X-Total-Count': '42',
          },
        ),
    });
    render(<VpnAccountsView api={api} toast={vi.fn()} />);
    expect(await screen.findByText('acct-1')).toBeInTheDocument();
    expect(screen.getByText('در آستانه انقضا', { selector: '.badge' })).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('جستجوی اکانت'), 'ali');
    await waitFor(() => expect(calls.some(([, p]) => p.includes('q=ali') && p.includes('limit=20'))).toBe(true));
    await userEvent.click(screen.getByRole('button', { name: /منقضی$/ }));
    await waitFor(() =>
      expect(calls.some(([, p]) => p.includes('state=expired') && p.includes('limit=20'))).toBe(true),
    );
  });

  it('shows an unlimited account without a usage bar', async () => {
    mockFetch({
      '/api/v1/admin/vpn-accounts': () =>
        json([ACC(1, { traffic_limit_bytes: 0, days_left: null, expires_at: null })], 200, { 'X-Total-Count': '1' }),
    });
    render(<VpnAccountsView api={api} toast={vi.fn()} />);
    expect(await screen.findByText('acct-1')).toBeInTheDocument();
    expect(screen.getAllByText('نامحدود').length).toBeGreaterThan(0);
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument();
  });
});

describe('users screen', () => {
  it('filters inactive users and shows the stores a user owns', async () => {
    mockFetch();
    render(<UsersView api={api} />);
    expect(await screen.findByText('علی رضایی')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /غیرفعال/ }));
    expect(screen.queryByText('علی رضایی')).not.toBeInTheDocument();
    await userEvent.click(screen.getByText('sara@example.com'));
    const dlg = await screen.findByRole('dialog');
    expect(within(dlg).getByText('نماینده الف')).toBeInTheDocument();
    expect(within(dlg).getByText('کیف پول فروشگاه اصلی')).toBeInTheDocument();
    expect(within(dlg).getByText('موجودی فعلی')).toBeInTheDocument();
  });

  const openWallet = async (extra) => {
    const calls = mockFetch(extra);
    render(
      <>
        <UsersView api={api} canAdjust />
        <DialogHost />
      </>,
    );
    await userEvent.click(await screen.findByText('علی رضایی'));
    await screen.findByText('موجودی فعلی');
    return calls;
  };

  it('blocks a debit larger than the balance', async () => {
    await openWallet();
    await userEvent.click(screen.getByRole('radio', { name: 'کسر' }));
    await userEvent.type(screen.getByLabelText(/^مبلغ/), '200000');
    await userEvent.type(screen.getByLabelText(/^دلیل/), 'اصلاح خطا');
    expect(screen.getByText('مبلغ کسر از موجودی بیشتر است.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'کسر موجودی' })).toBeDisabled();
  });

  it('reuses the idempotency key when the same adjustment is sent again', async () => {
    let posts = 0;
    const path = '/api/v1/admin/users/u1/wallet';
    const calls = await openWallet({
      [path]: async (_p, o) => {
        if (o.method !== 'POST') return json({ balance: 125000, currency: 'IRT' });
        posts += 1;
        if (posts === 1) throw new TypeError('network');
        return json({ balance: 126000, currency: 'IRT', created: false });
      },
    });
    await userEvent.type(screen.getByLabelText(/^مبلغ/), '1000');
    await userEvent.type(screen.getByLabelText(/^دلیل/), 'هدیه');
    for (let i = 0; i < 2; i += 1) {
      await userEvent.click(screen.getByRole('button', { name: 'شارژ کیف پول' }));
      const confirm = await screen.findByRole('dialog', { name: 'تأیید عملیات مالی' });
      await userEvent.click(within(confirm).getByRole('button', { name: 'شارژ کیف پول' }));
      if (i === 0) await screen.findByRole('alert');
    }
    const bodies = calls.filter((c) => c[0] === 'POST').map((c) => JSON.parse(c[2]));
    expect(bodies).toHaveLength(2);
    expect(bodies[1]).toEqual(bodies[0]);
    expect(bodies[0]).toMatchObject({ amount: 1000, reason: 'هدیه', reference: null });
  });
});

describe('stores screen', () => {
  it('filters resellers, resolves the owner and switches to card view', async () => {
    mockFetch();
    render(<StoresView api={api} />);
    expect(await screen.findByText('ملورین')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /نمایندگان/ }));
    expect(screen.queryByText('ملورین')).not.toBeInTheDocument();
    expect(screen.getByText('نماینده الف')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'کارت' }));
    expect(screen.getByText('نماینده الف')).toBeInTheDocument();
  });
});

describe('audit screen', () => {
  const EV = [
    {
      id: 'e1',
      actor_id: 'u1',
      action: 'order.refunded',
      entity_type: 'order',
      entity_id: 'o1',
      store_id: 's1',
      data: { reason: 'x', bot_token: 'SECRET123' },
      ip: '1.2.3.4',
      created_at: new Date().toISOString(),
    },
    {
      id: 'e2',
      actor_id: null,
      action: 'panel.created',
      entity_type: 'panel',
      entity_id: 'p1',
      store_id: null,
      data: {},
      ip: null,
      created_at: '2026-01-01T00:00:00Z',
    },
  ];
  it('labels events in Persian, resolves actors and redacts secrets in the payload', async () => {
    mockFetch({ '/api/v1/admin/audit': () => json(EV) });
    render(<AuditView api={api} />);
    expect(await screen.findByText('سفارش · مسترد شد')).toBeInTheDocument();
    expect(screen.getByText('سیستم')).toBeInTheDocument();
    await userEvent.click(screen.getByText('سفارش · مسترد شد'));
    const dlg = await screen.findByRole('dialog');
    expect(within(dlg).getByText(/عملیات حساس/)).toBeInTheDocument();
    expect(dlg.textContent).not.toContain('SECRET123');
    expect(dlg.textContent).toContain('••••••');
  });
  it('shows the gateway reconciliation flag in Persian and counts it as sensitive', async () => {
    // payment.reconcile_needs_review is written by the system (no actor) when an inquiry cannot settle a pending gateway payment
    const FLAGGED = {
      id: 'e3',
      actor_id: null,
      action: 'payment.reconcile_needs_review',
      entity_type: 'payment',
      entity_id: 'pay1',
      store_id: 's1',
      data: { reason: 'provider_status=REVERSED' },
      ip: null,
      created_at: new Date().toISOString(),
    };
    mockFetch({ '/api/v1/admin/audit': () => json([...EV, FLAGGED]) });
    render(<AuditView api={api} />);
    expect(await screen.findByText('پرداخت · نیازمند بررسی پس از استعلام درگاه')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /عملیات حساس/ }));
    expect(screen.queryByText('پنل · ایجاد شد')).not.toBeInTheDocument();
    expect(screen.getByText('پرداخت · نیازمند بررسی پس از استعلام درگاه')).toBeInTheDocument();
  });
  describe('paging', () => {
    const ev = (id, action = 'panel.created') => ({
      id,
      actor_id: null,
      action,
      entity_type: 'panel',
      entity_id: id,
      store_id: null,
      data: {},
      ip: null,
      created_at: new Date().toISOString(),
    });
    it('asks for the first page, shows the real total and offers older events only while some are unloaded', async () => {
      const log = [ev('a1', 'order.refunded'), ev('a2'), ev('a3')];
      const calls = mockFetch({
        '/api/v1/admin/audit': () => json({ total: 7, items: log }),
      });
      render(<AuditView api={api} />);
      expect(await screen.findByText('سفارش · مسترد شد')).toBeInTheDocument();
      expect(calls.some(([, p]) => p === '/api/v1/admin/audit?limit=500&offset=0')).toBe(true);
      expect(screen.getByText(/۳ از ۷ رویداد بارگذاری شده است/)).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'بارگذاری رویدادهای قدیمی‌تر' })).toBeInTheDocument();
    });

    it('loads the next page from the loaded count, appends it and drops rows a new event pushed onto both pages', async () => {
      const page1 = [ev('n3'), ev('n2'), ev('n1')];
      const page2 = [ev('n1'), ev('o2', 'order.refunded'), ev('o1')]; // n1 repeats: a newer event shifted the log by one
      const calls = mockFetch({
        '/api/v1/admin/audit': (path) =>
          json({ total: 5, items: new URLSearchParams(path.split('?')[1]).get('offset') === '0' ? page1 : page2 }),
      });
      render(<AuditView api={api} />);
      await screen.findByText(/۳ از ۵ رویداد بارگذاری شده است/);
      await userEvent.click(screen.getByRole('button', { name: 'بارگذاری رویدادهای قدیمی‌تر' }));
      expect(await screen.findByText('سفارش · مسترد شد')).toBeInTheDocument();
      expect(calls.some(([, p]) => p === '/api/v1/admin/audit?limit=500&offset=3')).toBe(true);
      // 3 + 2 new rows = every event once; nothing is left to load, so the button and the progress line are gone.
      expect(screen.getAllByText('پنل · ایجاد شد')).toHaveLength(4);
      expect(screen.queryByRole('button', { name: 'بارگذاری رویدادهای قدیمی‌تر' })).not.toBeInTheDocument();
      expect(screen.queryByText(/رویداد بارگذاری شده است/)).not.toBeInTheDocument();
    });

    it('says that filters only cover what is loaded while older events remain', async () => {
      mockFetch({ '/api/v1/admin/audit': () => json({ total: 9, items: [ev('a1', 'order.refunded'), ev('a2')] }) });
      render(<AuditView api={api} />);
      await screen.findByText('سفارش · مسترد شد');
      expect(screen.queryByText(/فیلتر و جستجو فقط روی همین رویدادها/)).not.toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', { name: /عملیات حساس/ }));
      expect(screen.getByText(/فیلتر و جستجو فقط روی همین رویدادها کار می‌کنند/)).toBeInTheDocument();
    });

    it('stops offering more when a page brings nothing new', async () => {
      const calls = mockFetch({ '/api/v1/admin/audit': () => json({ total: 4, items: [ev('a1'), ev('a2')] }) });
      render(<AuditView api={api} />);
      await userEvent.click(await screen.findByRole('button', { name: 'بارگذاری رویدادهای قدیمی‌تر' }));
      await waitFor(() =>
        expect(screen.queryByRole('button', { name: 'بارگذاری رویدادهای قدیمی‌تر' })).not.toBeInTheDocument(),
      );
      expect(calls.filter(([, p]) => p.startsWith('/api/v1/admin/audit')).length).toBe(2);
    });
  });
  it('filters to sensitive operations only', async () => {
    mockFetch({ '/api/v1/admin/audit': () => json(EV) });
    render(<AuditView api={api} />);
    await screen.findByText('سفارش · مسترد شد');
    await userEvent.click(screen.getByRole('button', { name: /عملیات حساس/ }));
    expect(screen.queryByText('پنل · ایجاد شد')).not.toBeInTheDocument();
    expect(screen.getByText('سفارش · مسترد شد')).toBeInTheDocument();
  });
});
