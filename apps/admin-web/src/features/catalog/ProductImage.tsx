import { useRef, useState } from 'react';
import type { CSSProperties, DragEvent } from 'react';
import { ImagePlus, RotateCcw, Trash2, Upload, Zap } from 'lucide-react';
import { Segmented, tint } from '../../shared/kit.tsx';
import {
  DEFAULT_FRAMING,
  IMAGE_ACCEPT,
  checkImageFile,
  checkImageSides,
  cropAxes,
  framingOf,
  pictureSrc,
  readPreview,
  sameFraming,
} from './productImage.ts';
import type { Framing, ImagePreview, ProductPicture } from './productImage.ts';

/**
 * What the admin did to the picture inside the drawer; it is applied when the drawer is saved, like every other field.
 * ``framing`` is null until the admin touches the framing controls (then the saved picture's framing, or the default for a
 * new file, applies).
 */
export interface ImageChange {
  file: File | null;
  preview: ImagePreview | null;
  remove: boolean;
  framing: Framing | null;
}
export const NO_IMAGE_CHANGE: ImageChange = { file: null, preview: null, remove: false, framing: null };

/** The framing the picture will have once the drawer is saved. A replacement never inherits the old picture's framing. */
export const effectiveFraming = (c: ImageChange, current?: ProductPicture | null): Framing =>
  c.framing ?? (c.file ? DEFAULT_FRAMING : framingOf(current));

/** Only the framing of the saved picture changed (no new file, no removal): applied with PATCH, nothing is re-uploaded. */
export const framingChanged = (c: ImageChange, current?: ProductPicture | null) =>
  !!current && !c.file && !c.remove && !!c.framing && !sameFraming(c.framing, framingOf(current));

export const imageChanged = (c: ImageChange, current?: ProductPicture | null) =>
  !!c.file || c.remove || framingChanged(c, current);

/**
 * One picture inside the store card's 4:3 box, drawn the way the storefront draws it: ``cover`` fills the box and keeps the
 * focus point in view, ``contain`` shows the whole picture over a blurred copy of itself so the box never has bare bars.
 */
export function FramedPicture({
  src,
  framing,
  alt,
  className = '',
}: {
  src: string;
  framing: Framing;
  alt: string;
  className?: string;
}) {
  const whole = framing.fit === 'contain';
  const focus = `${framing.focus_x}% ${framing.focus_y}%`;
  const style: CSSProperties | undefined = whole ? undefined : { objectPosition: focus };
  return (
    <span className={`relative isolate block aspect-[4/3] w-full overflow-hidden bg-white/10 ${className}`}>
      {whole && (
        <img
          src={src}
          alt=""
          aria-hidden="true"
          className="absolute inset-0 h-full w-full scale-125 object-cover opacity-50 blur-2xl"
        />
      )}
      <img
        src={src}
        alt={alt}
        decoding="async"
        style={style}
        className={`relative h-full w-full ${whole ? 'object-contain p-3' : 'object-cover'}`}
      />
    </span>
  );
}

/**
 * Product picture editor: choose / replace / remove the picture, and decide how the store frames it (fill the card or show it
 * whole, and which part a crop keeps). The preview is the card's own 4:3 box, so what the admin sees is what customers get.
 */
export function ProductImage({
  current,
  base,
  name,
  edit,
  change,
  onChange,
}: {
  current?: ProductPicture | null;
  base?: string | null;
  name?: string;
  edit?: boolean;
  change: ImageChange;
  onChange: (c: ImageChange) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [error, setError] = useState('');
  const [over, setOver] = useState(false);
  const applied = edit ? 'ذخیره تغییرات' : 'ساخت محصول';

  const saved = change.remove ? null : current;
  const src = change.preview?.url ?? pictureSrc(base, saved?.url);
  const size = change.preview ?? (saved ? { width: saved.width, height: saved.height } : null);
  const framing = effectiveFraming(change, current);
  const axes = size ? cropAxes(size.width, size.height) : { x: false, y: false };
  const reframed = framingChanged(change, current);

  const pick = async (file: File | undefined) => {
    if (!file) return;
    const bad = checkImageFile(file);
    if (bad) return setError(bad);
    try {
      const preview = await readPreview(file);
      const small = checkImageSides(preview.width, preview.height, file.type);
      if (small) return setError(small);
      setError('');
      onChange({ file, preview, remove: false, framing: DEFAULT_FRAMING });
    } catch {
      setError('فایل، تصویر معتبری نیست یا خراب است.');
    }
  };
  const drop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    void pick(e.dataTransfer.files?.[0]);
  };
  const reframe = (patch: Partial<Framing>) => onChange({ ...change, framing: { ...framing, ...patch } });

  return (
    <div className="grid gap-4 sm:grid-cols-[minmax(0,18rem)_1fr] sm:items-start">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={drop}
        className={`relative aspect-[4/3] w-full overflow-hidden rounded-2xl border border-dashed bg-[var(--bg2,transparent)] ${over ? 'border-[var(--ac)]' : 'border-[var(--ln)]'}`}
      >
        {src ? (
          <FramedPicture src={src} framing={framing} alt={name ? `تصویر ${name}` : 'پیش‌نمایش تصویر محصول'} />
        ) : (
          <button
            type="button"
            onClick={() => input.current?.click()}
            className="grid h-full w-full place-items-center text-[var(--mu)]"
          >
            <span className="grid justify-items-center gap-1.5 text-xs font-bold">
              <ImagePlus size={26} />
              تصویر را اینجا بیندازید
            </span>
          </button>
        )}
      </div>
      <div className="space-y-3">
        <input
          ref={input}
          type="file"
          hidden
          accept={IMAGE_ACCEPT}
          aria-label="فایل تصویر محصول"
          onChange={(e) => {
            void pick(e.target.files?.[0]);
            e.target.value = ''; // the same file can be picked again after a cancel
          }}
        />
        <div className="flex flex-wrap gap-2">
          <button type="button" className="btn btn-g" onClick={() => input.current?.click()}>
            <Upload size={14} />
            {src ? 'تغییر تصویر' : 'انتخاب تصویر'}
          </button>
          {change.file ? (
            <button type="button" className="btn btn-g" onClick={() => onChange(NO_IMAGE_CHANGE)}>
              <RotateCcw size={14} />
              انصراف از تصویر جدید
            </button>
          ) : change.remove ? (
            <button type="button" className="btn btn-g" onClick={() => onChange(NO_IMAGE_CHANGE)}>
              <RotateCcw size={14} />
              بازگرداندن تصویر
            </button>
          ) : (
            current && (
              <button
                type="button"
                className="btn btn-g !text-[var(--bd)]"
                onClick={() => onChange({ file: null, preview: null, remove: true, framing: null })}
              >
                <Trash2 size={14} />
                حذف تصویر
              </button>
            )
          )}
        </div>
        {src && (
          <div className="space-y-2.5">
            <div className="text-xs font-extrabold">نحوه‌ی نمایش در کارت فروشگاه</div>
            <Segmented
              label="نحوه‌ی نمایش در کارت فروشگاه"
              value={framing.fit}
              onChange={(fit: Framing['fit']) => reframe({ fit })}
              options={[
                ['cover', 'پر کردن کادر'],
                ['contain', 'نمایش کامل تصویر'],
              ]}
            />
            {framing.fit === 'contain' ? (
              <p className="text-xs leading-6 text-[var(--mu)]">
                تمام تصویر دیده می‌شود و هیچ‌جایش بریده نمی‌شود؛ جای خالی کادر با محوشدهٔ خود تصویر پر می‌شود. برای
                لوگو، پرچم و پوستر مناسب است.
              </p>
            ) : axes.x || axes.y ? (
              <div className="space-y-2">
                <p className="text-xs leading-6 text-[var(--mu)]">
                  کادر کارت ۴ به ۳ است و بخشی از لبه‌های این تصویر بریده می‌شود. با لغزنده تعیین کنید کدام قسمت در کادر
                  بماند.
                </p>
                {axes.x && (
                  <label className="flex items-center gap-3 text-xs font-bold">
                    <span className="w-14 shrink-0">افقی</span>
                    <input
                      type="range"
                      dir="ltr"
                      min={0}
                      max={100}
                      step={1}
                      value={framing.focus_x}
                      aria-label="موقعیت افقی تصویر"
                      onChange={(e) => reframe({ focus_x: Number(e.target.value) })}
                      className="min-w-0 flex-1"
                    />
                  </label>
                )}
                {axes.y && (
                  <label className="flex items-center gap-3 text-xs font-bold">
                    <span className="w-14 shrink-0">عمودی</span>
                    <input
                      type="range"
                      dir="ltr"
                      min={0}
                      max={100}
                      step={1}
                      value={framing.focus_y}
                      aria-label="موقعیت عمودی تصویر"
                      onChange={(e) => reframe({ focus_y: Number(e.target.value) })}
                      className="min-w-0 flex-1"
                    />
                  </label>
                )}
              </div>
            ) : (
              <p className="text-xs leading-6 text-[var(--mu)]">
                این تصویر هم‌نسبت کادر ۴ به ۳ است و چیزی از آن بریده نمی‌شود.
              </p>
            )}
          </div>
        )}
        {error && (
          <p role="alert" className="text-xs font-bold text-[var(--bd)]">
            {error}
          </p>
        )}
        {change.file && (
          <p className="text-xs leading-6 text-[var(--wn,var(--mu))]">
            تصویر جدید انتخاب شد؛ با «{applied}» در فروشگاه نمایش داده می‌شود.
          </p>
        )}
        {reframed && (
          <p className="text-xs leading-6 text-[var(--wn,var(--mu))]">
            نحوه‌ی نمایش جدید با «{applied}» در فروشگاه اعمال می‌شود؛ تصویر دوباره بارگذاری نمی‌شود.
          </p>
        )}
        {change.remove && (
          <p className="text-xs leading-6 text-[var(--wn,var(--mu))]">تصویر با «{applied}» حذف می‌شود.</p>
        )}
      </div>
    </div>
  );
}

/** The picture of a product in lists, or the plan icon when it has none (or the file cannot be loaded). */
export function ProductThumb({
  p,
  base,
  size = 48,
  warn,
}: {
  p: { image?: ProductPicture | null };
  base?: string | null;
  size?: 40 | 48 | 56;
  warn?: boolean;
}) {
  const [failed, setFailed] = useState<string | null>(null);
  const box = size === 56 ? 'h-14 w-14' : size === 48 ? 'h-12 w-12' : 'h-10 w-10';
  const src = pictureSrc(base, p.image?.url);
  if (p.image && src && failed !== src) {
    const whole = p.image.fit === 'contain';
    return (
      <img
        src={src}
        alt=""
        loading="lazy"
        decoding="async"
        width={size}
        height={size}
        onError={() => setFailed(src)}
        style={whole ? undefined : { objectPosition: `${p.image.focus_x}% ${p.image.focus_y}%` }}
        className={`${box} shrink-0 rounded-xl ring-1 ring-[var(--ln)] ${whole ? 'bg-white/10 object-contain p-0.5' : 'object-cover'}`}
      />
    );
  }
  return (
    <span className={`tile ${box}`} style={tint(warn ? 'wn' : 'ok')}>
      <Zap size={size === 40 ? 18 : 22} />
    </span>
  );
}
