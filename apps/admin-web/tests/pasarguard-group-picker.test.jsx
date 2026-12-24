import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import PanelsView from '../src/features/panels/PanelsView.tsx';
import { PasarguardScope } from '../src/features/panels/GroupPicker.tsx';
import { previewRequest } from '../src/features/panels/panelPreview.ts';
import { DialogHost } from '../src/shared/ui.tsx';

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

const PREVIEW_PATH = '/api/v1/admin/panels/targets-preview';
const LISTING = {
  groups: [
    { id: 3, name: 'germany', disabled: false, total_users: 5, inbound_tags: ['vless-tcp', 'trojan-ws'] },
    { id: 4, name: 'netherlands', disabled: false, total_users: 0, inbound_tags: ['vless-tcp'] },
    { id: 9, name: 'retired', disabled: true, total_users: 2, inbound_tags: ['old'] },
  ],
  templates: [{ id: 2, name: 'gold', group_ids: [3], disabled: false }],
  details_available: true,
  templates_available: true,
};

function mockApi(preview = () => json(LISTING)) {
  const calls = [];
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, o = {}) => {
    const path = String(url).replace(/^https?:\/\/[^/]+/, '');
    const method = o.method || 'GET';
    calls.push([method, path, o.body ? JSON.parse(o.body) : null]);
    if (path === PREVIEW_PATH) return preview();
    if (method === 'GET') return json([]);
    if (method === 'POST' && path === '/api/v1/admin/panels') return json({ id: 'new-id' }, 201);
    if (method === 'POST' && path === '/api/v1/admin/servers') return json({ id: 'srv' }, 201);
    return json({ ok: true });
  });
  return calls;
}

const api = { base: 'http://core.test' };
const EDITED = {
  kind: 'pasarguard',
  url: 'https://pg.example.com',
  verifyTls: true,
  auth: 'token',
  token: '',
  scope: 'groups',
  groups: [3, 77],
  tpl: '',
};
const STORED = { id: '22222222-2222-4222-8222-222222222222', has_credentials: true };

describe('PasarGuard group picker', () => {
  it('builds a request only when the connection is complete, and never with half a password', () => {
    const f = { url: 'https://pg.example.com/', verifyTls: true, auth: 'password', token: '', user: 'a', pass: '' };
    expect(previewRequest(f, true)).toBeNull();
    expect(previewRequest({ ...f, pass: 'p' }, true)).toMatchObject({
      base_url: 'https://pg.example.com',
      credentials: { username: 'a', password: 'p' },
    });
    expect(previewRequest(f, false)).toBeNull();
    expect(previewRequest(f, false, STORED)).toEqual({
      kind: 'pasarguard',
      base_url: 'https://pg.example.com',
      verify_tls: true,
      panel_id: STORED.id,
    });
  });

  it('lets the admin tick groups by name while adding a panel and saves their ids', async () => {
    const calls = mockApi();
    render(
      <>
        <PanelsView api={api} toast={vi.fn()} />
        <DialogHost />
      </>,
    );
    await userEvent.click((await screen.findAllByRole('button', { name: /افزودن پنل|پنل جدید/ }))[0]);
    await userEvent.click(screen.getByRole('radio', { name: /پاسارگارد/ }));
    const fetchButton = screen.getByRole('button', { name: /دریافت گروه‌ها از پنل/ });
    expect(fetchButton.disabled).toBe(true);

    await userEvent.type(screen.getByLabelText('نام نمایشی'), 'main');
    await userEvent.type(screen.getByPlaceholderText(/panel\.example\.com/), 'https://pg.example.com');
    await userEvent.type(screen.getByPlaceholderText('••••••••'), 'key');
    expect(calls.filter(([, p]) => p === PREVIEW_PATH)).toHaveLength(0); // nothing is sent while typing

    await userEvent.click(fetchButton);
    await userEvent.click(await screen.findByRole('checkbox', { name: /germany/ }));
    await userEvent.click(screen.getByRole('checkbox', { name: /netherlands/ }));
    expect(screen.getByText(/به این ۲ inbound دسترسی می‌گیرند/)).toBeTruthy();

    await userEvent.click(screen.getByRole('button', { name: /فقط ثبت/ }));
    await waitFor(() => expect(calls.some(([m, p]) => m === 'POST' && p === '/api/v1/admin/panels')).toBe(true));
    const saved = calls.find(([m, p]) => m === 'POST' && p === '/api/v1/admin/panels')[2];
    expect(saved.config.group_ids).toEqual([3, 4]);
  });

  it('loads by itself when editing and reports an id the panel no longer has', async () => {
    const calls = mockApi();
    const set = vi.fn(() => vi.fn());
    const groups = vi.fn();
    set.mockImplementation((k) => (k === 'groups' ? groups : vi.fn()));
    render(<PasarguardScope api={api} panel={STORED} f={EDITED} withCreds={false} set={set} />);

    expect(await screen.findByRole('checkbox', { name: /germany/ })).toHaveProperty('checked', true);
    expect(calls[0][2]).not.toHaveProperty('credentials');
    expect(screen.getByText(/روی پنل پیدا نشدند/)).toBeTruthy();
    expect(groups).not.toHaveBeenCalled(); // never dropped silently
    await userEvent.click(screen.getByRole('button', { name: 'حذف از انتخاب' }));
    expect(groups).toHaveBeenCalledWith([3]);
  });

  it('searches by name and "select all" skips disabled groups', async () => {
    mockApi();
    const groups = vi.fn();
    render(
      <PasarguardScope
        api={api}
        panel={STORED}
        f={{ ...EDITED, groups: [] }}
        withCreds={false}
        set={(k) => (k === 'groups' ? groups : vi.fn())}
      />,
    );
    await userEvent.click(await screen.findByRole('button', { name: 'انتخاب همه' }));
    expect(groups).toHaveBeenCalledWith([3, 4]);
    await userEvent.type(screen.getByLabelText('جست‌وجوی گروه'), 'nether');
    expect(screen.getAllByRole('checkbox')).toHaveLength(1);
    // Filtered: the button names what it will really add, not «all».
    expect(screen.queryByRole('button', { name: 'انتخاب همه' })).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'انتخاب ۱ نتیجه' }));
    expect(groups).toHaveBeenLastCalledWith([4]);
  });

  it('shows groups made of single hosts by their hosts, sorted the way people count', async () => {
    const vip = (n, host) => ({
      id: 100 - n,
      name: `VIP${n}`,
      total_users: 1,
      inbound_tags: [`ws-${host}`],
      host_ids: [host],
    });
    mockApi(() => json({ ...LISTING, groups: [vip(10, 1), vip(2, 2), { ...vip(1, 3), inbound_tags: null }] }));
    const { rerender } = render(
      <PasarguardScope api={api} panel={STORED} f={EDITED} withCreds={false} set={() => vi.fn()} />,
    );

    const boxes = await screen.findAllByRole('checkbox');
    expect(boxes.map((b) => b.closest('label').querySelector('bdi').textContent)).toEqual(['VIP1', 'VIP2', 'VIP10']);
    expect(screen.queryByText('بدون inbound')).toBeNull();
    expect(screen.getAllByText('۱ هاست')).toHaveLength(3);

    const pick = (groups) => (
      <PasarguardScope api={api} panel={STORED} f={{ ...EDITED, groups }} withCreds={false} set={() => vi.fn()} />
    );
    rerender(pick([90, 98]));
    expect(screen.getByText(/۲ هاست روی این ۲ inbound می‌گیرند/)).toBeTruthy();
    rerender(pick([99])); // the role cannot read hosts: the inbound names are unknown, which is not "no inbound"
    expect(screen.getByText(/به ۱ هاست انتخاب‌شده/)).toBeTruthy();
    expect(screen.queryByText(/هیچ inbound فعالی ندارد/)).toBeNull();
  });

  it('keeps manual entry available when the panel cannot be read', async () => {
    mockApi(() => json({ error: { code: 'PANEL_UNREACHABLE', message: 'پنل در دسترس نیست.' } }, 502));
    render(<PasarguardScope api={api} panel={STORED} f={EDITED} withCreds={false} set={() => vi.fn()} />);

    expect(await screen.findByText(/پنل در دسترس نیست/)).toBeTruthy();
    expect(screen.getByRole('button', { name: 'تلاش دوباره' })).toBeTruthy();
    await userEvent.click(screen.getByRole('button', { name: /ورود دستی شناسه/ }));
    expect(screen.getByRole('group', { name: 'شناسه گروه‌ها' })).toBeTruthy();
  });
});
