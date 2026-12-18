import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import GatewaysTab from '../src/features/payments/GatewaysTab.tsx';
import { typedClient } from '../src/api/api.ts';

// «درگاه‌ها»: every main-store destination is editable. Edits go out as PATCH (PUT the first time), secrets are write-only
// (blank = keep), the on/off switch works on its own and the API's field errors show under the field.
const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const URL_ALL = '/api/v1/admin/payment-destinations';
const CARD = {
  provider: 'manual_card',
  is_enabled: true,
  public_config: {
    card_number: '6037991234567893',
    holder: 'علی رضایی',
    bank: 'ملی',
    min_amount: 10000,
    sort_order: 0,
  },
  has_secret: false,
  secret_fields: [],
};
const ZARINPAL = {
  provider: 'zarinpal',
  is_enabled: true,
  public_config: { sandbox: false, sort_order: 1 },
  has_secret: true,
  secret_fields: ['access_token', 'merchant_id'],
  has_merchant_id: true,
  merchant_id_hint: '••••1234',
  has_access_token: true,
};

/** Fake Core: GET lists `rows`; every other call goes to `handler({ method, path, body })` (undefined -> 404). */
function setup(rows, handler = () => undefined) {
  const calls = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url, init = {}) => {
      const path = new URL(String(url), 'http://x').pathname;
      const method = (init.method || 'GET').toUpperCase();
      const body = init.body ? JSON.parse(init.body) : undefined;
      calls.push({ method, path, body });
      if (method === 'GET' && path === URL_ALL) return typeof rows === 'function' ? rows() : json(rows);
      return handler({ method, path, body }) ?? json({ error: { message: 'n/a' } }, 404);
    }),
  );
  const toast = vi.fn();
  render(<GatewaysTab client={typedClient('')} toast={toast} />);
  const writes = () => calls.filter((c) => c.method !== 'GET');
  return { calls, toast, writes };
}
const panel = (title) => screen.getByRole('heading', { name: title }).closest('.rounded-2xl');
const clear = async (el) => {
  await userEvent.clear(el);
  return el;
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('gateways tab: editing', () => {
  it('shows what is stored for each destination and never a secret value', async () => {
    setup([CARD, ZARINPAL]);
    const card = await screen.findByDisplayValue('6037991234567893');
    expect(card).toBeInTheDocument();
    const c = within(panel('کارت‌به‌کارت'));
    expect(c.getByDisplayValue('علی رضایی')).toBeInTheDocument();
    expect(c.getByDisplayValue('10000')).toBeInTheDocument();
    const z = within(panel('زرین‌پال'));
    expect(z.getByLabelText(/^Merchant ID/)).toHaveValue(''); // write-only: only a masked hint is known
    expect(z.getByText(/••••1234/)).toBeInTheDocument();
    expect(z.getByLabelText(/Access Token/)).toHaveValue('');
    expect(z.getByRole('switch', { name: 'فعال بودن زرین‌پال' })).toHaveAttribute('aria-checked', 'true');
  });

  it('saves a card edit with PATCH: typed limits (Persian digits accepted), no secret, and a confirmation', async () => {
    const { writes, toast } = setup([CARD], ({ method, body }) =>
      method === 'PATCH'
        ? json({ ...CARD, public_config: { ...CARD.public_config, ...body.public_config } })
        : undefined,
    );
    await screen.findByDisplayValue('6037991234567893');
    const c = within(panel('کارت‌به‌کارت'));
    await userEvent.type(await clear(c.getByDisplayValue('علی رضایی')), 'سارا احمدی');
    await userEvent.type(c.getAllByLabelText(/^حداکثر مبلغ/)[0], '۵٬۰۰۰٬۰۰۰');
    await userEvent.click(c.getByRole('button', { name: 'ذخیره اطلاعات کارت' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    const [call] = writes();
    expect([call.method, call.path]).toEqual(['PATCH', `${URL_ALL}/manual_card`]);
    expect(call.body.public_config).toEqual({
      card_number: '6037991234567893',
      holder: 'سارا احمدی',
      bank: 'ملی',
      min_amount: 10000,
      max_amount: 5000000,
      sort_order: 0,
    });
    expect(call.body.secret).toBeUndefined();
    await waitFor(() => expect(toast).toHaveBeenCalledWith('تنظیمات ذخیره شد'));
    expect(await screen.findByDisplayValue('سارا احمدی')).toBeInTheDocument();
  });

  it('turns a destination off and on with a PATCH that carries only is_enabled', async () => {
    const { writes } = setup([CARD], ({ method, body }) =>
      method === 'PATCH' ? json({ ...CARD, ...body }) : undefined,
    );
    const sw = await screen.findByRole('switch', { name: 'فعال بودن کارت‌به‌کارت' });
    expect(sw).toHaveAttribute('aria-checked', 'true');
    await userEvent.click(sw);
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].body).toEqual({ is_enabled: false });
    await waitFor(() =>
      expect(screen.getByRole('switch', { name: 'فعال بودن کارت‌به‌کارت' })).toHaveAttribute('aria-checked', 'false'),
    );
    expect(screen.getByText('کارت غیرفعال')).toBeInTheDocument();
  });

  it('shows the API field errors under the field and keeps what the admin typed', async () => {
    const message = 'شمارهٔ کارت باید ۱۶ رقم و معتبر باشد.';
    const { toast } = setup([CARD], ({ method }) =>
      method === 'PATCH'
        ? json(
            {
              error: {
                code: 'PAYMENT_CONFIG_INVALID',
                message: `تنظیمات درگاه نامعتبر است: ${message}`,
                details: { fields: { card_number: message } },
              },
            },
            422,
          )
        : undefined,
    );
    await screen.findByDisplayValue('6037991234567893');
    const c = within(panel('کارت‌به‌کارت'));
    await userEvent.type(await clear(c.getByDisplayValue('6037991234567893')), '1234');
    await userEvent.click(c.getByRole('button', { name: 'ذخیره اطلاعات کارت' }));
    expect(await c.findByText(message)).toBeInTheDocument();
    expect(c.getByDisplayValue('1234')).toBeInTheDocument();
    expect(toast).toHaveBeenCalledWith(expect.stringContaining('نامعتبر'));
  });

  it('checks the obvious mistakes locally: a max below the min cannot be saved', async () => {
    const { writes } = setup([CARD]);
    await screen.findByDisplayValue('6037991234567893');
    const c = within(panel('کارت‌به‌کارت'));
    await userEvent.type(c.getAllByLabelText(/^حداکثر مبلغ/)[0], '5000');
    expect(c.getByText('حداکثر مبلغ نباید از حداقل مبلغ کمتر باشد.')).toBeInTheDocument();
    expect(c.getByRole('button', { name: 'ذخیره اطلاعات کارت' })).toBeDisabled();
    expect(writes()).toHaveLength(0);
  });

  it('zarinpal: blank merchant id and token are not sent; a typed token replaces; the checkbox deletes', async () => {
    const { writes } = setup([ZARINPAL], ({ method }) => (method === 'PATCH' ? json(ZARINPAL) : undefined));
    await screen.findByText(/••••1234/);
    const z = () => within(panel('زرین‌پال'));
    const save = () => userEvent.click(z().getByRole('button', { name: 'ذخیره تنظیمات زرین‌پال' }));

    await save(); // nothing typed: the stored merchant id and token are kept
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect(writes()[0].path).toBe(`${URL_ALL}/zarinpal`);
    expect(writes()[0].body).toEqual({
      public_config: { sandbox: false, min_amount: null, max_amount: null, sort_order: 1 },
    });

    await userEvent.type(z().getByLabelText(/Access Token/), 'NEW-TOKEN');
    await save();
    await waitFor(() => expect(writes()).toHaveLength(2));
    expect(writes()[1].body.secret).toEqual({ access_token: 'NEW-TOKEN' });
    await waitFor(() => expect(z().getByLabelText(/Access Token/)).toHaveValue('')); // typed secrets never linger in the field

    await userEvent.click(z().getByLabelText('حذف توکن ذخیره‌شده'));
    await save();
    await waitFor(() => expect(writes()).toHaveLength(3));
    expect(writes()[2].body.secret).toEqual({ clear_access_token: true });
  });

  it('a destination that was never configured is created with PUT; its switch waits for the first save', async () => {
    const created = {
      ...CARD,
      public_config: { card_number: '6037991234567893', holder: 'علی', bank: '', sort_order: 0 },
    };
    const { writes } = setup([], ({ method }) => (method === 'PUT' ? json(created) : undefined));
    const c0 = await screen.findByRole('button', { name: 'ذخیره اطلاعات کارت' });
    expect(within(panel('کارت‌به‌کارت')).getByRole('switch', { name: 'فعال بودن کارت‌به‌کارت' })).toBeDisabled();
    expect(within(panel('زرین‌پال')).getByRole('button', { name: 'ذخیره تنظیمات زرین‌پال' })).toBeDisabled(); // merchant id required
    expect(c0).toBeDisabled();
    const c = within(panel('کارت‌به‌کارت'));
    await userEvent.type(c.getByLabelText(/^شماره کارت/), '6037991234567893');
    await userEvent.type(c.getByLabelText(/^نام صاحب کارت/), 'علی');
    await userEvent.click(c.getByRole('button', { name: 'ذخیره اطلاعات کارت' }));
    await waitFor(() => expect(writes()).toHaveLength(1));
    expect([writes()[0].method, writes()[0].path]).toEqual(['PUT', `${URL_ALL}/manual_card`]);
    expect(writes()[0].body.is_enabled).toBe(true);
    await waitFor(() =>
      expect(within(panel('کارت‌به‌کارت')).getByRole('switch', { name: 'فعال بودن کارت‌به‌کارت' })).toBeEnabled(),
    );
  });

  it('never shows empty forms after a failed load (saving one would overwrite a hidden destination), and can retry', async () => {
    let attempt = 0;
    setup(() => (++attempt === 1 ? json({ error: { message: 'down' } }, 500) : json([CARD])));
    expect(await screen.findByRole('alert')).toHaveTextContent('بارگذاری روش‌های دریافت ناموفق بود');
    expect(screen.queryByRole('button', { name: 'ذخیره اطلاعات کارت' })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'تلاش دوباره' }));
    expect(await screen.findByDisplayValue('6037991234567893')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
