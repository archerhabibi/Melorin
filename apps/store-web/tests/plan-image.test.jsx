import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { assetUrl } from '../src/coreApi.ts';
import { PlanImage, pictureSizes } from '../src/PlanImage.tsx';
import { PlansSection } from '../src/PlansSection.tsx';

const CARD = '/api/v1/products/p1/image/card?v=abc123';
const FULL = '/api/v1/products/p1/image/full?v=abc123';
const picture = (extra = {}) => ({
  version: 'abc123',
  url: CARD,
  full_url: FULL,
  url_width: 800,
  width: 1600,
  height: 1200,
  fit: 'cover',
  focus_x: 50,
  focus_y: 50,
  ...extra,
});

describe('assetUrl', () => {
  it('resolves a Core path against the API base and keeps absolute http(s) URLs', () => {
    expect(assetUrl(CARD)).toBe(`${window.location.origin}${CARD}`);
    expect(assetUrl('https://cdn.example/a.webp')).toBe('https://cdn.example/a.webp');
  });
  it('refuses empty values and anything that is not a Core path or an http(s) URL', () => {
    for (const bad of [
      undefined,
      null,
      '',
      'javascript:alert(1)',
      'data:image/png;base64,AAAA',
      '//evil.example/x',
      'x.png',
    ])
      expect(assetUrl(bad)).toBeUndefined();
  });
});

describe('PlanImage', () => {
  const abs = (path) => `${window.location.origin}${path}`;

  it('renders a lazy 4:3 picture with a small and a large rendition', () => {
    const { container } = render(<PlanImage image={picture()} />);
    const img = container.querySelector('img');
    expect(img).toHaveAttribute('src', abs(CARD));
    expect(img.getAttribute('srcset')).toBe(`${abs(CARD)} 800w, ${abs(FULL)} 1600w`);
    expect(img).toHaveAttribute('sizes');
    expect(img).toHaveAttribute('loading', 'lazy');
    expect(img).toHaveAttribute('alt', ''); // decorative: the card already says the product name
    expect(container.firstChild.className).toContain('aspect-[4/3]'); // the box is reserved before the file arrives
  });

  it('tells the browser the real widths of a portrait picture', () => {
    const { container } = render(<PlanImage image={picture({ url_width: 514, width: 900, height: 1400 })} />);
    expect(container.querySelector('img').getAttribute('srcset')).toBe(`${abs(CARD)} 514w, ${abs(FULL)} 900w`);
  });

  it('offers a single file when the large rendition is no larger (a small upload)', () => {
    const { container } = render(<PlanImage image={picture({ url_width: 600, width: 600, height: 450 })} />);
    const img = container.querySelector('img');
    expect(img).not.toHaveAttribute('srcset');
    expect(img).not.toHaveAttribute('sizes');
  });

  it('asks for more pixels when a wide picture fills the box, since most of its width is cropped away', () => {
    expect(pictureSizes(picture())).toBe('(min-width: 1024px) 384px, (min-width: 768px) 50vw, 100vw');
    const wide = picture({ width: 1600, height: 600 }); // twice as wide as the 4:3 box
    expect(pictureSizes(wide)).toBe('(min-width: 1024px) 768px, (min-width: 768px) 100vw, 200vw');
    expect(pictureSizes({ ...wide, fit: 'contain' })).toBe(pictureSizes(picture()));
  });

  it('fills the box around the point the admin chose', () => {
    const { container } = render(<PlanImage image={picture({ focus_x: 20, focus_y: 5 })} />);
    const img = container.querySelector('img');
    expect(img.className).toContain('object-cover');
    expect(img.style.objectPosition).toBe('20% 5%');
    expect(img.style.transformOrigin).toBe('20% 5%'); // the hover zoom grows from the same point
    expect(container.querySelectorAll('img')).toHaveLength(1);
  });

  it('shows the whole picture over a blurred copy of itself when the admin asked for that', () => {
    const { container } = render(<PlanImage image={picture({ fit: 'contain', focus_x: 0 })} />);
    const [backdrop, front] = container.querySelectorAll('img');
    expect(backdrop).toHaveAttribute('aria-hidden', 'true');
    expect(backdrop.className).toContain('blur');
    expect(backdrop.getAttribute('srcset')).toBe(front.getAttribute('srcset')); // one download for both
    expect(front.className).toContain('object-contain');
    expect(front.style.objectPosition).toBe('');
  });

  it('renders nothing for a product without a picture', () => {
    expect(render(<PlanImage image={null} />).container).toBeEmptyDOMElement();
    expect(render(<PlanImage />).container).toBeEmptyDOMElement();
  });

  it('removes itself instead of showing a broken image when the file cannot be loaded', () => {
    for (const fit of ['cover', 'contain']) {
      const { container, unmount } = render(<PlanImage image={picture({ fit })} />);
      fireEvent.error([...container.querySelectorAll('img')].pop());
      expect(container).toBeEmptyDOMElement();
      unmount();
    }
  });

  it('keeps a same-size placeholder, hidden from assistive tech, next to cards that do have a picture', () => {
    const { container, rerender } = render(<PlanImage image={null} reserve />);
    const box = screen.getByTestId('plan-image-placeholder');
    expect(box).toHaveAttribute('aria-hidden', 'true');
    expect(box.className).toContain('aspect-[4/3]'); // same box as a picture, so the cards line up
    expect(container.querySelector('img')).toBeNull();
    rerender(<PlanImage image={picture()} reserve />);
    fireEvent.error(container.querySelector('img')); // a file that cannot be loaded falls back to the placeholder
    expect(screen.getByTestId('plan-image-placeholder')).toBeInTheDocument();
    expect(container.querySelector('img')).toBeNull();
  });
});

describe('PlansSection package cards', () => {
  const pkg = (id, extra = {}) => ({
    id,
    product_id: id,
    name: `پلن ${id}`,
    duration_days: 30,
    traffic_gb: 50,
    price: 150000,
    ...extra,
  });
  const mount = (catalog) =>
    render(
      <PlansSection
        apiState="اتصال Core برقرار است"
        bundles={[{ id: 'b1', name: 'اصلی' }]}
        bundle={{ id: 'b1', panels: [] }}
        bundleId="b1"
        catalog={catalog}
        catalogLoading={false}
        pkgLoading={false}
        manual={false}
        customName={false}
        panelId=""
        setPanelId={vi.fn()}
        accountName=""
        setAccountName={vi.fn()}
        active=""
        pickBundle={vi.fn()}
        choose={vi.fn()}
        setSelectedQuote={vi.fn()}
        setReloadKey={vi.fn()}
      />,
    );

  it('shows the picture of a package on its card and a same-size placeholder on the cards without one', () => {
    const { container } = mount([pkg('p1', { image: picture() }), pkg('p2', { image: null })]);
    const cards = screen.getAllByRole('button', { name: /پلن p/ });
    expect(cards).toHaveLength(2);
    expect(cards[0].querySelector('img')).toHaveAttribute('src', `${window.location.origin}${CARD}`);
    expect(cards[0].querySelector('[data-testid=plan-image-placeholder]')).toBeNull();
    expect(cards[1].querySelector('img')).toBeNull();
    expect(cards[1].querySelector('[data-testid=plan-image-placeholder]')).not.toBeNull();
    expect(container.querySelectorAll('img')).toHaveLength(1);
  });

  it('looks exactly as before pictures existed while no product has one', () => {
    const { container } = mount([pkg('p1', { image: null }), pkg('p2')]);
    expect(screen.getAllByRole('button', { name: /پلن p/ })).toHaveLength(2);
    expect(container.querySelectorAll('img')).toHaveLength(0);
    expect(screen.queryByTestId('plan-image-placeholder')).toBeNull();
  });

  it('ignores a picture URL it refuses to render when deciding whether to reserve space', () => {
    mount([pkg('p1', { image: picture({ url: 'javascript:alert(1)' }) }), pkg('p2')]);
    expect(screen.queryByTestId('plan-image-placeholder')).toBeNull();
  });

  it('selecting a card with a picture still chooses the package', () => {
    const choose = vi.fn();
    render(
      <PlansSection
        apiState=""
        bundles={[{ id: 'b1', name: 'اصلی' }]}
        bundle={{ id: 'b1', panels: [] }}
        bundleId="b1"
        catalog={[pkg('p1', { image: picture() })]}
        catalogLoading={false}
        pkgLoading={false}
        manual={false}
        customName={false}
        active=""
        choose={choose}
        pickBundle={vi.fn()}
        setSelectedQuote={vi.fn()}
        setReloadKey={vi.fn()}
      />,
    );
    fireEvent.click(screen.getByRole('button', { name: /پلن p1/ }));
    expect(choose).toHaveBeenCalledTimes(1);
  });
});
