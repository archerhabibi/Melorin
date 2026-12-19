// The storefront speaks in the STORE's own name (docs/06 ADR-R3). "Melorin" is the platform's name, never assumed to be a store's:
// the main store and every reseller's site show whatever their owner called them, taken from `GET /stores/by-domain/...` or
// `/stores/main`. Until that name is known (or when Core is down) the text stays neutral instead of borrowing the platform's.
import { createContext, useContext, useEffect } from 'react';

export const NEUTRAL_STORE_NAME = 'فروشگاه';
export const STORE_TAGLINE = 'سرویس VPN ساده و پایدار';

/** Where a store's logo can be fetched (`StoreOut.logo`). Every URL carries the logo's version, so the browser may cache it for a year. */
export type StoreLogo = {
  version: string;
  favicon_url: string; // 32 px: browser tab
  url: string; // 64 px: header badge
  url_2x: string; // 128 px: header badge, high-density screens
  apple_touch_url: string; // 180 px
  large_url: string; // 512 px: login card
};
export type StoreBrand = { name: string; loading: boolean; logo?: StoreLogo | null };

/** The tab icon the server answers for the visited host when the store has no logo (an SVG with the first letter of its name). */
export const SITE_ICON = '/api/v1/site/icon?size=32';

const StoreBrandContext = createContext<StoreBrand>({ name: NEUTRAL_STORE_NAME, loading: false, logo: null });

export const StoreBrandProvider = StoreBrandContext.Provider;

export function useStoreBrand(): StoreBrand {
  return useContext(StoreBrandContext);
}

/** The name as received: a string with whitespace collapsed, else '' (older or mocked Core answers carry no name). */
export function cleanStoreName(raw: unknown): string {
  return typeof raw === 'string' ? raw.replace(/\s+/g, ' ').trim() : '';
}

// A logo URL is only ever used when it points at this site's own logo endpoint: a store answer that carries anything else
// (an absolute URL, `javascript:`, a path elsewhere) is treated as "no logo" and never reaches an <img> or <link>.
const LOGO_URL = /^\/api\/v1\/stores\/[\w-]+\/logo\/\d+\?v=\w+$/;
const LOGO_KEYS = ['favicon_url', 'url', 'url_2x', 'apple_touch_url', 'large_url'] as const;

/** `StoreOut.logo` as received: a complete, same-origin set of logo URLs, else null (the monogram is shown). */
export function cleanStoreLogo(raw: unknown): StoreLogo | null {
  if (!raw || typeof raw !== 'object') return null;
  const r = raw as Record<string, unknown>;
  if (typeof r.version !== 'string' || !r.version) return null;
  const urls: Record<string, string> = {};
  for (const k of LOGO_KEYS) {
    const v = r[k];
    if (typeof v !== 'string' || !LOGO_URL.test(v)) return null;
    urls[k] = v;
  }
  return { version: r.version, ...urls } as StoreLogo;
}

/** The emblem letter: the first letter or digit of the name (upper-cased for Latin scripts), a dot when there is none. */
export function storeMonogram(name: string): string {
  const first = Array.from(name).find((ch) => /[\p{L}\p{N}]/u.test(ch));
  return first ? first.toLocaleUpperCase() : '•';
}

/** Set (or, with `href` null, remove) the one `<link rel=…>` of the document head. */
function setHeadLink(rel: string, href: string | null): void {
  let el = document.head.querySelector<HTMLLinkElement>(`link[rel="${rel}"]`);
  if (!href) {
    el?.remove();
    return;
  }
  if (!el) {
    el = document.createElement('link');
    el.rel = rel;
    document.head.appendChild(el);
  }
  if (el.getAttribute('href') !== href) el.setAttribute('href', href);
}

/** Page title, meta description and tab icon in the store's name and logo; the static HTML shell is neutral. */
export function useDocumentBrand({ name, loading, logo }: StoreBrand): void {
  const favicon = logo?.favicon_url ?? null;
  const touch = logo?.apple_touch_url ?? null;
  useEffect(() => {
    if (loading) return;
    setHeadLink('icon', favicon ?? SITE_ICON); // no logo: the server's monogram for this host
    setHeadLink('apple-touch-icon', touch);
  }, [loading, favicon, touch]);
  useEffect(() => {
    if (loading) return;
    document.title = `${name} | ${STORE_TAGLINE}`;
    document
      .querySelector('meta[name="description"]')
      ?.setAttribute('content', `${name}؛ خرید و تمدید سرویس VPN با کیف پول، تحویل خودکار و پشتیبانی تیکتی.`);
  }, [name, loading]);
}
