import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Tickets } from '../src/Dashboard.tsx';

// A closed ticket is final: the customer sees why, cannot reply or re-open, and is offered a new ticket instead.
const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const NOW = '2026-12-18T10:00:00Z';
const CLOSED_MSG = 'این تیکت بسته شده و دیگر باز نمی‌شود؛ برای ادامه یک تیکت جدید ثبت کنید.';
const ticket = (over = {}) => ({
  id: 't1',
  number: 'A1B2C3',
  subject: 'اتصال برقرار نمی‌شود',
  status: 'closed',
  priority: 'high',
  created_at: NOW,
  updated_at: NOW,
  ...over,
});

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn(); // jsdom has no layout, so no scrolling
});

function setup(t, { onMessage } = {}) {
  const calls = [];
  const coreFetch = vi.fn(async (path, opts = {}) => {
    const method = opts.method || 'GET';
    calls.push([method, path, opts.body]);
    if (path === '/api/v1/stores/s1/tickets' && method === 'GET') return json([t]);
    if (path === '/api/v1/tickets/t1/messages' && method === 'GET')
      return json([{ id: 'm1', is_staff: false, is_internal: false, body: 'سلام', created_at: NOW }]);
    if (path === '/api/v1/tickets/t1/messages' && method === 'POST') return onMessage();
    if (path === '/api/v1/tickets/t1' && method === 'PATCH') return json({ ...t, status: 'closed' });
    return json({});
  });
  const notify = vi.fn();
  render(<Tickets coreFetch={coreFetch} storeId="s1" notify={notify} />);
  return { calls, notify };
}

const openThread = async (subject = 'اتصال برقرار نمی‌شود') => userEvent.click(await screen.findByText(subject));

describe('closed ticket (customer web)', () => {
  it('shows a clear message instead of the reply form, with no re-open button', async () => {
    const { calls } = setup(ticket());
    await openThread();
    expect(await screen.findByTestId('ticket-closed-notice')).toHaveTextContent('برای ادامه تیکت جدید ثبت کنید');
    expect(screen.queryByLabelText('پیام شما')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /بازگشایی/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'ارسال' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'ویرایش موضوع' })).not.toBeInTheDocument();
    expect(calls.filter(([m]) => m !== 'GET')).toEqual([]); // nothing was written
  });

  it('offers a new ticket that refers to the closed one', async () => {
    setup(ticket());
    await openThread();
    await userEvent.click(await screen.findByRole('button', { name: 'ثبت تیکت جدید' }));
    const subject = await screen.findByPlaceholderText(/موضوع/);
    expect(subject).toHaveValue('پیگیری تیکت #A1B2C3: اتصال برقرار نمی‌شود');
  });

  it('follows the server when it refuses a reply with 409 TICKET_CLOSED (closed from another device)', async () => {
    const { notify } = setup(ticket({ status: 'open' }), {
      onMessage: () => json({ error: { code: 'TICKET_CLOSED', message: CLOSED_MSG } }, 409),
    });
    await openThread();
    await userEvent.type(await screen.findByLabelText('پیام شما'), 'هنوز مشکل دارم');
    await userEvent.click(screen.getByRole('button', { name: 'ارسال' }));
    await waitFor(() => expect(screen.getByTestId('ticket-closed-notice')).toBeInTheDocument());
    expect(notify).toHaveBeenCalledWith(CLOSED_MSG);
    expect(screen.queryByLabelText('پیام شما')).not.toBeInTheDocument();
  });

  it('asks for confirmation before closing, and a closed ticket offers no way back', async () => {
    const { calls } = setup(ticket({ status: 'open' }));
    await openThread();
    await userEvent.click(await screen.findByRole('button', { name: 'بستن تیکت' }));
    expect(calls.some(([m]) => m === 'PATCH')).toBe(false); // the first click only asks
    expect(screen.getByRole('alertdialog')).toHaveTextContent('بستن نهایی است');
    await userEvent.click(screen.getAllByRole('button', { name: 'بستن تیکت' }).at(-1));
    await waitFor(() => expect(calls.filter(([m]) => m === 'PATCH')).toHaveLength(1));
    expect(JSON.parse(calls.find(([m]) => m === 'PATCH')[2])).toEqual({ status: 'closed' });
    expect(await screen.findByTestId('ticket-closed-notice')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /بازگشایی/ })).not.toBeInTheDocument();
  });
});
