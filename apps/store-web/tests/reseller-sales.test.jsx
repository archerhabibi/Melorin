import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ResellerSales from '../src/ResellerSales.tsx';

const res = (body, status = 200) => new Response(JSON.stringify(body), { status });
const BASE = '/api/v1/stores/s1/reseller';
const order = (over = {}) => ({
  id: 'o1',
  number: 'ORD-1',
  kind: 'purchase',
  status: 'completed',
  total: 750000,
  reseller_cost: 500000,
  currency: 'IRT',
  customer_name: 'مینا',
  username: 'mina_1',
  created_at: '2026-12-30T08:00:00Z',
  return_open: false,
  refundable: true,
  ...over,
});
const ret = (over = {}) => ({
  id: 'r1',
  status: 'pending_admin',
  reason: 'slow_speed',
  username: 'mina_1',
  customer_name: 'مینا',
  order_number: 'ORD-1',
  refund_amount: 722930,
  deducted_amount: 27070,
  currency: 'IRT',
  used_bytes: 2 * 1024 ** 3,
  limit_bytes: 50 * 1024 ** 3,
  returns_in_window: 3,
  requested_at: '2026-12-30T09:00:00Z',
  ...over,
});
function setup({ orders = [order()], returns = [ret()], quote } = {}) {
  const calls = [];
  const notify = vi.fn();
  const coreFetch = vi.fn(async (path, o = {}) => {
    calls.push([o.method || 'GET', path, o.body]);
    if (o.method) return res({ ok: true });
    if (path.includes('refund-quote'))
      return res(
        quote || {
          customer_refund: 750000,
          reseller_cost: 500000,
          cost_returned: 453000,
          currency: 'IRT',
          message: 'به نسبت حجم مصرف‌نشده',
        },
      );
    if (path.includes('account-returns')) return res(returns);
    return res(orders);
  });
  render(<ResellerSales coreFetch={coreFetch} base={BASE} notify={notify} />);
  return { calls, notify };
}
const posts = (calls) => calls.filter(([m]) => m === 'POST');

describe('reseller sales and returns', () => {
  it('shows the quote first and refunds only with a reason', async () => {
    const { calls } = setup({ returns: [] });
    await userEvent.click(await screen.findByRole('button', { name: 'استرداد' }));
    expect(await screen.findByText('به نسبت حجم مصرف‌نشده')).toBeInTheDocument();
    expect(posts(calls)).toHaveLength(0);
    const confirm = screen.getAllByRole('button', { name: 'استرداد' }).at(-1);
    expect(confirm).toBeDisabled();
    await userEvent.type(screen.getByLabelText('دلیل استرداد'), 'درخواست مشتری');
    await userEvent.click(confirm);
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    expect(posts(calls)[0][1]).toBe(`${BASE}/orders/o1/refund`);
    expect(JSON.parse(posts(calls)[0][2])).toEqual({ reason: 'درخواست مشتری' });
  });

  it('approves a waiting return only after confirmation', async () => {
    const { calls } = setup();
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValue(true);
    const approve = await screen.findByRole('button', { name: 'تأیید' });
    await userEvent.click(approve);
    expect(posts(calls)).toHaveLength(0);
    await userEvent.click(approve);
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    expect(posts(calls)[0][1]).toBe(`${BASE}/account-returns/r1/approve`);
    confirm.mockRestore();
  });

  it('rejects a return with a reason', async () => {
    const { calls } = setup();
    await userEvent.click(await screen.findByRole('button', { name: 'رد' }));
    await userEvent.type(screen.getByLabelText('دلیل رد'), 'مصرف شده است');
    await userEvent.click(screen.getByRole('button', { name: 'رد درخواست' }));
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    expect(posts(calls)[0][1]).toBe(`${BASE}/account-returns/r1/reject`);
  });

  it('offers no refund for an order with an open return', async () => {
    setup({ orders: [order({ refundable: false, return_open: true })], returns: [] });
    expect(await screen.findByText(/مرجوعی باز/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'استرداد' })).not.toBeInTheDocument();
  });
});
