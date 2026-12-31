import type { Json } from '../types';

/** Who made the payment, as stored on the paying account; never guessed. */
export function payerText(p?: Json): string {
  const parts = [
    p?.name,
    p?.telegram_username && `@${p.telegram_username}`,
    p?.telegram_id && `تلگرام ${p.telegram_id}`,
    p?.email,
  ];
  return parts.filter(Boolean).join(' · ') || 'ثبت نشده';
}
