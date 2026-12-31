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
/** What a store says about itself (`StoreOut.branding` and `bot_messages`); unset = the page's own default. */
export type StoreSettings = {
  primaryColor?: string;
  supportUrl?: string;
  contact?: string;
  headline?: string;
  intro?: string;
  support?: string;
  rules?: string;
};
export type StoreBrand = { name: string; loading: boolean; logo?: StoreLogo | null; settings?: StoreSettings };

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

/** `StoreOut.branding` + `bot_messages` as received. Core validates them; a colour or link of another shape is ignored here too. */
export function cleanStoreSettings(branding: unknown, texts: unknown): StoreSettings {
  const b = (branding || {}) as Record<string, unknown>;
  const t = (texts || {}) as Record<string, unknown>;
  const text = (v: unknown) => (typeof v === 'string' && v.trim() ? v.trim() : undefined);
  const color = text(b.primary_color);
  const link = text(b.support_url);
  return {
    primaryColor: color && /^#[0-9a-f]{6}$/i.test(color) ? color : undefined,
    supportUrl: link && /^(https|tg):/i.test(link) ? link : undefined,
    contact: text(b.contact),
    headline: text(b.headline),
    intro: text(b.intro),
    support: text(t.support),
    rules: text(t.rules),
  };
}

/** The `--primary` / `--onprimary` theme values for a `#rrggbb` colour: black or white text, whichever is readable (WCAG). */
export function primaryVars(color: string): [string, string] {
  const rgb = [1, 3, 5].map((i) => parseInt(color.slice(i, i + 2), 16));
  const [r, g, b] = rgb.map((c) => (c / 255 <= 0.04045 ? c / 255 / 12.92 : ((c / 255 + 0.055) / 1.055) ** 2.4));
  const light = 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.179;
  return [rgb.join(' '), light ? '0 0 0' : '255 255 255'];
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

/** Page title, meta description, tab icon and main colour of the visited store; the static HTML shell is neutral. */
export function useDocumentBrand({ name, loading, logo, settings }: StoreBrand): void {
  const color = settings?.primaryColor;
  useEffect(() => {
    const style = document.documentElement.style;
    if (!color) return; // the theme's own colour
    const [primary, onPrimary] = primaryVars(color);
    style.setProperty('--primary', primary);
    style.setProperty('--onprimary', onPrimary);
    return () => {
      style.removeProperty('--primary');
      style.removeProperty('--onprimary');
    };
  }, [color]);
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
