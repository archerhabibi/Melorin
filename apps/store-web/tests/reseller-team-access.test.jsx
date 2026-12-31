// An additional reseller account (role "manager") gets the panel; what the server keeps for the primary account is closed to it.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import Reseller from '../src/Reseller.tsx';

const res = (body, status = 200) => new Response(JSON.stringify(body), { status });

function stub(stores) {
  return vi.fn(async (path) => {
    if (path === '/api/v1/me/stores') return res(stores);
    if (/\/(api-credentials|webhooks|payment-config)$/.test(path)) return res([]);
    return res({}, 404);
  });
}

const store = (role, id = 's1') => ({ id, name: `shop-${id}`, kind: 'reseller', role, currency: 'IRT' });
const panel = () => screen.findByRole('navigation', { name: 'بخش‌های پنل نماینده' });
const open = async (name) => userEvent.click(screen.getByRole('button', { name }));
const NOTICE = 'تغییر این بخش فقط با حساب اصلی نماینده انجام می‌شود.';

afterEach(() => vi.restoreAllMocks());

describe('reseller panel for additional accounts', () => {
  it('opens for a manager and keeps the primary-only forms closed', async () => {
    render(<Reseller coreFetch={stub([store('manager')])} notify={vi.fn()} />);
    await panel();
    await open('کلیدهای API');
    expect(screen.getByText(NOTICE)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'ساخت کلید' })).toBeNull();
    await open('وبهوک‌ها');
    expect(screen.getByText(NOTICE)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'ساخت وبهوک' })).toBeNull();
  });

  it('leaves the primary account everything', async () => {
    render(<Reseller coreFetch={stub([store('owner')])} notify={vi.fn()} />);
    await panel();
    await open('کلیدهای API');
    expect(screen.getByRole('button', { name: 'ساخت کلید' })).toBeInTheDocument();
    expect(screen.queryByText(NOTICE)).toBeNull();
  });

  it('prefers the own store to a managed one', async () => {
    render(<Reseller coreFetch={stub([store('manager', 'a'), store('owner', 'b')])} notify={vi.fn()} />);
    expect(await screen.findByRole('heading', { name: 'shop-b' })).toBeInTheDocument();
  });

  it('gives a customer of the store no panel', async () => {
    render(<Reseller coreFetch={stub([store('customer')])} notify={vi.fn()} />);
    await screen.findByText('فروش همکاری');
    expect(screen.queryByRole('navigation', { name: 'بخش‌های پنل نماینده' })).toBeNull();
  });
});
