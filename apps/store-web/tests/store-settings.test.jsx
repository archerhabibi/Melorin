// Phase C: the storefront shows what the store set about itself; unset or unexpected values leave the page's own defaults.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import App from '../src/App.tsx';
import { cleanStoreSettings, primaryVars } from '../src/storeBrand.tsx';

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const DEFAULT_INTRO = /قیمت‌گذاری شفاف/;
const DEFAULT_RULES = /استفاده غیرقانونی/;

function stubCore(extra) {
  const store = { id: 's1', name: 'Paris VPN', branding: null, bot_messages: null, ...extra };
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input) => {
      const url = String(input?.url || input);
      if (url.includes('/api/v1/stores/by-domain/') || url.endsWith('/api/v1/stores/main')) return json(store);
      if (url.endsWith('/api/v1/stores/s1/bundles')) return json([]);
      return json({ detail: 'not found' }, 404);
    }),
  );
}

const color = () => document.documentElement.style.getPropertyValue('--primary');

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  window.location.hash = '';
});
afterEach(() => vi.unstubAllGlobals());

describe('store settings on the website', () => {
  it('shows the headline, introduction, support, contact and rules, and uses the main colour', async () => {
    stubCore({
      branding: {
        primary_color: '#aa0000',
        support_url: 'https://t.me/paris_help',
        contact: '09120000000',
        headline: 'اینترنت پاریس',
        intro: 'خط اول',
      },
      bot_messages: { support: 'هر روز پاسخ‌گو هستیم', rules: 'اشتراک‌گذاری ممنوع' },
    });
    render(<App />);
    await screen.findByRole('heading', { level: 1, name: 'اینترنت پاریس' });
    expect(screen.getByText('خط اول')).toBeInTheDocument();
    expect(screen.queryByText(DEFAULT_INTRO)).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'ارتباط با پشتیبانی' })).toHaveAttribute('href', 'https://t.me/paris_help');
    expect(screen.getByText('09120000000')).toBeInTheDocument();
    expect(screen.getByText('هر روز پاسخ‌گو هستیم')).toBeInTheDocument();
    expect(screen.getByText('اشتراک‌گذاری ممنوع')).toBeInTheDocument(); // instead of the page's generic terms
    expect(screen.queryByText(DEFAULT_RULES)).not.toBeInTheDocument();
    await waitFor(() => expect(color()).toBe('170 0 0'));
    expect(document.documentElement.style.getPropertyValue('--onprimary')).toBe('255 255 255');
  });

  it('keeps the defaults for a store that set nothing', async () => {
    stubCore({});
    render(<App />);
    await screen.findByText(/© .*Paris VPN/);
    expect(screen.getByRole('heading', { level: 1 }).textContent).toContain('آزادتر');
    expect(screen.getByText(DEFAULT_INTRO)).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'پشتیبانی' })).not.toBeInTheDocument();
    expect(screen.getByText(DEFAULT_RULES)).toBeInTheDocument();
    expect(color()).toBe('');
  });

  it('ignores a link or colour of another shape', () => {
    expect(cleanStoreSettings({ primary_color: 'red', support_url: 'javascript:alert(1)', headline: 5 }, null)).toEqual(
      {},
    );
    expect(cleanStoreSettings({ support_url: 'tg://resolve?domain=x' }, null).supportUrl).toBe('tg://resolve?domain=x');
  });

  it('writes dark text on a light colour and white on a dark one', () => {
    expect(primaryVars('#f7c85c')).toEqual(['247 200 92', '0 0 0']);
    expect(primaryVars('#10233f')).toEqual(['16 35 63', '255 255 255']);
  });
});
