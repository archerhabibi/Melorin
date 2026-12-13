// The picture an admin gave a product, shown at the top of its package card on the store's main page.
import { useState } from 'react';
import type { CSSProperties } from 'react';
import { Sparkles } from 'lucide-react';
import type { components } from '@melorin/api-client';
import { assetUrl } from './coreApi.ts';

export type PlanPicture = components['schemas']['ProductImageOut'];

const BOX = 4 / 3; // the card's picture box
const FRAME = '-mx-7 -mt-7 mb-6 aspect-[4/3] overflow-hidden rounded-t-3xl';

/**
 * How wide the browser should assume the picture is drawn. A card is about 384 px on a desktop grid, half the viewport on a
 * tablet and the full width on a phone; a picture wider than the box that fills it (`cover`) is drawn wider than the box.
 */
export function pictureSizes(image: Pick<PlanPicture, 'fit' | 'width' | 'height'>): string {
  const over = image.fit === 'cover' && image.height > 0 ? Math.max(1, image.width / image.height / BOX) : 1;
  const k = (n: number) => Math.round(n * over);
  return `(min-width: 1024px) ${k(384)}px, (min-width: 768px) ${k(50)}vw, ${k(100)}vw`;
}

/**
 * Edge-to-edge picture for a `p-7` card (`-m-7` bleeds it over the padding). The 4:3 box is reserved up front: the grid does
 * not jump when pictures arrive, and the (lazy) pictures below the fold cost nothing until they scroll near.
 *
 * The admin decides the framing: `cover` fills the box and keeps the chosen point (`focus_x`/`focus_y`) in view; `contain`
 * shows the whole picture (a logo, a flag, a poster) over a blurred copy of itself, so the box never has bare bars.
 *
 * A product without a picture (or one whose file cannot be loaded) never shows a broken-image icon. Next to cards that do
 * have a picture it shows a quiet placeholder of the same size, because grid cards stretch to the tallest one and a bare
 * card would be left with a big empty gap; `reserve` says that some card of the grid has a picture. When no product has a
 * picture nothing is rendered and the store looks exactly as it did before pictures existed.
 */
export function PlanImage({ image, reserve }: { image?: PlanPicture | null; reserve?: boolean }) {
  const [failed, setFailed] = useState<string | null>(null);
  const src = assetUrl(image?.url);
  if (!image || !src || failed === src)
    return reserve ? (
      <span
        aria-hidden="true"
        data-testid="plan-image-placeholder"
        className={`${FRAME} grid place-items-center bg-gradient-to-br from-white/[.09] to-white/[.02] opacity-80`}
      >
        <Sparkles size={44} strokeWidth={1.25} className="opacity-25" />
      </span>
    ) : null;
  const big = assetUrl(image.full_url);
  // Two renditions are worth offering only when the large one really is larger (a small upload is never enlarged).
  const responsive = big && image.width > image.url_width;
  const source = {
    src,
    srcSet: responsive ? `${src} ${image.url_width}w, ${big} ${image.width}w` : undefined,
    sizes: responsive ? pictureSizes(image) : undefined,
    loading: 'lazy' as const,
    decoding: 'async' as const,
  };
  const whole = image.fit === 'contain';
  const focus = `${image.focus_x}% ${image.focus_y}%`;
  const style: CSSProperties | undefined = whole ? undefined : { objectPosition: focus, transformOrigin: focus };
  return (
    <span className={`${FRAME} relative isolate block bg-white/10`}>
      {whole && (
        // same source as the picture above it, so the browser downloads one file
        <img
          {...source}
          alt=""
          aria-hidden="true"
          className="absolute inset-0 h-full w-full scale-125 object-cover opacity-50 blur-2xl"
        />
      )}
      <img
        {...source}
        alt="" // decorative: the card already says the product's name
        width={image.width}
        height={image.height}
        onError={() => setFailed(src)}
        style={style}
        className={`relative h-full w-full transition duration-500 group-hover:scale-105 ${whole ? 'object-contain p-3' : 'object-cover'}`}
      />
    </span>
  );
}
