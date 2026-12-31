import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { CheckoutDialog } from '../src/StoreDialogs.tsx';
import { Wallet } from '../src/dashboard/DashboardWallet.tsx';
import { listStoredAttempts } from '../src/attemptLock.ts';

vi.mock('../src/attemptLock.ts', () => ({
  listStoredAttempts: vi.fn(async () => []),
  updateStoredAttempt: vi.fn(async (_key, decide) => decide(null).result),
}));

const intent = {
  kind: 'purchase',
  product_id: 'product-1',
  bundle_id: 'bundle-1',
  selected_destination_id: 'destination-1',
  account_name: 'vpn_user',
  coupon_code: 'WELCOME',
};

const response = (body, status = 200) => ({ ok: status >= 200 && status < 300, status, json: async () => body });

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal('crypto', { randomUUID: () => 'idempotency-1' });
});

describe('purchase continuity', () => {
  it('navigates to wallet without making CheckoutDialog own or discard the checkout state', () => {
    const goWallet = vi.fn();
    render(
      <CheckoutDialog
        active="Orbit"
        bundle={{ name: '50 GB' }}
        selectedQuote={{ total: 750000, currency: 'IRT', wallet_balance: 0, sufficient_funds: false }}
        accountReady
        goWallet={goWallet}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: 'رفتن به کیف پول' }));
    expect(goWallet).toHaveBeenCalledOnce();
  });

  it('sends the pending purchase intent with the top-up and offers resume after approval', async () => {
    const coreFetch = vi.fn(async (path, options = {}) => {
      if (path.endsWith('/wallet/transactions')) return response({ items: [] });
      if (path.endsWith('/wallet/topups')) {
        expect(JSON.parse(options.body).purchase_intent).toEqual(intent);
        return response({
          id: 'payment-1',
          status: 'pending',
          amount: 5000,
          currency: 'IRT',
          instructions: { card_number: '6037' },
        });
      }
      if (path.endsWith('/payments/payment-1/purchase-intent')) return response({ purchase_intent: intent });
      if (path.endsWith('/payments/payment-1'))
        return response({ id: 'payment-1', status: 'succeeded', amount: 5000, currency: 'IRT' });
      return response({});
    });
    const onResumePurchase = vi.fn();
    render(
      <Wallet
        coreFetch={coreFetch}
        storeId="store-1"
        accountId="user-1"
        wallet={{ balance: 0, currency: 'IRT' }}
        purchaseIntent={intent}
        onResumePurchase={onResumePurchase}
        notify={vi.fn()}
        reload={vi.fn()}
      />,
    );
    fireEvent.change(screen.getByPlaceholderText('مبلغ'), { target: { value: '5000' } });
    fireEvent.click(screen.getByRole('button', { name: 'ایجاد درخواست' }));
    await screen.findByRole('button', { name: 'ادامه خرید قبلی' });
    fireEvent.click(screen.getByRole('button', { name: 'ادامه خرید قبلی' }));
    await waitFor(() => expect(onResumePurchase).toHaveBeenCalledWith(intent));
  });

  it('restores a pending purchase payment after a browser refresh and recovers its server intent', async () => {
    const storageKey = 'melorin:wallet-topup:store-1:user-1';
    vi.mocked(listStoredAttempts).mockResolvedValueOnce([
      [
        storageKey,
        JSON.stringify({
          amount: '5000',
          idempotencyKey: 'topup-key',
          state: 'active',
          paymentId: 'payment-1',
          purchaseIntentKey: JSON.stringify(intent),
        }),
      ],
    ]);
    const coreFetch = vi.fn(async (path) => {
      if (path.endsWith('/wallet/transactions')) return response({ items: [] });
      if (path.endsWith('/payments/payment-1/purchase-intent')) return response({ purchase_intent: intent });
      if (path.endsWith('/payments/payment-1')) return response({ id: 'payment-1', status: 'succeeded' });
      return response({});
    });
    const onResumePurchase = vi.fn();
    render(
      <Wallet
        coreFetch={coreFetch}
        storeId="store-1"
        accountId="user-1"
        wallet={{ balance: 5000, currency: 'IRT' }}
        purchaseIntent={intent}
        notify={vi.fn()}
        reload={vi.fn()}
        onResumePurchase={onResumePurchase}
      />,
    );
    await screen.findByRole('button', { name: 'ادامه خرید قبلی' });
    fireEvent.click(screen.getByRole('button', { name: 'ادامه خرید قبلی' }));
    await waitFor(() => expect(onResumePurchase).toHaveBeenCalledWith(intent));
  });
});
