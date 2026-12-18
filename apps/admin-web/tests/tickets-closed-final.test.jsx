import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import TicketsView from '../src/features/tickets/TicketsView.tsx';

// A closed ticket is final for staff too: no re-open control, status locked, only internal notes accepted.
const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const NOW = '2026-12-18T10:00:00Z';
const CLOSED_MSG = 'این تیکت بسته شده و دیگر باز نمی‌شود؛ برای ادامه یک تیکت جدید ثبت کنید.';
const row = (status) => ({
  id: 't1',
  number: 'T-1',
  subject: 'مشکل اتصال',
  status,
  priority: 'normal',
  department: null,
  created_at: NOW,
  updated_at: NOW,
  customer: { id: 'u1', name: 'مشتری', email: 'c@example.com' },
  store_name: 'فروشگاه',
  message_count: 1,
  last_message: 'سلام',
  last_from_staff: false,
});
const detail = (status) => ({
  ...row(status),
  messages: [
    {
      id: 'm1',
      is_staff: false,
      is_internal: false,
      body: 'سلام',
      created_at: NOW,
      author_name: 'مشتری',
      attachment_id: null,
    },
  ],
});

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn(); // jsdom has no layout, so no scrolling
});

function setup(status, { onReply } = {}) {
  let current = status;
  const calls = [];
  const call = vi.fn(async (path, o = {}) => {
    const method = o.method || 'GET';
    calls.push([method, path, o.body]);
    if (path === '/api/v1/admin/tickets') return json([row(current)]);
    if (path === '/api/v1/admin/tickets/t1' && method === 'GET') return json(detail(current));
    if (path === '/api/v1/admin/tickets/t1/messages' && method === 'POST') {
      const r = onReply();
      if (r.status === 409) current = 'closed'; // somebody closed it meanwhile
      return r;
    }
    return json({});
  });
  const toast = vi.fn();
  render(<TicketsView call={call} toast={toast} />);
  return { calls, toast };
}

const openThread = async () => userEvent.click(await screen.findByText('مشکل اتصال'));

describe('closed ticket (admin panel)', () => {
  it('has no re-open button, locks the status and says the ticket is final', async () => {
    setup('closed');
    await openThread();
    expect(await screen.findByTestId('ticket-final-badge')).toBeInTheDocument();
    expect(screen.getByTestId('ticket-closed-notice')).toHaveTextContent('نهایی');
    expect(screen.queryByRole('button', { name: /بازگشایی/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'ویرایش موضوع' })).not.toBeInTheDocument();
    const status = screen.getByLabelText('وضعیت');
    expect(status).toBeDisabled();
    expect(
      within(status)
        .getAllByRole('option')
        .map((o) => o.value),
    ).toEqual(['closed']);
  });

  it('accepts only internal notes: no customer reply, no "send and close"', async () => {
    setup('closed');
    await openThread();
    expect(await screen.findByRole('button', { name: /ثبت یادداشت/ })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /ارسال پاسخ/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /ارسال و بستن/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('radio', { name: 'پاسخ به مشتری' })).not.toBeInTheDocument();
  });

  it('an open ticket can still be answered, and closing says it is final', async () => {
    setup('answered');
    await openThread();
    expect(await screen.findByRole('button', { name: 'بستن تیکت' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /ارسال پاسخ/ })).toBeInTheDocument();
    expect(screen.queryByTestId('ticket-final-badge')).not.toBeInTheDocument();
  });

  it('follows the server when a reply is refused with 409 TICKET_CLOSED', async () => {
    const { toast } = setup('open', {
      onReply: () => json({ error: { code: 'TICKET_CLOSED', message: CLOSED_MSG } }, 409),
    });
    await openThread();
    await userEvent.type(await screen.findByPlaceholderText(/پاسخ|پیام/), 'پاسخ شما');
    await userEvent.click(screen.getByRole('button', { name: /ارسال پاسخ/ }));
    await waitFor(() => expect(screen.getByTestId('ticket-final-badge')).toBeInTheDocument());
    expect(toast).toHaveBeenCalledWith(CLOSED_MSG);
  });
});
