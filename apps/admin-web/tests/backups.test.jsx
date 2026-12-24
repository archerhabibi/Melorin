// The «پشتیبان‌گیری» screen: the pure logic (policy check, sizes, ages, commands) and the view against a mocked Core API.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import BackupsView from '../src/features/backups/BackupsView.tsx';
import {
  ageHours,
  ageText,
  formatBytes,
  hasPendingRun,
  kindLabel,
  newestPresent,
  normaliseTime,
  policyProblem,
  restoreCommand,
  runStatus,
  sameDraft,
  toDraft,
  toPolicyPayload,
} from '../src/features/backups/backups.ts';

const json = (body, status = 200) => new Response(JSON.stringify(body), { status });
const fa = (n) => n.toLocaleString('fa-IR');
const hoursAgo = (h) => new Date(Date.now() - h * 3_600_000).toISOString();

const POLICY = { enabled: true, times: ['02:00'], retention_days: 30, keep_min: 7 };
const item = (over = {}) => ({
  name: 'melorin-20261203T020000Z.mbk.age',
  created_at: hoursAgo(2),
  kind: 'scheduled',
  size: 52_428_800,
  app_version: '1.0.0',
  alembic_revision: '0001_initial_baseline',
  rows_total: 1234,
  storage_files: 12,
  keys_included: true,
  pinned: false,
  note: null,
  present: true,
  ...over,
});
const run = (over = {}) => ({
  id: '5b6b4f0e-3d0e-4f0e-9b7e-000000000001',
  status: 'succeeded',
  kind: 'scheduled',
  size: 52_428_800,
  file_name: null,
  note: null,
  details: null,
  created_at: hoursAgo(2),
  finished_at: hoursAgo(2),
  ...over,
});
const overview = (over = {}) => ({
  items: [item()],
  policy: POLICY,
  next_run_at: new Date(Date.now() + 5 * 3_600_000).toISOString(),
  runs: [run()],
  service_alive: true,
  restore_pending: false,
  free_bytes: 50 * 1024 ** 3,
  used_bytes: 1024 ** 3,
  offsite_enabled: false,
  ...over,
});

function setup(initial = overview(), handlers = {}, navigate = undefined) {
  const calls = [];
  let current = initial;
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (req, init = {}) => {
    const url = typeof req === 'string' ? req : req.url;
    const method = init.method || (typeof req === 'string' ? 'GET' : req.method);
    const text = init.body ?? (typeof req === 'string' ? undefined : await req.clone().text());
    const path = String(url).replace(/^https?:\/\/[^/]+/, '');
    const body = text ? JSON.parse(text) : undefined;
    calls.push({ method, path, body });
    const custom = handlers[`${method} ${path}`];
    if (custom) return custom(body, (next) => (current = next));
    if (method === 'GET' && path === '/api/v1/admin/backups') return json(current);
    if (method === 'PUT' && path === '/api/v1/admin/backups/policy') {
      current = { ...current, policy: body };
      return json(body);
    }
    if (method === 'POST' && path === '/api/v1/admin/backups/run')
      return json(run({ status: 'queued', kind: 'manual' }), 202);
    return json({ error: { code: 'NOT_MOCKED', message: `${method} ${path}` } }, 500);
  });
  const toast = vi.fn();
  render(<BackupsView api={{ base: 'http://core.test' }} toast={toast} navigate={navigate} />);
  return { calls, toast };
}
const sent = (calls, method, path) => calls.filter((c) => c.method === method && c.path === path);

afterEach(() => vi.restoreAllMocks());

describe('backups logic', () => {
  it('reads the times an admin types, in any digits', () => {
    expect(normaliseTime('2:00')).toBe('02:00');
    expect(normaliseTime('۰۳:۳۰')).toBe('03:30');
    expect(normaliseTime(' 23:59 ')).toBe('23:59');
    expect(normaliseTime('24:00')).toBeNull();
    expect(normaliseTime('12:60')).toBeNull();
    expect(normaliseTime('noon')).toBeNull();
  });

  it('validates the policy like the server does', () => {
    const ok = toDraft(POLICY);
    expect(policyProblem(ok)).toBe('');
    expect(policyProblem({ ...ok, times: [] })).toMatch(/دست‌کم یک ساعت/);
    expect(policyProblem({ ...ok, times: ['01:00', '02:00', '03:00', '04:00', '05:00'] })).toMatch(/حداکثر/);
    expect(policyProblem({ ...ok, times: ['25:00'] })).toMatch(/ساعت:دقیقه/);
    expect(policyProblem({ ...ok, times: ['2:00', '02:00'] })).toMatch(/دو بار/);
    expect(policyProblem({ ...ok, retention_days: '0' })).toMatch(/مدت نگهداری/);
    expect(policyProblem({ ...ok, retention_days: '3651' })).toMatch(/مدت نگهداری/);
    expect(policyProblem({ ...ok, retention_days: 'x' })).toMatch(/مدت نگهداری/);
    expect(policyProblem({ ...ok, keep_min: '366' })).toMatch(/حداقل نسخه/);
    expect(policyProblem({ ...ok, keep_min: '۰' })).toMatch(/حداقل نسخه/);
  });

  it('builds the payload sorted, de-duplicated and with real numbers', () => {
    const draft = { enabled: false, times: ['14:00', '2:00', '۰۲:۰۰'], retention_days: '۱۰', keep_min: '3' };
    expect(toPolicyPayload(draft)).toEqual({
      enabled: false,
      times: ['02:00', '14:00'],
      retention_days: 10,
      keep_min: 3,
    });
  });

  it('knows an unchanged draft however it is typed', () => {
    const saved = toDraft(POLICY);
    expect(sameDraft(saved, { ...saved, times: ['2:00'] })).toBe(true);
    expect(sameDraft(saved, { ...saved, retention_days: '30 ' })).toBe(true);
    expect(sameDraft(saved, { ...saved, keep_min: '8' })).toBe(false);
    expect(sameDraft(saved, { ...saved, enabled: false })).toBe(false);
    expect(sameDraft(saved, { ...saved, times: ['02:00', '14:00'] })).toBe(false);
  });

  it('writes sizes and ages in Persian', () => {
    expect(formatBytes(0)).toBe(`${fa(0)} بایت`);
    expect(formatBytes(1536)).toBe(`${(1.5).toLocaleString('fa-IR')} کیلوبایت`);
    expect(formatBytes(52_428_800)).toBe(`${fa(50)} مگابایت`);
    expect(formatBytes(3 * 1024 ** 3)).toBe(`${fa(3)} گیگابایت`);
    expect(formatBytes(-1)).toBe('-');
    const now = Date.parse('2026-12-04T12:00:00Z');
    expect(ageText('2026-12-04T11:30:00Z', now)).toBe('کمتر از یک ساعت پیش');
    expect(ageText('2026-12-04T07:00:00Z', now)).toBe(`${fa(5)} ساعت پیش`);
    expect(ageText('2026-12-01T12:00:00Z', now)).toBe(`${fa(3)} روز پیش`);
    expect(ageHours('2026-12-05T12:00:00Z', now)).toBe(0);
  });

  it('names kinds and run states, and passes unknown ones through', () => {
    expect(kindLabel('manual')).toBe('دستی');
    expect(kindLabel('pre-restore')).toBe('پیش از بازگردانی');
    expect(kindLabel('other')).toBe('other');
    expect(runStatus('partial')[1]).toBe('نسخهٔ محلی کامل، کپی بیرونی ناموفق');
    expect(runStatus('weird')).toEqual(['b-mu', 'weird']);
  });

  it('finds pending runs, the newest file on disk and the restore command', () => {
    expect(hasPendingRun([run(), run({ status: 'running' })])).toBe(true);
    expect(hasPendingRun([run(), run({ status: 'failed' })])).toBe(false);
    const gone = item({ name: 'gone.mbk.age', present: false });
    const there = item({ name: 'there.mbk.age' });
    expect(newestPresent([gone, there])?.name).toBe('there.mbk.age');
    expect(newestPresent([gone])).toBeUndefined();
    expect(restoreCommand()).toBe('melorin restore latest');
    expect(restoreCommand('there.mbk.age')).toBe('melorin restore there.mbk.age');
  });
});

describe('backups screen', () => {
  it('shows the backups, the history and the restore command of the newest file', async () => {
    setup();
    const table = await screen.findByTestId('backup-table');
    expect(within(table).getByText('melorin-20261203T020000Z.mbk.age')).toBeInTheDocument();
    expect(within(table).getByText(`${fa(1234)}`)).toBeInTheDocument();
    expect(within(table).getByText('همراه')).toBeInTheDocument();
    expect(within(screen.getByTestId('run-list')).getByText('موفق')).toBeInTheDocument();
    expect(screen.getByText('melorin restore melorin-20261203T020000Z.mbk.age')).toBeInTheDocument();
    // all good: no warning banner
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('warns when the service is down, a restore is half done, or the last backup is old', async () => {
    setup(
      overview({
        service_alive: false,
        restore_pending: true,
        items: [item({ created_at: hoursAgo(80) })],
      }),
    );
    await screen.findByTestId('backup-table');
    const banners = screen.getAllByRole('status').map((b) => b.textContent);
    expect(banners.some((t) => t.includes('سرویس پشتیبان‌گیری پاسخ نمی‌دهد'))).toBe(true);
    expect(banners.some((t) => t.includes('melorin restore --status'))).toBe(true);
    expect(banners.some((t) => t.includes('بیش از'))).toBe(true);
    expect(screen.getByRole('button', { name: /اجرای همین حالا/ })).toBeDisabled();
  });

  it('tells a server with no backup yet what to do', async () => {
    setup(overview({ items: [], runs: [] }));
    expect(await screen.findByText('هنوز پشتیبانی روی سرور نیست.')).toBeInTheDocument();
    expect(screen.getByText(/هنوز هیچ پشتیبانی روی سرور نیست/)).toBeInTheDocument();
    expect(screen.getByText('melorin restore latest')).toBeInTheDocument();
  });

  it('shows where the key is and how to move to another server, with commands to copy', async () => {
    setup(overview());
    const steps = await screen.findByTestId('move-steps');
    expect(steps.textContent).toContain('melorin resume');
    expect(steps.textContent).toContain('چرخش راز'); // a new address: the panels still post to the old one
    // the command rows (the same words also appear inside the steps)
    expect(screen.getAllByText('melorin export').length).toBeGreaterThan(0);
    expect(screen.getAllByText('melorin move').length).toBeGreaterThan(0);
    expect(screen.getByText('melorin backup key')).toBeInTheDocument();
    expect(screen.getByText('scp root@SERVER:/opt/melorin/secrets/backup/age-identity.txt .')).toBeInTheDocument();
    // the key lives on this server by default: the page must not say it does not
    expect(document.body.textContent).not.toContain('روی سرور نیست؛ برای بازگردانی');
  });

  it('marks a missing file and an off-site copy that is switched off', async () => {
    setup(overview({ items: [item({ present: false, keys_included: false })] }));
    expect(await screen.findByText('فایل روی دیسک پیدا نشد')).toBeInTheDocument();
    expect(screen.getByText('بدون کلید')).toBeInTheDocument();
    expect(screen.getByText(/کپی بیرون از سرور \(S3\) خاموش است/)).toBeInTheDocument();
    const name = 'melorin-20261203T020000Z.mbk.age';
    expect(screen.getByRole('button', { name: `بررسی ${name}` })).toBeDisabled();
    expect(screen.getByRole('button', { name: `دانلود ${name}` })).toBeDisabled();
  });

  it('saves a changed policy, normalised, and nothing before it changes', async () => {
    const { calls, toast } = setup();
    const save = await screen.findByRole('button', { name: /ذخیره/ });
    expect(save).toBeDisabled();
    const retention = screen.getByDisplayValue('30');
    await userEvent.clear(retention);
    await userEvent.type(retention, '45');
    await userEvent.click(screen.getByRole('button', { name: /افزودن ساعت/ }));
    await userEvent.type(screen.getByLabelText(`ساعت اجرا ${fa(2)}`), '3:30');
    expect(screen.getByText('تغییرات ذخیره‌نشده دارید.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /ذخیره/ }));
    await waitFor(() => expect(sent(calls, 'PUT', '/api/v1/admin/backups/policy')).toHaveLength(1));
    expect(sent(calls, 'PUT', '/api/v1/admin/backups/policy')[0].body).toEqual({
      enabled: true,
      times: ['02:00', '03:30'],
      retention_days: 45,
      keep_min: 7,
    });
    await waitFor(() => expect(toast).toHaveBeenCalledWith('زمان‌بندی ذخیره شد'));
    expect(screen.queryByText('تغییرات ذخیره‌نشده دارید.')).toBeNull();
  });

  it('blocks a policy the server would refuse, and undoes an edit', async () => {
    const { calls } = setup();
    const retention = await screen.findByDisplayValue('30');
    await userEvent.clear(retention);
    await userEvent.type(retention, '0');
    expect(screen.getByText(/مدت نگهداری باید بین/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /ذخیره/ })).toBeDisabled();
    await userEvent.click(screen.getByRole('button', { name: /بازگردانی تغییرها/ }));
    expect(screen.getByDisplayValue('30')).toBeInTheDocument();
    expect(sent(calls, 'PUT', '/api/v1/admin/backups/policy')).toHaveLength(0);
  });

  it('keeps at least one time and at most four', async () => {
    setup();
    await screen.findByLabelText(`ساعت اجرا ${fa(1)}`);
    expect(screen.getByRole('button', { name: `حذف ساعت ${fa(1)}` })).toBeDisabled();
    const add = screen.getByRole('button', { name: /افزودن ساعت/ });
    await userEvent.click(add);
    await userEvent.click(add);
    await userEvent.click(add);
    expect(screen.getAllByLabelText(/^ساعت اجرا /)).toHaveLength(4);
    expect(add).toBeDisabled();
  });

  it('queues a backup now with the note, then polls while it is pending', async () => {
    const { calls, toast } = setup(overview(), {
      'POST /api/v1/admin/backups/run': (body, set) => {
        set(overview({ runs: [run({ status: 'queued', kind: 'manual', note: body.note })] }));
        return json(run({ status: 'queued', kind: 'manual', note: body.note }), 202);
      },
    });
    await userEvent.type(await screen.findByPlaceholderText('مثلاً: پیش از تغییر قیمت‌ها'), 'پیش از تغییر قیمت');
    await userEvent.click(screen.getByRole('button', { name: /اجرای همین حالا/ }));
    await waitFor(() => expect(sent(calls, 'POST', '/api/v1/admin/backups/run')).toHaveLength(1));
    expect(sent(calls, 'POST', '/api/v1/admin/backups/run')[0].body).toEqual({ note: 'پیش از تغییر قیمت' });
    expect(toast).toHaveBeenCalledWith('درخواست ثبت شد؛ سرویس پشتیبان‌گیری آن را اجرا می‌کند');
    expect(await screen.findByRole('button', { name: /یک پشتیبان در صف یا در حال اجراست/ })).toBeDisabled();
    expect(screen.getByText('در صف')).toBeInTheDocument();
  });

  it('pins and unpins, and checks a file', async () => {
    const name = 'melorin-20261203T020000Z.mbk.age';
    const { calls, toast } = setup(overview(), {
      [`POST /api/v1/admin/backups/${name}/verify`]: () => json({ ok: true, error: null }),
      [`POST /api/v1/admin/backups/${name}/pin`]: (body, set) => {
        set(overview({ items: [item({ pinned: body.pinned })] }));
        return json(item({ pinned: body.pinned }));
      },
    });
    await userEvent.click(await screen.findByRole('button', { name: `بررسی ${name}` }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('فایل سالم است (checksum درست است)'));
    await userEvent.click(screen.getByRole('button', { name: `سنجاق ${name}` }));
    await waitFor(() =>
      expect(sent(calls, 'POST', `/api/v1/admin/backups/${name}/pin`)[0]?.body).toEqual({ pinned: true }),
    );
    expect(await screen.findByRole('button', { name: `برداشتن سنجاق ${name}` })).toBeInTheDocument();
    expect(screen.getByText('سنجاق‌شده')).toBeInTheDocument();

    // releasing the protection asks for the password first: nothing is sent by the click itself
    await userEvent.click(screen.getByRole('button', { name: `برداشتن سنجاق ${name}` }));
    const drawer = await screen.findByRole('dialog', { name: /برداشتن سنجاق پشتیبان/ });
    expect(sent(calls, 'POST', `/api/v1/admin/backups/${name}/pin`)).toHaveLength(1);
    await userEvent.type(within(drawer).getByLabelText('رمز عبور شما'), 'right');
    await userEvent.click(within(drawer).getByRole('button', { name: /برداشتن سنجاق/ }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('سنجاق برداشته شد'));
    expect(sent(calls, 'POST', `/api/v1/admin/backups/${name}/pin`)[1].body).toEqual({
      pinned: false,
      password: 'right',
    });
  });

  it('asks for the password before keeping less, and keeps the draft when the password is wrong', async () => {
    const { calls, toast } = setup(overview(), {
      'PUT /api/v1/admin/backups/policy': (body, set) => {
        if (body.password !== 'right') {
          return json({ error: { code: 'INVALID_CURRENT_PASSWORD', message: 'رمز عبور نادرست است.' } }, 403);
        }
        const { password: _password, ...policy } = body;
        set(overview({ policy }));
        return json(policy);
      },
    });
    const retention = await screen.findByDisplayValue('30');
    await userEvent.clear(retention);
    await userEvent.type(retention, '1');
    await userEvent.click(screen.getByRole('button', { name: /ذخیره/ }));
    const drawer = await screen.findByRole('dialog', { name: /تأیید تغییر نگهداشت/ });
    expect(sent(calls, 'PUT', '/api/v1/admin/backups/policy')).toHaveLength(0);
    await userEvent.type(within(drawer).getByLabelText('رمز عبور شما'), 'wrong');
    await userEvent.click(within(drawer).getByRole('button', { name: /تأیید و ذخیره/ }));
    expect(await within(drawer).findByText('رمز عبور نادرست است.')).toBeInTheDocument();
    expect(screen.getByDisplayValue('1')).toBeInTheDocument();
    await userEvent.type(within(drawer).getByLabelText('رمز عبور شما'), 'right');
    await userEvent.click(within(drawer).getByRole('button', { name: /تأیید و ذخیره/ }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('زمان‌بندی ذخیره شد'));
    expect(screen.queryByRole('dialog', { name: /تأیید تغییر نگهداشت/ })).toBeNull();
    expect(sent(calls, 'PUT', '/api/v1/admin/backups/policy').map((c) => c.body.password)).toEqual(['wrong', 'right']);
  });

  it('reports a bad file instead of hiding it', async () => {
    const name = 'melorin-20261203T020000Z.mbk.age';
    const { toast } = setup(overview(), {
      [`POST /api/v1/admin/backups/${name}/verify`]: () => json({ ok: false, error: 'checksum mismatch' }),
    });
    await userEvent.click(await screen.findByRole('button', { name: `بررسی ${name}` }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('فایل مشکل دارد: checksum mismatch'));
  });

  it('deletes only after the password, shows a refusal in the drawer and reloads on success', async () => {
    const name = 'melorin-20261203T020000Z.mbk.age';
    let attempts = 0;
    const { calls, toast } = setup(overview(), {
      [`POST /api/v1/admin/backups/${name}/delete`]: (body, set) => {
        attempts += 1;
        if (body.password !== 'right') {
          return json({ error: { code: 'PASSWORD_INVALID', message: 'رمز عبور درست نیست.' } }, 403);
        }
        set(overview({ items: [] }));
        return new Response(null, { status: 204 });
      },
    });
    await userEvent.click(await screen.findByRole('button', { name: `حذف ${name}` }));
    const drawer = await screen.findByRole('dialog', { name: /حذف پشتیبان/ });
    const confirm = within(drawer).getByRole('button', { name: /حذف برای همیشه/ });
    expect(confirm).toBeDisabled();
    await userEvent.type(within(drawer).getByLabelText('رمز عبور شما'), 'wrong');
    await userEvent.click(confirm);
    expect(await within(drawer).findByText('رمز عبور درست نیست.')).toBeInTheDocument();
    expect(attempts).toBe(1);
    await userEvent.type(within(drawer).getByLabelText('رمز عبور شما'), 'right');
    await userEvent.click(within(drawer).getByRole('button', { name: /حذف برای همیشه/ }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('پشتیبان حذف شد'));
    expect(await screen.findByText('هنوز پشتیبانی روی سرور نیست.')).toBeInTheDocument();
    expect(screen.queryByRole('dialog', { name: /حذف پشتیبان/ })).toBeNull();
    expect(sent(calls, 'POST', `/api/v1/admin/backups/${name}/delete`).map((c) => c.body.password)).toEqual([
      'wrong',
      'right',
    ]);
  });

  it('starts a download from the one-time link the server returns', async () => {
    const name = 'melorin-20261203T020000Z.mbk.age';
    const navigate = vi.fn();
    const { toast } = setup(
      overview(),
      {
        [`POST /api/v1/admin/backups/${name}/download-link`]: () =>
          json({ url: '/api/v1/downloads/backup?ticket=abc.def', expires_in: 300 }),
      },
      navigate,
    );
    await userEvent.click(await screen.findByRole('button', { name: `دانلود ${name}` }));
    const drawer = await screen.findByRole('dialog', { name: /دانلود پشتیبان/ });
    await userEvent.type(within(drawer).getByLabelText('رمز عبور شما'), 'secret');
    await userEvent.click(within(drawer).getByRole('button', { name: /ساخت پیوند دانلود/ }));
    await waitFor(() =>
      expect(navigate).toHaveBeenCalledWith('http://core.test/api/v1/downloads/backup?ticket=abc.def'),
    );
    expect(toast).toHaveBeenCalledWith(expect.stringContaining('یک‌بار مصرف'));
    expect(screen.queryByRole('dialog', { name: /دانلود پشتیبان/ })).toBeNull();
  });

  it('says the download link lasts about a minute, as long as the server keeps the ticket valid (F-011)', async () => {
    const name = 'melorin-20261203T020000Z.mbk.age';
    setup();
    await userEvent.click(await screen.findByRole('button', { name: `دانلود ${name}` }));
    const drawer = await screen.findByRole('dialog', { name: /دانلود پشتیبان/ });
    // The ticket lives 60 s (_TICKET_TTL in modules/admin/backups.py); "a few minutes" would send the admin to an expired link.
    expect(drawer).toHaveTextContent('حدود یک دقیقه');
    expect(drawer).not.toHaveTextContent('چند دقیقه');
  });

  it('offers a retry when the overview cannot be loaded', async () => {
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => json({ error: { code: 'X', message: 'x' } }, 500));
    render(<BackupsView api={{ base: 'http://core.test' }} toast={vi.fn()} />);
    expect(await screen.findByText('دریافت وضعیت پشتیبان‌گیری ناموفق بود.')).toBeInTheDocument();
  });
});
