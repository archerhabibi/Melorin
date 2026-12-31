// The receipt picture of one payment, for the reseller who decides on it. The file is private, so it is fetched with the
// session and shown from a blob URL. `onSeen` fires once the picture is really on screen (or a PDF was opened): the panels
// keep «تأیید» disabled until then.
import { useCallback, useEffect, useRef, useState } from 'react';
import type { Json } from '../types';

type Picture = { url: string; type: string };

export default function ReceiptImage({
  coreFetch,
  base,
  paymentId,
  onSeen,
  auto = true,
}: {
  coreFetch: Json;
  base: string;
  paymentId: string;
  onSeen?: (id: string) => void;
  auto?: boolean;
}) {
  const [picture, setPicture] = useState<Picture | null>(null);
  const [state, setState] = useState<'idle' | 'loading' | 'failed'>('idle');
  const [large, setLarge] = useState(false);
  const url = useRef('');
  const live = useRef(true);

  const load = useCallback(async () => {
    setState('loading');
    try {
      const r = await coreFetch(`${base}/payments/${paymentId}/receipt`);
      if (!r.ok) throw new Error(String(r.status));
      const blob = await r.blob();
      if (!live.current) return;
      url.current = URL.createObjectURL(blob);
      setPicture({ url: url.current, type: blob.type });
      setState('idle');
    } catch {
      if (live.current) setState('failed');
    }
  }, [coreFetch, base, paymentId]);

  useEffect(() => {
    live.current = true;
    if (auto) load();
    return () => {
      live.current = false;
      if (url.current) URL.revokeObjectURL(url.current);
      url.current = '';
    };
  }, [auto, load]);

  if (state === 'loading') return <span className="text-xs text-muted">در حال دریافت رسید…</span>;
  if (state === 'failed')
    return (
      <button type="button" className="btn-ghost text-danger" onClick={load}>
        رسید دریافت نشد؛ تلاش دوباره
      </button>
    );
  if (!picture)
    return (
      <button type="button" className="btn-ghost" onClick={load}>
        دیدن رسید
      </button>
    );
  if (!picture.type.startsWith('image/'))
    return (
      <a
        className="btn-ghost inline-block"
        href={picture.url}
        target="_blank"
        rel="noreferrer"
        onClick={() => onSeen?.(paymentId)}
      >
        باز کردن فایل رسید
      </a>
    );
  return (
    <button
      type="button"
      className="my-1 block max-w-full"
      aria-expanded={large}
      title={large ? 'کوچک کردن' : 'بزرگ کردن'}
      onClick={() => setLarge((v) => !v)}
    >
      <img
        src={picture.url}
        alt="تصویر رسید"
        className={`rounded-xl border border-line ${large ? 'max-h-[80vh] max-w-full' : 'max-h-40 max-w-44'}`}
        onLoad={() => onSeen?.(paymentId)}
        onError={() => setState('failed')}
      />
    </button>
  );
}
