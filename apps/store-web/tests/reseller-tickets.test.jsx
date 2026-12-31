import { describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ResellerTickets from '../src/reseller/ResellerTickets.tsx';

const res = (body, status = 200) => new Response(JSON.stringify(body), { status });
const base = '/api/v1/stores/s1/reseller';
const ticket = {
  id: 't1',
  number: 'A00001',
  subject: 'قطعی',
  status: 'open',
  updated_at: '2026-12-31T00:00:00Z',
  message_count: 1,
  last_message: 'وصل نمی‌شود',
  customer: { name: 'ali', email: 'ali@example.com' },
};
const message = {
  id: 'm1',
  sender: 'customer',
  sender_name: 'ali',
  body: 'وصل نمی‌شود',
  created_at: ticket.updated_at,
};

function setup({ items = [ticket], listStatus = 200, post } = {}) {
  const calls = [];
  const coreFetch = vi.fn(async (path, o = {}) => {
    calls.push([o.method || 'GET', path, o.body]);
    if (o.method === 'POST') return post ? post() : res({}, 201);
    if (path.startsWith(`${base}/tickets?`))
      return res({ items, total: items.length, limit: 20, offset: 0 }, listStatus);
    return res({ ...ticket, messages: [message] });
  });
  const notify = vi.fn();
  render(<ResellerTickets coreFetch={coreFetch} base={base} notify={notify} />);
  return { calls, notify };
}

describe('reseller tickets (تیکت مشتریان)', () => {
  it('opens a ticket and sends the reply to the reseller route', async () => {
    const { calls } = setup();
    await userEvent.click(await screen.findByRole('button', { name: /قطعی/ }));
    await userEvent.type(await screen.findByLabelText('متن پاسخ'), ' بررسی شد ');
    await userEvent.click(screen.getByRole('button', { name: /ارسال پاسخ/ }));
    await waitFor(() => expect(screen.getByLabelText('متن پاسخ')).toHaveValue(''));
    const post = calls.find(([m]) => m === 'POST');
    expect(post[1]).toBe(`${base}/tickets/t1/messages`);
    expect(JSON.parse(post[2])).toEqual({ body: 'بررسی شد', attachment_id: null });
  });

  it('keeps the typed reply when the server refuses it, and shows why', async () => {
    const { notify } = setup({ post: () => res({ error: { message: 'بسته شده' } }, 409) });
    await userEvent.click(await screen.findByRole('button', { name: /قطعی/ }));
    await userEvent.type(await screen.findByLabelText('متن پاسخ'), 'سلام');
    await userEvent.click(screen.getByRole('button', { name: /ارسال پاسخ/ }));
    await waitFor(() => expect(notify).toHaveBeenCalledWith('بسته شده'));
    expect(screen.getByLabelText('متن پاسخ')).toHaveValue('سلام');
  });

  it('closes only after a second, explicit confirmation', async () => {
    const { calls } = setup();
    await userEvent.click(await screen.findByRole('button', { name: /قطعی/ }));
    await userEvent.click(await screen.findByRole('button', { name: 'بستن تیکت' }));
    expect(calls.some(([m]) => m === 'POST')).toBe(false);
    await userEvent.click(screen.getByRole('button', { name: 'بله، بسته شود' }));
    await waitFor(() => expect(calls.some(([m, p]) => m === 'POST' && p === `${base}/tickets/t1/close`)).toBe(true));
  });

  it('shows a priority the customer set, in the list and in the ticket', async () => {
    const coreFetch = vi.fn(async (path) =>
      path.startsWith(`${base}/tickets?`)
        ? res({ items: [{ ...ticket, priority: 'high' }], total: 1, limit: 20, offset: 0 })
        : res({ ...ticket, priority: 'high', messages: [message] }),
    );
    render(<ResellerTickets coreFetch={coreFetch} base={base} notify={vi.fn()} />);
    const row = await screen.findByRole('button', { name: /قطعی/ });
    expect(row).toHaveTextContent('اولویت مهم');
    await userEvent.click(row);
    await screen.findByLabelText('متن پاسخ');
    expect(screen.getByText(/اولویت مهم/)).toBeInTheDocument();
  });

  it('a failed load is an error with a retry, not an empty list', async () => {
    setup({ listStatus: 500 });
    expect(await screen.findByRole('alert')).toHaveTextContent('ناموفق');
    expect(screen.queryByText('تیکتی از مشتریان شما نیست.')).toBeNull();
  });

  it('filters by status from the server', async () => {
    const { calls } = setup({ items: [] });
    expect(await screen.findByText('تیکتی از مشتریان شما نیست.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'بسته' }));
    await waitFor(() => expect(calls.some(([, p]) => p.endsWith('offset=0&status=closed'))).toBe(true));
  });
});

describe('reseller tickets: a page that emptied', () => {
  it('goes back to the first page instead of saying there are no tickets', async () => {
    let answered = false; // the only ticket of page 2 leaves the list while it is being handled
    const coreFetch = vi.fn(async (path) => {
      if (!path.startsWith(`${base}/tickets?`)) return res({ ...ticket, messages: [message] });
      const second = path.includes('offset=20');
      if (second && answered) return res({ items: [], total: 20, limit: 20, offset: 20 });
      return res({ items: [ticket], total: answered ? 20 : 21, limit: 20, offset: second ? 20 : 0 });
    });
    render(<ResellerTickets coreFetch={coreFetch} base={base} notify={vi.fn()} />);
    await userEvent.click(await screen.findByRole('button', { name: 'بعدی' }));
    await userEvent.click(await screen.findByRole('button', { name: /قطعی/ }));
    answered = true;
    await userEvent.click(await screen.findByRole('button', { name: 'همهٔ تیکت‌ها' }));
    await waitFor(() =>
      expect(coreFetch.mock.calls.filter(([p]) => p.endsWith('limit=20&offset=0')).length).toBeGreaterThan(1),
    );
    expect(await screen.findByRole('button', { name: /قطعی/ })).toBeInTheDocument();
    expect(screen.queryByText('تیکتی از مشتریان شما نیست.')).toBeNull();
  });
});
