// Main store logo in the admin panel: live preview, multipart upload, replace, remove, and no reach into other stores.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import StoresView from '../src/features/stores/StoresView.tsx';
import StoreLogoCard from '../src/features/stores/StoreLogoCard.tsx';
import { LOGO_MAX_BYTES, checkLogoFile } from '../src/features/stores/storeLogo.ts';

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const api = { base: 'http://core.test' };
const PATH = '/api/v1/admin/stores/main/logo';
const LOGO = {
  version: 'v1abc',
  favicon_url: '/api/v1/stores/s1/logo/32?v=v1abc',
  url: '/api/v1/stores/s1/logo/64?v=v1abc',
  url_2x: '/api/v1/stores/s1/logo/128?v=v1abc',
  apple_touch_url: '/api/v1/stores/s1/logo/180?v=v1abc',
  large_url: '/api/v1/stores/s1/logo/512?v=v1abc',
  fit: 'contain',
  has_alpha: true,
  width: 800,
  height: 800,
  source_format: 'png',
  updated_at: '2026-12-19T10:00:00Z',
};
const png = (name = 'logo.png', size = 1500) => new File([new Uint8Array(size)], name, { type: 'image/png' });

beforeEach(() => {
  URL.createObjectURL = vi.fn(() => 'blob:chosen-logo');
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => vi.restoreAllMocks());

/** Core stub for the logo route (and the stores list when `stores` is given). Returns every request it saw. */
function stubCore({ initial = null, put, stores } = {}) {
  const calls = [];
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, o = {}) => {
    const path = String(url).replace(/^https?:\/\/[^/]+/, '');
    const method = o.method || 'GET';
    calls.push({ method, path, body: o.body });
    if (path === PATH && method === 'GET') return json({ logo: initial });
    if (path === PATH && method === 'PUT') return put ? put() : json({ logo: LOGO });
    if (path === PATH && method === 'DELETE') return json({ logo: null });
    if (path === '/api/v1/admin/stores' && method === 'GET') return json(stores || []);
    return json([]);
  });
  return calls;
}

describe('checkLogoFile', () => {
  it('accepts PNG, JPG and WebP; refuses SVG, other types, empty and oversized files', () => {
    for (const type of ['image/png', 'image/jpeg', 'image/webp'])
      expect(checkLogoFile({ name: 'a', type, size: 10 })).toBeNull();
    expect(checkLogoFile({ name: 'a.svg', type: 'image/svg+xml', size: 10 })).toMatch(/SVG/);
    expect(checkLogoFile({ name: 'a.svg', type: '', size: 10 })).toMatch(/SVG/);
    expect(checkLogoFile({ name: 'a.gif', type: 'image/gif', size: 10 })).toMatch(/PNG/);
    expect(checkLogoFile({ name: 'a.png', type: 'image/png', size: LOGO_MAX_BYTES + 1 })).toMatch(/مگابایت/);
    expect(checkLogoFile({ name: 'a.png', type: 'image/png', size: 0 })).toMatch(/خالی/);
  });
});

describe('main store logo card', () => {
  const renderCard = (props = {}) => {
    const call = (p, o) => fetch(`${api.base}${p}`, o);
    return render(<StoreLogoCard call={call} name="Paris VPN" toast={vi.fn()} {...props} />);
  };

  it('shows the first-letter badge while there is no logo and offers nothing to delete', async () => {
    stubCore();
    renderCard();
    expect(await screen.findByTestId('store-logo-card')).toBeInTheDocument();
    expect(screen.getAllByText('P').length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: /حذف لوگو/ })).toBeNull();
    expect(screen.getByRole('button', { name: 'ذخیرهٔ لوگو' })).toBeDisabled();
  });

  it('previews the chosen file live and sends nothing until "save"', async () => {
    const calls = stubCore();
    renderCard();
    await screen.findByTestId('store-logo-card');
    await userEvent.upload(screen.getByLabelText(/انتخاب لوگو/), png());
    const imgs = screen.getByTestId('logo-preview').querySelectorAll('img');
    expect(imgs.length).toBeGreaterThan(0);
    imgs.forEach((i) => expect(i.getAttribute('src')).toBe('blob:chosen-logo'));
    expect(screen.getByText(/این پیش‌نمایش است/)).toBeInTheDocument();
    expect(calls.filter((c) => c.method !== 'GET')).toHaveLength(0);
  });

  it('uploads the file and the fit as multipart to stores/main/logo, then shows the saved logo', async () => {
    const calls = stubCore();
    const toast = vi.fn();
    renderCard({ toast });
    await screen.findByTestId('store-logo-card');
    await userEvent.upload(screen.getByLabelText(/انتخاب لوگو/), png('brand.png'));
    await userEvent.click(screen.getByLabelText(/برش مربع از وسط/));
    await userEvent.click(screen.getByRole('button', { name: 'ذخیرهٔ لوگو' }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith('لوگوی فروشگاه ذخیره شد'));
    const put = calls.find((c) => c.method === 'PUT');
    expect(put.path).toBe(PATH);
    expect(put.body).toBeInstanceOf(FormData);
    expect(put.body.get('file').name).toBe('brand.png');
    expect(put.body.get('fit')).toBe('cover');
    expect(await screen.findByRole('button', { name: /حذف لوگو/ })).toBeInTheDocument();
    expect(screen.getByTestId('logo-preview').querySelector('img').getAttribute('src')).toBe(LOGO.url);
  });

  it('refuses an SVG in the browser: reason shown, no request, save stays disabled', async () => {
    const calls = stubCore();
    const user = userEvent.setup({ applyAccept: false });
    renderCard();
    await screen.findByTestId('store-logo-card');
    const svg = new File(['<svg xmlns="http://www.w3.org/2000/svg"/>'], 'logo.svg', { type: 'image/svg+xml' });
    await user.upload(screen.getByLabelText(/انتخاب لوگو/), svg);
    expect(screen.getByTestId('logo-error')).toHaveTextContent('SVG');
    expect(screen.getByRole('button', { name: 'ذخیرهٔ لوگو' })).toBeDisabled();
    expect(calls.filter((c) => c.method !== 'GET')).toHaveLength(0);
  });

  it("shows Core's own reason when it refuses the upload and keeps the choice for a retry", async () => {
    stubCore({
      put: () => json({ error: { code: 'validation_error', message: 'محتوای فایل تصویر معتبر نیست.' } }, 422),
    });
    const toast = vi.fn();
    renderCard({ toast });
    await screen.findByTestId('store-logo-card');
    await userEvent.upload(screen.getByLabelText(/انتخاب لوگو/), png());
    await userEvent.click(screen.getByRole('button', { name: 'ذخیرهٔ لوگو' }));
    expect(await screen.findByTestId('logo-error')).toHaveTextContent('محتوای فایل تصویر معتبر نیست.');
    expect(toast).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'ذخیرهٔ لوگو' })).toBeEnabled();
  });

  it('shows the current logo and removes it after confirmation', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    const calls = stubCore({ initial: LOGO });
    const toast = vi.fn();
    renderCard({ toast });
    const del = await screen.findByRole('button', { name: /حذف لوگو/ });
    expect(screen.getByTestId('logo-preview').querySelector('img').getAttribute('src')).toBe(LOGO.url);
    expect(screen.getByText(/800×800/)).toBeInTheDocument();
    await userEvent.click(del);
    await waitFor(() => expect(toast).toHaveBeenCalledWith('لوگوی فروشگاه حذف شد'));
    expect(calls.find((c) => c.method === 'DELETE').path).toBe(PATH);
    expect(screen.queryByRole('button', { name: /حذف لوگو/ })).toBeNull();
  });

  it('does not delete when the admin declines the confirmation', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(false);
    const calls = stubCore({ initial: LOGO });
    renderCard();
    await userEvent.click(await screen.findByRole('button', { name: /حذف لوگو/ }));
    expect(calls.filter((c) => c.method === 'DELETE')).toHaveLength(0);
  });

  it('says so when the logo settings cannot be loaded', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(json({}, 500));
    renderCard();
    expect(await screen.findByText(/در دسترس نیست/)).toBeInTheDocument();
  });
});

describe('stores screen', () => {
  const STORES = [
    { id: 's1', name: 'فروشگاه اصلی', slug: 'main', kind: 'main', status: 'active', currency: 'IRT' },
    {
      id: 's2',
      name: 'Tehran Net',
      slug: 'tehran',
      kind: 'reseller',
      status: 'active',
      currency: 'IRT',
      parent_store_id: 's1',
    },
  ];
  const open = async (text) => {
    await userEvent.click(await screen.findByText(text));
    return screen.findByRole('dialog');
  };

  it("offers the logo on the MAIN store's drawer", async () => {
    stubCore({ stores: STORES });
    render(<StoresView api={api} toast={vi.fn()} />);
    const dlg = await open('main');
    expect(await within(dlg).findByTestId('store-logo-card')).toBeInTheDocument();
  });

  it("never offers or requests a reseller store's logo: that store manages its own from its panel", async () => {
    const calls = stubCore({ stores: STORES });
    render(<StoresView api={api} toast={vi.fn()} />);
    const dlg = await open('tehran');
    expect(within(dlg).queryByTestId('store-logo-card')).toBeNull();
    expect(within(dlg).queryByText(/انتخاب لوگو/)).toBeNull();
    expect(calls.filter((c) => /logo/.test(c.path))).toHaveLength(0);
  });
});
