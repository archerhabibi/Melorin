// The store's badge: its logo when it has one, else the first letter of its name on the brand gradient.
// Used by the header, footer, login dialog and hero card, so a logo uploaded in the panel shows up everywhere at once.
import { useState } from 'react';
import { storeMonogram, useStoreBrand } from './storeBrand.tsx';

type Size = 'sm' | 'md' | 'lg';

// box (CSS size) | monogram letter size | edge in px (for the width/height attributes, so the page does not jump while it loads)
const SIZES: Record<Size, { box: string; letter: string; edge: number }> = {
  sm: { box: 'h-7 w-7 rounded-xl', letter: 'text-sm', edge: 28 },
  md: { box: 'h-10 w-10 rounded-2xl', letter: 'text-xl', edge: 40 },
  lg: { box: 'h-20 w-20 rounded-3xl', letter: 'text-4xl', edge: 80 },
};

export function BrandMark({ size = 'md', logoOnly = false }: { size?: Size; logoOnly?: boolean }) {
  const { name, loading, logo } = useStoreBrand();
  // remember WHICH logo failed to load, so a newly uploaded one (a new version) is tried again
  const [failed, setFailed] = useState<string | null>(null);
  const { box, letter, edge } = SIZES[size];
  if (logo && failed !== logo.version) {
    const sharp = size === 'lg' ? logo.large_url : logo.url;
    return (
      <span
        className={`grid ${box} shrink-0 place-items-center overflow-hidden bg-white p-0.5 shadow-soft ring-1 ring-line`}
        aria-hidden="true"
        data-testid="brand-logo"
      >
        <img
          src={sharp}
          srcSet={size === 'lg' ? undefined : `${logo.url} 1x, ${logo.url_2x} 2x`}
          width={edge}
          height={edge}
          alt=""
          decoding="async"
          className="h-full w-full object-contain"
          onError={() => setFailed(logo.version)}
        />
      </span>
    );
  }
  if (logoOnly) return null;
  return (
    <span
      className={`grid ${box} shrink-0 place-items-center bg-hero ${letter} font-extrabold text-[#f7c85c] shadow-soft`}
      aria-hidden="true"
      data-testid="brand-monogram"
    >
      {loading ? '' : storeMonogram(name)}
    </span>
  );
}
