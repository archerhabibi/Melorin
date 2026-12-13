// Product picture rules shared by the picker and its tests. The API is the authority (apps/api/melorin/core/imaging.py):
// it decodes the file, bounds the pixels, strips metadata and builds the WebP renditions. These checks only tell the admin
// early - before an upload - what the server would refuse anyway, so a wrong file never costs a round trip.
import type { components } from '@melorin/api-client';
import { num } from '../../shared/kit.tsx';

/** A product's picture as the API returns it (``ProductOut.image``); null/absent while the product has none. */
export type ProductPicture = components['schemas']['ProductImageOut'];

/** How the store's card frames a picture: ``cover`` fills the 4:3 box and crops, ``contain`` shows the whole picture. */
export interface Framing {
  fit: 'cover' | 'contain';
  focus_x: number; // percent from the left: the point a "cover" crop keeps (CSS object-position)
  focus_y: number; // percent from the top
}
export const DEFAULT_FRAMING: Framing = { fit: 'cover', focus_x: 50, focus_y: 50 };
export const CARD_RATIO = 4 / 3; // the store card's picture box

export const IMAGE_MAX_BYTES = 5 * 1024 * 1024; // melorin.core.config max_upload_bytes
export const IMAGE_MIN_SIDE = 200; // imaging.MIN_SIDE
export const IMAGE_MAX_PIXELS = 40_000_000; // imaging.MAX_PIXELS: a JPEG is decoded at reduced scale, so it may be big
export const IMAGE_MAX_PIXELS_FULL_DECODE = 16_000_000; // imaging.MAX_PIXELS_FULL_DECODE: PNG and WebP are decoded in full
export const IMAGE_ACCEPT = 'image/jpeg,image/png,image/webp';
const TYPES = new Set(IMAGE_ACCEPT.split(','));

/** '' when the file may be uploaded, otherwise the reason (Persian, shown to the admin). */
export function checkImageFile(file: { type: string; size: number }): string {
  if (!TYPES.has(file.type)) return 'فقط تصویر JPG، PNG یا WebP مجاز است.';
  if (file.size === 0) return 'فایل خالی است.';
  if (file.size > IMAGE_MAX_BYTES)
    return `حجم تصویر زیاد است (حداکثر ${num(IMAGE_MAX_BYTES / (1024 * 1024))} مگابایت).`;
  return '';
}

/** '' when the picture is neither too small for a sharp store card nor too large for the server to decode safely. */
export function checkImageSides(width: number, height: number, type?: string): string {
  if (Math.min(width, height) < IMAGE_MIN_SIDE)
    return `تصویر خیلی کوچک است؛ هر ضلع باید دست‌کم ${num(IMAGE_MIN_SIDE)} پیکسل باشد.`;
  const limit = type === 'image/jpeg' || type === undefined ? IMAGE_MAX_PIXELS : IMAGE_MAX_PIXELS_FULL_DECODE;
  if (width * height > limit)
    return `ابعاد تصویر بیش از حد بزرگ است؛ حداکثر ${num(limit / 1_000_000)} مگاپیکسل${
      limit === IMAGE_MAX_PIXELS_FULL_DECODE
        ? ' برای PNG و WebP (حدود ۴۰۰۰×۴۰۰۰)؛ عکس بزرگ‌تر را به‌صورت JPG بفرستید'
        : ''
    }.`;
  return '';
}

/** The framing a saved picture currently has. */
export const framingOf = (image?: ProductPicture | null): Framing =>
  image ? { fit: image.fit, focus_x: image.focus_x, focus_y: image.focus_y } : DEFAULT_FRAMING;

export const sameFraming = (a: Framing, b: Framing) =>
  a.fit === b.fit && a.focus_x === b.focus_x && a.focus_y === b.focus_y;

/**
 * Which axes a ``cover`` crop actually cuts for a picture of this size in the 4:3 box. A wider picture loses its left/right
 * edges (only the horizontal focus matters), a taller one its top/bottom, and one that is already 4:3 loses nothing.
 */
export function cropAxes(width: number, height: number): { x: boolean; y: boolean } {
  if (!(width > 0 && height > 0)) return { x: false, y: false };
  const ratio = width / height;
  return { x: ratio > CARD_RATIO + 0.005, y: ratio < CARD_RATIO - 0.005 };
}

/** Browser URL of a picture the API serves: ``/api/...`` paths are resolved against the same base as every API call. */
export function pictureSrc(base: string | null | undefined, path: string | null | undefined): string | undefined {
  if (!path) return undefined;
  if (/^https?:\/\//i.test(path)) return path;
  return path.startsWith('/api/') ? `${(base ?? '').replace(/\/$/, '')}${path}` : undefined;
}

export interface ImagePreview {
  /** A data: URL (the admin panel's CSP allows `data:` images but not `blob:`). */
  url: string;
  width: number;
  height: number;
}

/** Decode the picked file in the browser: gives the preview and the real pixel size. Rejects when it is not a readable image. */
export function readPreview(file: File): Promise<ImagePreview> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error('unreadable'));
    reader.onload = () => {
      const url = String(reader.result);
      const img = new Image();
      img.onerror = () => reject(new Error('unreadable'));
      img.onload = () => resolve({ url, width: img.naturalWidth, height: img.naturalHeight });
      img.src = url;
    };
    reader.readAsDataURL(file);
  });
}
