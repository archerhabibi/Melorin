// Store logo (main store): what the browser can tell about a file before it is sent. The server decodes the real content and has
// the last word (type, size, pixels, renditions); this only spares the admin a round trip and explains the reason in Persian.

export const LOGO_MAX_BYTES = 5 * 1024 * 1024; // the server's MELORIN_MAX_UPLOAD_BYTES default
export const LOGO_ACCEPT = ['image/png', 'image/jpeg', 'image/webp'];
export type LogoFit = 'contain' | 'cover';

/** A reason in Persian why this file cannot be a logo, or null when it may be sent. */
export function checkLogoFile(file: { name: string; type: string; size: number }): string | null {
  if (file.type === 'image/svg+xml' || /\.svgz?$/i.test(file.name))
    return 'فایل SVG پذیرفته نمی‌شود؛ لوگو را به‌صورت PNG، JPG یا WebP بفرستید.';
  if (!LOGO_ACCEPT.includes(file.type)) return 'فقط تصویر PNG، JPG یا WebP پذیرفته می‌شود.';
  if (file.size > LOGO_MAX_BYTES) return 'حجم لوگو باید حداکثر ۵ مگابایت باشد.';
  if (file.size === 0) return 'فایل انتخاب‌شده خالی است.';
  return null;
}

/** The logo as `GET /admin/stores/main/logo` and the public store answer describe it (URLs carry the version). */
export type StoreLogoInfo = {
  version: string;
  favicon_url: string;
  url: string;
  url_2x: string;
  apple_touch_url: string;
  large_url: string;
  fit: LogoFit;
  has_alpha: boolean;
  width: number;
  height: number;
  source_format: string;
  updated_at: string;
};
