// The storefront shows the store's own logo (header badge, login card, hero) and tab icon, and falls back to the first-letter badge.
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { BrandMark } from '../src/BrandMark.tsx';
import { Logo } from '../src/landing.tsx';
import { SITE_ICON, StoreBrandProvider, cleanStoreLogo, useDocumentBrand } from '../src/storeBrand.tsx';

const logoOf = (id = 's1', v = 'v1abc') => ({
  version: v,
  favicon_url: `/api/v1/stores/${id}/logo/32?v=${v}`,
  url: `/api/v1/stores/${id}/logo/64?v=${v}`,
  url_2x: `/api/v1/stores/${id}/logo/128?v=${v}`,
  apple_touch_url: `/api/v1/stores/${id}/logo/180?v=${v}`,
  large_url: `/api/v1/stores/${id}/logo/512?v=${v}`,
});

const withBrand = (brand, ui) => <StoreBrandProvider value={brand}>{ui}</StoreBrandProvider>;

describe('cleanStoreLogo', () => {
  it('accepts the complete same-origin set the API sends', () => {
    expect(cleanStoreLogo(logoOf())).toEqual(logoOf());
    expect(cleanStoreLogo(logoOf('0b1f6c1e-aaaa-bbbb-cccc-123456789012', 'abc'))).not.toBeNull();
  });

  it('treats anything else as "no logo": missing, partial, other origin, javascript:, other path', () => {
    expect(cleanStoreLogo(null)).toBeNull();
    expect(cleanStoreLogo(undefined)).toBeNull();
    expect(cleanStoreLogo('x')).toBeNull();
    expect(cleanStoreLogo({ ...logoOf(), version: '' })).toBeNull();
    const { large_url: _drop, ...partial } = logoOf();
    expect(cleanStoreLogo(partial)).toBeNull();
    expect(cleanStoreLogo({ ...logoOf(), url: 'https://evil.example/logo.png' })).toBeNull();
    expect(cleanStoreLogo({ ...logoOf(), url: '//evil.example/api/v1/stores/s1/logo/64?v=v1abc' })).toBeNull();
    expect(cleanStoreLogo({ ...logoOf(), favicon_url: 'javascript:alert(1)' })).toBeNull();
    expect(cleanStoreLogo({ ...logoOf(), apple_touch_url: '/uploads/logo.png' })).toBeNull();
  });
});

describe('BrandMark', () => {
  it('shows the first letter of the name while the store has no logo', () => {
    render(withBrand({ name: 'Paris VPN', loading: false, logo: null }, <BrandMark />));
    expect(screen.getByTestId('brand-monogram')).toHaveTextContent('P');
    expect(screen.queryByTestId('brand-logo')).toBeNull();
  });

  it('shows the logo (sharp on dense screens) in place of the letter', () => {
    render(withBrand({ name: 'Paris VPN', loading: false, logo: logoOf() }, <BrandMark />));
    const img = screen.getByTestId('brand-logo').querySelector('img');
    expect(img).toHaveAttribute('src', logoOf().url);
    expect(img.getAttribute('srcset')).toContain(`${logoOf().url_2x} 2x`);
    expect(screen.queryByTestId('brand-monogram')).toBeNull();
  });

  it('uses the large rendition on the login card', () => {
    render(withBrand({ name: 'x', loading: false, logo: logoOf() }, <BrandMark size="lg" />));
    expect(screen.getByTestId('brand-logo').querySelector('img')).toHaveAttribute('src', logoOf().large_url);
  });

  it('falls back to the letter when the picture cannot be loaded, and tries again for a new version', () => {
    const { rerender } = render(withBrand({ name: 'Paris VPN', loading: false, logo: logoOf() }, <BrandMark />));
    fireEvent.error(screen.getByTestId('brand-logo').querySelector('img'));
    expect(screen.getByTestId('brand-monogram')).toBeInTheDocument();
    rerender(withBrand({ name: 'Paris VPN', loading: false, logo: logoOf('s1', 'v2def') }, <BrandMark />));
    expect(screen.getByTestId('brand-logo')).toBeInTheDocument();
  });

  it('renders nothing for logoOnly when there is no logo (the hero card keeps its text only)', () => {
    const { container } = render(
      withBrand({ name: 'x', loading: false, logo: null }, <BrandMark logoOnly size="sm" />),
    );
    expect(container).toBeEmptyDOMElement();
  });

  it('the header Logo keeps its accessible name and shows the badge', () => {
    render(withBrand({ name: 'Paris VPN', loading: false, logo: logoOf() }, <Logo />));
    expect(screen.getByRole('link', { name: /Paris VPN/ })).toBeInTheDocument();
    expect(screen.getByTestId('brand-logo')).toBeInTheDocument();
  });
});

describe('tab icon', () => {
  const icons = () => [...document.head.querySelectorAll('link[rel="icon"], link[rel="apple-touch-icon"]')];
  const Probe = (brand) => {
    useDocumentBrand(brand);
    return null;
  };
  beforeEach(() => icons().forEach((l) => l.remove()));
  afterEach(() => icons().forEach((l) => l.remove()));

  it('points the tab icon and the apple-touch icon at the store logo', () => {
    render(<Probe name="Paris VPN" loading={false} logo={logoOf()} />);
    expect(document.head.querySelector('link[rel="icon"]')).toHaveAttribute('href', logoOf().favicon_url);
    expect(document.head.querySelector('link[rel="apple-touch-icon"]')).toHaveAttribute(
      'href',
      logoOf().apple_touch_url,
    );
  });

  it("uses the server's first-letter icon for the host when there is no logo, and drops a stale apple-touch icon", () => {
    const { rerender } = render(<Probe name="Paris VPN" loading={false} logo={logoOf()} />);
    rerender(<Probe name="Paris VPN" loading={false} logo={null} />);
    expect(document.head.querySelector('link[rel="icon"]')).toHaveAttribute('href', SITE_ICON);
    expect(document.head.querySelector('link[rel="apple-touch-icon"]')).toBeNull();
  });

  it('does not touch the icons while the store is still loading', () => {
    render(<Probe name="" loading={true} logo={null} />);
    expect(icons()).toHaveLength(0);
  });
});
