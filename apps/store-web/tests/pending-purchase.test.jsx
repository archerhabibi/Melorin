import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import Dashboard from '../src/Dashboard.tsx';
import {
  PENDING_TTL_MS,
  forgetPendingPurchase,
  openWalletOnDashboard,
  readPendingPurchase,
  savePendingPurchase,
} from '../src/pendingPurchase.ts';

const envelope = { account_id: 'user-1', store_id: 'store-1', intent: { kind: 'purchase', product_id: 'p-1' } };
const response = (body) => ({ ok: true, status: 200, json: async () => body });

const openDashboard = () =>
  render(
    <Dashboard
      coreFetch={vi.fn(async () => response({ items: [], unread: 0 }))}
      storeId="store-1"
      account={{ id: 'user-1', display_name: 'Ali' }}
      wallet={{ balance: 0, currency: 'IRT' }}
      orders={[]}
      notify={vi.fn()}
      reload={vi.fn()}
      onGoogleRelogin={vi.fn()}
      purchaseIntent={envelope.intent}
    />,
  );

describe('unfinished checkout', () => {
  afterEach(() => {
    cleanup();
    localStorage.clear();
    sessionStorage.clear();
  });

  it('opens the wallet tab after the checkout sends the customer there', async () => {
    savePendingPurchase(envelope);
    openWalletOnDashboard();
    openDashboard();
    expect(await screen.findByPlaceholderText('مبلغ')).toBeTruthy();
  });

  it('survives a browser restart and still leads back to the wallet', async () => {
    savePendingPurchase(envelope);
    sessionStorage.clear(); // what closing the browser does
    expect(readPendingPurchase()).toMatchObject(envelope);
    openDashboard();
    expect(await screen.findByPlaceholderText('مبلغ')).toBeTruthy();
  });

  it('expires together with the server-side purchase intent', () => {
    vi.useFakeTimers();
    try {
      savePendingPurchase(envelope);
      vi.advanceTimersByTime(PENDING_TTL_MS - 1);
      expect(readPendingPurchase()).toMatchObject(envelope);
      vi.advanceTimersByTime(1);
      expect(readPendingPurchase()).toBeNull();
      expect(localStorage.length).toBe(0);
    } finally {
      vi.useRealTimers();
    }
  });

  it('is forgotten once the order is placed or the customer signs out', () => {
    savePendingPurchase(envelope);
    openWalletOnDashboard();
    forgetPendingPurchase();
    expect(readPendingPurchase()).toBeNull();
    expect(sessionStorage.length).toBe(0);
  });
});
