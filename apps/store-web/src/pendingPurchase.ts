// The customer's unfinished checkout, kept across a wallet top-up, a page refresh and a browser restart.
// It holds a *selection* only (ids, the chosen account name, the coupon code): never a token, a price or a balance.
// Core re-quotes before anything is charged.
import type { Json } from './types';

const PENDING_KEY = 'melorin:pending-purchase';
const TAB_KEY = 'melorin:dashboard-tab';
// Core keeps the server-side purchase intent for seven days; the remembered selection must not outlive it.
export const PENDING_TTL_MS = 7 * 24 * 60 * 60 * 1000;

export function readPendingPurchase(): Json {
  try {
    const saved = JSON.parse(localStorage.getItem(PENDING_KEY) || 'null');
    if (!saved) return null;
    if (Date.now() - saved.saved_at < PENDING_TTL_MS) return saved;
    localStorage.removeItem(PENDING_KEY); // expired, or written without a timestamp
    return null;
  } catch {
    return null;
  }
}

/** Returns false when the browser refuses to store it, so the caller can tell the customer. */
export function savePendingPurchase(envelope: Json): boolean {
  try {
    localStorage.setItem(PENDING_KEY, JSON.stringify({ ...envelope, saved_at: Date.now() }));
    return true;
  } catch {
    return false;
  }
}

export function forgetPendingPurchase(): void {
  try {
    localStorage.removeItem(PENDING_KEY);
    sessionStorage.removeItem(TAB_KEY);
  } catch {
    /* Storage is optional; the server-side payment intent stays owner-scoped. */
  }
}

/** One-shot hint for the next dashboard mount in this tab. */
export function openWalletOnDashboard(): void {
  try {
    sessionStorage.setItem(TAB_KEY, 'wallet');
  } catch {
    /* The pending purchase still opens the wallet tab. */
  }
}

export function takeDashboardTab(): string | null {
  try {
    const tab = sessionStorage.getItem(TAB_KEY);
    sessionStorage.removeItem(TAB_KEY);
    return tab;
  } catch {
    return null;
  }
}
