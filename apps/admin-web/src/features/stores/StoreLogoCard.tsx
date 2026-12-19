// Main store › logo: upload, replace or remove the logo the storefront shows in its header, tab icon, login card and hero card,
// with a live preview. A reseller manages THEIR logo in their own panel; this card only ever talks to `stores/main`, so it can
// neither read nor change another store's logo.
import { useEffect, useId, useRef, useState } from 'react';
import { ImagePlus, Trash2, Upload } from 'lucide-react';
import { errText } from '../../shared/kit.tsx';
import type { Toast } from '../../shared/types.ts';
import { LOGO_ACCEPT, checkLogoFile } from './storeLogo.ts';
import type { LogoFit, StoreLogoInfo } from './storeLogo.ts';

const PATH = '/api/v1/admin/stores/main/logo';
const FIT_CLASS: Record<LogoFit, string> = { contain: 'object-contain', cover: 'object-cover' };

/** An object URL for the chosen file, released as soon as the file changes or the card goes away. */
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

const monogram = (name: string) =>
  Array.from(name)
    .find((c) => /[\p{L}\p{N}]/u.test(c))
    ?.toLocaleUpperCase() || '•';

/** The badge as the storefront draws it: the logo on white, or the first letter of the name on the brand navy. */
function Badge({ src, fit, name, edge }: { src: string | null; fit: LogoFit; name: string; edge: number }) {
  return (
    <span
      className="grid shrink-0 place-items-center overflow-hidden rounded-2xl bg-white p-0.5 shadow ring-1 ring-black/10"
      style={{ width: edge, height: edge }}
    >
      {src ? (
        <img src={src} width={edge - 4} height={edge - 4} alt="" className={`h-full w-full ${FIT_CLASS[fit]}`} />
      ) : (
        <span
          className="grid h-full w-full place-items-center rounded-xl bg-[#10233f] font-extrabold text-[#f7c85c]"
          style={{ fontSize: edge / 2 }}
        >
          {monogram(name)}
        </span>
      )}
    </span>
  );
}

function Preview({ src, large, fit, name }: { src: string | null; large: string | null; fit: LogoFit; name: string }) {
  return (
    <div className="grid gap-3 sm:grid-cols-2" data-testid="logo-preview">
      <div className="rounded-2xl border border-[var(--ln)] bg-white p-3 text-[#10233f]">
        <div className="text-[11px] font-bold opacity-70">تم روشن</div>
        <div className="mt-2 flex items-center gap-2.5">
          <Badge src={src} fit={fit} name={name} edge={40} />
          <span className="text-sm font-extrabold">{name}</span>
        </div>
        <div className="mt-3 flex items-center gap-2 text-[11px] opacity-80">
          <span className="grid h-5 w-5 place-items-center overflow-hidden rounded">
            {src ? (
              <img src={src} width={20} height={20} alt="" className={`h-full w-full ${FIT_CLASS[fit]}`} />
            ) : (
              monogram(name)
            )}
          </span>
          آیکون تب مرورگر
        </div>
      </div>
      <div className="rounded-2xl border border-[var(--ln)] bg-[#10233f] p-3 text-white">
        <div className="text-[11px] font-bold opacity-70">تم تیره</div>
        <div className="mt-2 flex items-center gap-2.5">
          <Badge src={src} fit={fit} name={name} edge={40} />
          <span className="text-sm font-extrabold">{name}</span>
        </div>
        <div className="mt-3 flex items-center gap-2.5">
          <Badge src={large ?? src} fit={fit} name={name} edge={72} />
          <span className="text-[11px] opacity-80">کارت ورود</span>
        </div>
      </div>
    </div>
  );
}

export default function StoreLogoCard({
  call,
  name,
  toast,
}: {
  call: (path: string, init?: RequestInit) => Promise<Response>;
  name: string;
  toast?: Toast;
}) {
  const [logo, setLogo] = useState<StoreLogoInfo | null | undefined>(undefined); // undefined = loading
  const [failed, setFailed] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [fit, setFit] = useState<LogoFit>('contain');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const inputId = useId();
  const chosenUrl = useObjectUrl(file);

  useEffect(() => {
    let live = true;
    call(PATH)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((d: { logo?: StoreLogoInfo | null }) => {
        if (!live) return;
        setLogo(d.logo ?? null);
        if (d.logo?.fit) setFit(d.logo.fit);
      })
      .catch(() => live && setFailed(true));
    return () => {
      live = false;
    };
  }, [call]);

  const resetInput = () => {
    if (inputRef.current) inputRef.current.value = '';
  };
  function pick(f: File | undefined) {
    if (!f) return;
    const problem = checkLogoFile(f);
    setError(problem || '');
    setFile(problem ? null : f);
    if (problem) resetInput();
  }
  function cancel() {
    setFile(null);
    setError('');
    resetInput();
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
      const r = await call(PATH, { method: 'PUT', body });
      if (!r.ok) {
        setError(await errText(r, 'ذخیرهٔ لوگو ناموفق بود'));
        return;
      }
      const d = await r.json();
      setLogo(d.logo ?? null);
      setFile(null);
      resetInput();
      toast?.('لوگوی فروشگاه ذخیره شد');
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
      const r = await call(PATH, { method: 'DELETE' });
      if (!r.ok) {
        setError(await errText(r, 'حذف لوگو ناموفق بود'));
        return;
      }
      setLogo(null);
      cancel();
      toast?.('لوگوی فروشگاه حذف شد');
    } catch {
      setError('ارتباط با سرور برقرار نشد');
    } finally {
      setBusy(false);
    }
  }

  if (failed)
    return (
      <div className="card p-4 text-xs text-[var(--mu)]" role="status">
        تنظیمات لوگو در دسترس نیست.
      </div>
    );
  if (logo === undefined)
    return (
      <div className="card p-4 text-xs text-[var(--mu)]" role="status">
        در حال بارگذاری…
      </div>
    );

  const choosing = Boolean(file && chosenUrl);
  const previewFit = choosing ? fit : (logo?.fit ?? fit);

  return (
    <div className="card space-y-3 p-4" data-testid="store-logo-card">
      <div>
        <h4 className="flex items-center gap-2 text-sm font-extrabold">
          <ImagePlus size={16} aria-hidden="true" /> لوگوی فروشگاه
        </h4>
        <p className="mt-1.5 text-[11px] leading-5 text-[var(--mu)]">
          در هدر وب‌سایت، آیکون تب مرورگر، صفحهٔ ورود و کارت اصلی دیده می‌شود. PNG، JPG یا WebP تا ۵ مگابایت؛ ترجیحاً مربع
          و حداقل ۵۱۲×۵۱۲ پیکسل. بدون لوگو، حرف اول نام فروشگاه نشان داده می‌شود.
        </p>
      </div>
      <Preview
        src={choosing ? chosenUrl : (logo?.url ?? null)}
        large={choosing ? chosenUrl : (logo?.large_url ?? null)}
        fit={previewFit}
        name={name}
      />
      {choosing && (
        <p className="text-[11px] text-[var(--mu)]">
          این پیش‌نمایش است؛ تا «ذخیرهٔ لوگو» نزده‌اید چیزی در سایت عوض نمی‌شود.
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        <label
          htmlFor={inputId}
          className="btn btn-g !py-2 !text-xs cursor-pointer focus-within:ring-2"
          data-testid="logo-pick"
        >
          <Upload size={14} aria-hidden="true" /> {logo ? 'انتخاب لوگوی جدید' : 'انتخاب لوگو'}
          <input
            ref={inputRef}
            id={inputId}
            type="file"
            accept={LOGO_ACCEPT.join(',')}
            className="sr-only"
            onChange={(e) => pick(e.target.files?.[0])}
          />
        </label>
        {file && (
          <span className="max-w-[14rem] truncate text-[11px] text-[var(--mu)]" dir="ltr">
            {file.name}
          </span>
        )}
      </div>
      <fieldset className="space-y-1.5">
        <legend className="text-xs font-bold text-[var(--mu)]">نحوهٔ جاگذاری در کادر مربع</legend>
        {(
          [
            ['contain', 'نمایش کامل لوگو (بدون بریدن، با حاشیهٔ شفاف)'],
            ['cover', 'برش مربع از وسط تصویر (کادر را پر می‌کند)'],
          ] as const
        ).map(([v, label]) => (
          <label key={v} className="flex items-center gap-2 text-xs">
            <input type="radio" name={`${inputId}-fit`} checked={fit === v} onChange={() => setFit(v)} />
            {label}
          </label>
        ))}
        {!file && logo && fit !== logo.fit && (
          <p className="text-[11px] text-[var(--mu)]">
            تغییر شیوهٔ جاگذاری روی لوگوی ذخیره‌شده اثر نمی‌گذارد؛ فایل را دوباره انتخاب و ذخیره کنید.
          </p>
        )}
      </fieldset>
      {error && (
        <p role="alert" className="text-xs font-bold text-[var(--bd)]" data-testid="logo-error">
          {error}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <button type="button" className="btn btn-p !py-2 !text-xs" disabled={!file || busy} onClick={save}>
          ذخیرهٔ لوگو
        </button>
        {file && (
          <button type="button" className="btn btn-g !py-2 !text-xs" disabled={busy} onClick={cancel}>
            انصراف
          </button>
        )}
        {logo && (
          <button type="button" className="btn btn-g !py-2 !text-xs text-[var(--bd)]" disabled={busy} onClick={remove}>
            <Trash2 size={14} aria-hidden="true" /> حذف لوگو
          </button>
        )}
      </div>
      {logo && (
        <p className="text-[11px] text-[var(--mu)]">
          لوگوی فعلی: {logo.width}×{logo.height} پیکسل ({String(logo.source_format).toUpperCase()}).
        </p>
      )}
    </div>
  );
}
