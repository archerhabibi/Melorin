import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import PanelsView from '../src/features/panels/PanelsView.tsx';
import { PasarguardScope } from '../src/features/panels/GroupPicker.tsx';
import { GroupList } from '../src/features/panels/GroupList.tsx';
import { previewRequest } from '../src/features/panels/panelPreview.ts';
import { DialogHost } from '../src/shared/ui.tsx';
import { Drawer } from '../src/shared/kit.tsx';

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
    if (method === 'POST' && path === '/api/v1/admin/destinations') return json({ id: 'srv' }, 201);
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

  it('finds groups by the name of an inbound, typed with Persian digits too', async () => {
    const group = (id, ...inbound_tags) => ({ id, name: `g${id}`, inbound_tags });
    const onChange = vi.fn();
    render(
      <GroupList
        groups={[group(1, 'VLESS WS 8080'), group(2, 'VLESS WS 2052'), group(3, 'a', 'b', 'c', 'd', 'VLESS WS 8080')]}
        values={[]}
        onChange={onChange}
      />,
    );
    const search = screen.getByLabelText('جست‌وجوی گروه');
    await userEvent.type(search, '۸۰۸۰');
    expect(screen.getAllByRole('checkbox')).toHaveLength(2);
    expect(screen.getAllByText('VLESS WS 8080')).toHaveLength(2); // shown even where it was the fifth inbound
    await userEvent.click(screen.getByRole('button', { name: 'انتخاب ۲ نتیجه' }));
    expect(onChange).toHaveBeenCalledWith([1, 3]);
    await userEvent.clear(search);
    await userEvent.type(search, 'ws'); // too short to mean an inbound
    expect(screen.queryAllByRole('checkbox')).toHaveLength(0);
  });

  it('takes a whole range with Shift, from the row clicked before', async () => {
    const picked = vi.fn();
    function Stateful() {
      const [values, setValues] = useState([]);
      const groups = [1, 2, 3, 4].map((n) => ({ id: n, name: `VIP${n}`, disabled: n === 3 }));
      return <GroupList groups={groups} values={values} onChange={(v) => (setValues(v), picked(v))} />;
    }
    render(<Stateful />);
    const box = (n) => screen.getByRole('checkbox', { name: new RegExp(`VIP${n}`) });
    const user = userEvent.setup();
    await user.click(box(1));
    await user.keyboard('{Shift>}');
    await user.click(box(4));
    expect(picked).toHaveBeenLastCalledWith([1, 2, 4]); // the disabled one is skipped, as by «select all»
    await user.click(box(1).closest('label').querySelector('bdi')); // on the name, not the box
    expect(picked).toHaveBeenLastCalledWith([]);
    await user.keyboard('{/Shift}');
    await user.click(box(2));
    expect(picked).toHaveBeenLastCalledWith([2]);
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

  it('counts the choice, shows only the chosen rows and clears just what is shown', async () => {
    const changed = vi.fn();
    function Stateful() {
      const [values, setValues] = useState([1, 2]);
      const groups = [1, 2, 3].map((n) => ({ id: n, name: `VIP${n}` }));
      return <GroupList groups={groups} values={values} onChange={(v) => (setValues(v), changed(v))} />;
    }
    render(<Stateful />);
    expect(screen.getByRole('status').textContent).toBe('۲ از ۳ انتخاب شده');

    const only = screen.getByRole('button', { name: 'فقط انتخاب‌شده‌ها' });
    await userEvent.click(only);
    expect(only.getAttribute('aria-pressed')).toBe('true');
    expect(screen.getAllByRole('checkbox')).toHaveLength(2);
    await userEvent.click(screen.getByRole('checkbox', { name: /VIP2/ }));
    expect(screen.getAllByRole('checkbox')).toHaveLength(2); // unticked by mistake: still there to tick again
    await userEvent.click(screen.getByRole('checkbox', { name: /VIP2/ }));
    await userEvent.click(only);

    // Searching narrows the bulk clear: the choice hidden by the search stays.
    await userEvent.type(screen.getByLabelText('جست‌وجوی گروه'), 'VIP2');
    expect(screen.queryByRole('button', { name: 'هیچ‌کدام' })).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'حذف ۱ نتیجه' }));
    expect(changed).toHaveBeenLastCalledWith([1]);
    await userEvent.clear(screen.getByLabelText('جست‌وجوی گروه'));
    await userEvent.click(only);
    await userEvent.click(screen.getByRole('button', { name: 'حذف ۱ نتیجه' }));
    expect(changed).toHaveBeenLastCalledWith([]);
    expect(only.getAttribute('aria-pressed')).toBe('false'); // an emptied view turns itself off
    expect(screen.getAllByRole('checkbox')).toHaveLength(3);
  });

  it('lists one inbound at a time and takes its groups in one click', async () => {
    const onChange = vi.fn();
    const group = (id, ...inbound_tags) => ({ id, name: `g${id}`, inbound_tags });
    const { rerender } = render(
      <GroupList
        groups={[group(1, 'ws-80'), group(2, 'ws-443'), group(3, 'ws-443', 'ws-80')]}
        values={[1]}
        onChange={onChange}
      />,
    );
    const filter = screen.getByRole('combobox', { name: 'فیلتر بر اساس inbound' });
    expect([...filter.options].map((o) => o.textContent.replace(/[\u2068\u2069]/g, ''))).toEqual([
      'همه‌ی inboundها',
      'ws-80 — ۲ گروه',
      'ws-443 — ۲ گروه',
    ]);
    await userEvent.selectOptions(filter, 'ws-443');
    expect(screen.getAllByRole('checkbox')).toHaveLength(2);
    await userEvent.click(screen.getByRole('button', { name: 'انتخاب ۲ نتیجه' }));
    expect(onChange).toHaveBeenCalledWith([1, 2, 3]);
    // The panel was read again and that inbound is gone: the list must not stay filtered on nothing.
    rerender(<GroupList groups={[group(1, 'ws-80')]} values={[1]} onChange={onChange} />);
    expect(screen.getAllByRole('checkbox')).toHaveLength(1);
    expect(screen.queryByRole('combobox')).toBeNull(); // one inbound is nothing to filter by
  });

  it('clears the search on Escape before the drawer behind is asked to close', async () => {
    const onClose = vi.fn();
    render(
      <>
        <Drawer title="پنل" onClose={onClose}>
          <GroupList groups={LISTING.groups} values={[]} onChange={vi.fn()} />
        </Drawer>
        <DialogHost />
      </>,
    );
    const search = screen.getByLabelText('جست‌وجوی گروه');
    await userEvent.type(search, 'nether{Escape}');
    expect(search.value).toBe('');
    expect(onClose).not.toHaveBeenCalled();
    await userEvent.keyboard('{Escape}'); // nothing left to clear: Escape is the drawer's again
    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });

  const many = Array.from({ length: 12 }, (_, i) => ({
    id: i + 1,
    name: `VIP${i + 1}`,
    disabled: i === 2,
    total_users: 1,
    inbound_tags: [`ws-${i + 1}`],
  }));

  it('shows many groups as compact name tiles, and remembers a switch to details', async () => {
    const tile = () => screen.getByRole('checkbox', { name: /VIP12/ }).closest('label');
    const first = render(<GroupList groups={many} values={[]} onChange={vi.fn()} />);
    // Name and id only; the rest of the card waits in the tooltip.
    expect(tile().textContent).toBe('VIP12#12');
    expect(tile().title).toContain('ws-12');
    expect(screen.getByRole('checkbox', { name: /VIP3#/ }).closest('label').textContent).toContain('غیرفعال');
    expect(screen.getByRole('button', { name: 'فشرده' }).getAttribute('aria-pressed')).toBe('true');

    await userEvent.click(screen.getByRole('button', { name: 'جزئیات' }));
    expect(tile().textContent).toContain('ws-12');
    first.unmount();
    render(<GroupList groups={many} values={[]} onChange={vi.fn()} />);
    expect(screen.getByRole('button', { name: 'جزئیات' }).getAttribute('aria-pressed')).toBe('true');
    localStorage.clear();
  });

  it('keeps a long choice short, and opens it on request', async () => {
    const onChange = vi.fn();
    render(<GroupList groups={many} values={many.map((g) => g.id)} onChange={onChange} />);
    expect(screen.getAllByRole('button', { name: /^حذف گروه/ })).toHaveLength(8);
    await userEvent.click(screen.getByRole('button', { name: 'و ۴ مورد دیگر' }));
    expect(screen.getAllByRole('button', { name: /^حذف گروه/ })).toHaveLength(12);
    await userEvent.click(screen.getByRole('button', { name: 'حذف گروه VIP12' }));
    expect(onChange).toHaveBeenCalledWith(many.map((g) => g.id).slice(0, 11));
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
