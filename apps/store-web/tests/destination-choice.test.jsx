// A chosen destination can stop being sellable between opening the page and paying: the list on the page is then stale.
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import App from '../src/App.tsx';
import { clearTokens, setTokens } from '../src/auth.ts';
import { resetAttemptStorage } from './attemptStorage.js';

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const full = () => json({ error: { code: 'DESTINATION_UNAVAILABLE', message: 'مقصد انتخاب‌شده پر است' } }, 409);
const quoted = () => json({ total: 100, currency: 'IRT', sufficient_funds: true, wallet_balance: 500 });

/** Core stub: the first read of the bundle list offers three destinations, later reads no longer offer the first one. */
function stubCore({ quote, order }) {
  let reads = 0;
  const all = [
    { id: 'd1', label: 'آلمان' },
    { id: 'd2', label: 'هلند' },
    { id: 'd3', label: 'ترکیه' },
  ];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input, init) => {
      const url = String(input?.url || input);
      if (url.includes('/api/v1/stores/by-domain/')) return json({ id: 's1', name: 'Shop' });
      if (url.endsWith('/stores/s1/bundles')) {
        reads += 1;
        return json([
          {
            id: 'b1',
            name: 'Bundle',
            selection_mode: 'manual',
            naming_mode: 'automatic',
            destinations: reads === 1 ? all : all.slice(1),
          },
        ]);
      }
      if (url.endsWith('/stores/s1/bundles/b1/packages'))
        return json([{ product_id: 'p1', name: 'Plan', price: 100, duration_days: 30, traffic_gb: 10 }]);
      if (url.endsWith('/checkout/quote')) return quote();
      if (url.endsWith('/stores/s1/orders') && init?.method === 'POST') return order();
      if (url.endsWith('/api/v1/me')) return json({ id: 'u1' });
      if (url.endsWith('/wallet')) return json({ balance: 500, currency: 'IRT' });
      if (url.endsWith('/orders')) return json([]);
      return json({ detail: 'not found' }, 404);
    }),
  );
  return () => reads;
}

beforeEach(async () => {
  await resetAttemptStorage();
  Element.prototype.scrollIntoView = vi.fn();
  window.location.hash = '';
  setTokens({ access_token: 'token' });
});
afterEach(() => {
  clearTokens();
  vi.unstubAllGlobals();
});

async function pickGermanyAndOpenPlan() {
  render(<App />);
  await userEvent.click(await screen.findByRole('button', { name: 'آلمان' }));
  await userEvent.click(await screen.findByRole('button', { name: /Plan/ }));
}

async function expectChoiceAskedAgain(reads) {
  expect(await screen.findByText('مقصد انتخاب‌شده پر است')).toBeInTheDocument();
  await waitFor(() => expect(reads()).toBe(2));
  const other = await screen.findByRole('button', { name: 'هلند' });
  expect(other).toHaveAttribute('aria-pressed', 'false');
  expect(screen.queryByRole('button', { name: 'آلمان' })).toBeNull();
  expect(screen.queryByRole('dialog')).toBeNull();
}

it('a refused quote drops the choice and reads the list again', async () => {
  const reads = stubCore({ quote: full, order: full });
  await pickGermanyAndOpenPlan();
  await expectChoiceAskedAgain(reads);
});

it('a refused order closes the checkout, drops the choice and reads the list again', async () => {
  const reads = stubCore({ quote: quoted, order: full });
  await pickGermanyAndOpenPlan();
  const pay = await screen.findByRole('button', { name: /پرداخت از کیف پول و ثبت سفارش/ });
  await waitFor(() => expect(pay).toBeEnabled());
  await userEvent.click(pay);
  await expectChoiceAskedAgain(reads);
});
