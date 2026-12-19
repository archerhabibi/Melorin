// Reseller › Settings › Store logo: upload, replace and remove the logo of the reseller's OWN store, with a live preview.
// The server decides everything that matters (real file type, size, decoding, renditions); the checks here only save the
// reseller a round trip. The store always comes from the caller's own session (`base` = /stores/{id}/reseller), never from this form.
import { useEffect, useId, useRef, useState } from 'react';
import { ImagePlus, Trash2, Upload } from 'lucide-react';
import { Loading } from '../ui.tsx';
import { errOf } from './ResellerSettings.tsx';
import { storeMonogram } from '../storeBrand.tsx';
import type { Json } from '../types';

export const LOGO_MAX_BYTES = 5 * 1024 * 1024; // the server's MELORIN_MAX_UPLOAD_BYTES default
const ACCEPTED = ['image/png', 'image/jpeg', 'image/webp'];
export type LogoFit = 'contain' | 'cover';

/** A reason in Persian why this file cannot be a logo, or null when it may be sent (the server still checks the real content). */
export function checkLogoFile(file: { name: string; type: string; size: number }): string | null {
  if (file.type === 'image/svg+xml' || /\.svgz?$/i.test(file.name))
    return 'فایل SVG پذیرفته نمی‌شود؛ لوگو را به‌صورت PNG، JPG یا WebP بفرستید.';
  if (!ACCEPTED.includes(file.type)) return 'فقط تصویر PNG، JPG یا WebP پذیرفته می‌شود.';
  if (file.size > LOGO_MAX_BYTES) return 'حجم لوگو باید حداکثر ۵ مگابایت باشد.';
  if (file.size === 0) return 'فایل انتخاب‌شده خالی است.';
  return null;
}

/** An object URL for the chosen file that is released as soon as the file changes or the card goes away. */
function useObjectUrl(file: File | null): string | null {
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!file) {
      setUrl(null);
      return;
    }
    const u = URL.createObjectURL(file);
    setUrl(u);
    return () => URL.revokeObjectURL(u);
  }, [file]);
  return url;
}

const FIT_CLASS: Record<LogoFit, string> = { contain: 'object-contain', cover: 'object-cover' };

/** The logo as the site shows it: header badge, browser-tab icon and login card, on a light and a dark surface. */
function Preview({
  src,
  src2x,
  large,
  fit,
  name,
}: {
  src: string | null;
  src2x?: string;
  large?: string | null;
  fit: LogoFit;
  name: string;
}) {
  const img = (edge: number, source: string | null, extra = '') =>
    source ? (
      <img
        src={source}
        srcSet={src2x && edge <= 40 && source === src ? `${src} 1x, ${src2x} 2x` : undefined}
        width={edge}
        height={edge}
        alt=""
        className={`h-full w-full ${FIT_CLASS[fit]} ${extra}`}
      />
    ) : (
      <span
        className="grid h-full w-full place-items-center bg-hero font-extrabold text-[#f7c85c]"
        style={{ fontSize: edge / 2 }}
      >
        {storeMonogram(name)}
      </span>
    );
  const badge = (edge: number, cls: string, source: string | null) => (
    <span
      className={`grid shrink-0 place-items-center overflow-hidden bg-white p-0.5 shadow-soft ring-1 ring-line ${cls}`}
      style={{ width: edge, height: edge }}
    >
      {img(edge - 4, source)}
    </span>
  );
  return (
    <div className="grid gap-3 sm:grid-cols-2" data-testid="logo-preview">
      <div className="rounded-2xl border border-line bg-white p-4 text-[#10233f]" data-theme-preview="light">
        <div className="text-xs font-bold opacity-70">تم روشن</div>
        <div className="mt-3 flex items-center gap-3">
          {badge(40, 'rounded-2xl', src)}
          <span className="font-extrabold">{name}</span>
        </div>
        <div className="mt-4 flex items-center gap-2 text-xs opacity-80">
          <span className="grid h-5 w-5 place-items-center overflow-hidden rounded">{img(20, src)}</span>
          <span>آیکون تب مرورگر</span>
        </div>
      </div>
      <div className="rounded-2xl border border-line bg-[#10233f] p-4 text-white" data-theme-preview="dark">
        <div className="text-xs font-bold opacity-70">تم تیره</div>
        <div className="mt-3 flex items-center gap-3">
          {badge(40, 'rounded-2xl', src)}
          <span className="font-extrabold">{name}</span>
        </div>
        <div className="mt-4 flex items-center gap-3">
          {badge(80, 'rounded-3xl', large ?? src)}
          <span className="text-xs opacity-80">کارت ورود</span>
        </div>
      </div>
    </div>
  );
}

export default function ResellerLogo({
  coreFetch,
  base,
  notify,
  storeName,
  onChanged,
}: {
  coreFetch?: Json;
  base?: Json;
  notify?: Json;
  storeName?: string;
  onChanged?: () => void;
}) {
  const [logo, setLogo] = useState<Json>(undefined); // undefined = loading, null = the store has no logo
  const [failed, setFailed] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [fit, setFit] = useState<LogoFit>('contain');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const inputId = useId();
  const chosenUrl = useObjectUrl(file);
  const name = storeName?.trim() || 'فروشگاه';

  useEffect(() => {
    let live = true;
    coreFetch(`${base}/logo`)
      .then((r: Json) => (r.ok ? r.json() : Promise.reject(new Error('load'))))
      .then((d: Json) => {
        if (!live) return;
        setLogo(d.logo ?? null);
        if (d.logo?.fit) setFit(d.logo.fit);
      })
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, [coreFetch, base]);

  if (failed) return <div className="card text-sm text-muted">تنظیمات لوگو در دسترس نیست.</div>;
  if (logo === undefined) return <Loading rows={3} />;

  function pick(f: File | undefined) {
    if (!f) return;
    const problem = checkLogoFile(f);
    setError(problem || '');
    setFile(problem ? null : f);
    if (problem && inputRef.current) inputRef.current.value = '';
  }

  function clearChoice() {
    setFile(null);
    setError('');
    if (inputRef.current) inputRef.current.value = '';
    if (logo?.fit) setFit(logo.fit);
  }

  async function save() {
    if (!file) return;
    setBusy(true);
    setError('');
    try {
      const body = new FormData();
      body.append('file', file);
      body.append('fit', fit);
      const r = await coreFetch(`${base}/logo`, { method: 'PUT', body });
      if (!r.ok) {
        setError(await errOf(r, 'ذخیرهٔ لوگو ناموفق بود'));
        return;
      }
      const d = await r.json();
      setLogo(d.logo ?? null);
      setFile(null);
      if (inputRef.current) inputRef.current.value = '';
      notify?.('لوگو ذخیره شد');
      onChanged?.();
    } catch {
      setError('ارتباط با سرور برقرار نشد');
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!window.confirm('لوگوی فروشگاه حذف شود؟ سایت به نشان حرف اول نام برمی‌گردد.')) return;
    setBusy(true);
    setError('');
    try {
      const r = await coreFetch(`${base}/logo`, { method: 'DELETE' });
      if (!r.ok) {
        setError(await errOf(r, 'حذف لوگو ناموفق بود'));
        return;
      }
      setLogo(null);
      clearChoice();
      notify?.('لوگو حذف شد');
      onChanged?.();
    } catch {
      setError('ارتباط با سرور برقرار نشد');
    } finally {
      setBusy(false);
    }
  }

  const showingChoice = Boolean(file && chosenUrl);
  const previewSrc = showingChoice ? chosenUrl : (logo?.url ?? null);
  const dirtyFit = !file && logo && fit !== logo.fit;

  return (
    <div className="card space-y-4" data-testid="reseller-logo">
      <div>
        <h4 className="flex items-center gap-2 font-extrabold">
          <ImagePlus size={18} aria-hidden="true" /> لوگوی فروشگاه
        </h4>
        <p className="mt-2 text-sm leading-7 text-muted">
          لوگوی شما در هدر سایت، آیکون تب مرورگر، صفحهٔ ورود و کارت اصلی فروشگاه نمایش داده می‌شود. فایل PNG، JPG یا WebP
          تا ۵ مگابایت؛ ترجیحاً مربع و حداقل ۵۱۲×۵۱۲ پیکسل. بدون لوگو، حرف اول نام فروشگاه نشان داده می‌شود.
        </p>
      </div>

      <Preview
        src={previewSrc}
        src2x={showingChoice ? undefined : logo?.url_2x}
        large={showingChoice ? chosenUrl : (logo?.large_url ?? null)}
        fit={showingChoice ? fit : (logo?.fit ?? fit)}
        name={name}
      />
      {showingChoice && (
        <p className="text-xs text-muted">این پیش‌نمایش است؛ تا «ذخیره» نزده‌اید چیزی در سایت عوض نمی‌شود.</p>
      )}

      <div className="flex flex-wrap items-center gap-3">
        <label
          htmlFor={inputId}
          className="btn-soft cursor-pointer focus-within:ring-2 focus-within:ring-accent"
          data-testid="logo-pick"
        >
          <Upload size={16} aria-hidden="true" /> {logo ? 'انتخاب لوگوی جدید' : 'انتخاب لوگو'}
          <input
            ref={inputRef}
            id={inputId}
            type="file"
            accept={ACCEPTED.join(',')}
            className="sr-only"
            onChange={(e) => pick(e.target.files?.[0])}
          />
        </label>
        {file && (
          <span className="max-w-[16rem] truncate text-xs text-muted latin" dir="ltr">
            {file.name}
          </span>
        )}
      </div>

      <fieldset className="space-y-2">
        <legend className="text-sm font-bold">نحوهٔ جاگذاری در کادر مربع</legend>
        {(
          [
            ['contain', 'نمایش کامل لوگو (بدون بریدن، با حاشیهٔ شفاف)'],
            ['cover', 'برش مربع از وسط تصویر (کادر را پر می‌کند)'],
          ] as const
        ).map(([v, label]) => (
          <label key={v} className="flex items-center gap-2 text-sm">
            <input type="radio" name={`${inputId}-fit`} checked={fit === v} onChange={() => setFit(v)} />
            {label}
          </label>
        ))}
        {dirtyFit && (
          <p className="text-xs text-muted">
            تغییر شیوهٔ جاگذاری روی لوگوی ذخیره‌شده اثر نمی‌گذارد؛ فایل را دوباره انتخاب و ذخیره کنید.
          </p>
        )}
      </fieldset>

      {error && (
        <p role="alert" className="text-sm font-bold text-danger" data-testid="logo-error">
          {error}
        </p>
      )}

      <div className="flex flex-wrap gap-3">
        <button type="button" className="btn-primary" disabled={!file || busy} onClick={save}>
          <Upload size={16} aria-hidden="true" /> ذخیرهٔ لوگو
        </button>
        {file && (
          <button type="button" className="btn-soft" disabled={busy} onClick={clearChoice}>
            انصراف
          </button>
        )}
        {logo && (
          <button type="button" className="btn-soft text-danger" disabled={busy} onClick={remove}>
            <Trash2 size={16} aria-hidden="true" /> حذف لوگو
          </button>
        )}
      </div>
      {logo && (
        <p className="text-xs text-muted">
          لوگوی فعلی: {logo.width}×{logo.height} پیکسل ({String(logo.source_format).toUpperCase()}).
        </p>
      )}
    </div>
  );
}
