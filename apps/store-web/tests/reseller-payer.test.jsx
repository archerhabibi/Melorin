// The reseller sees who paid next to each payment; an account without any identity is said to have none.
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { Payments } from '../src/reseller/ResellerData.tsx';

const res = (body) => new Response(JSON.stringify(body), { status: 200 });
const row = (id, payer) => ({ id, amount: 4000, currency: 'IRT', provider: 'manual_card', status: 'succeeded', payer });

describe('payer of a reseller payment', () => {
  it('is named from the paying account or said to be unknown', async () => {
    const rows = [
      row('p1', { name: 'Ali', telegram_username: 'ali', telegram_id: '55', email: null }),
      row('p2', null),
    ];
    render(<Payments coreFetch={vi.fn(async () => res(rows))} base="/b" notify={vi.fn()} />);
    expect(await screen.findByText('Ali · @ali · تلگرام 55')).toBeInTheDocument();
    expect(screen.getByText('ثبت نشده')).toBeInTheDocument();
  });
});
