// Reseller › Settings › store logo: pick with a live preview, upload as multipart, replace, remove; refused files never leave the browser.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ResellerLogo, { LOGO_MAX_BYTES, checkLogoFile } from '../src/reseller/ResellerLogo.tsx';

const res = (body, status = 200) => new Response(JSON.stringify(body), { status });
const BASE = '/api/v1/stores/s1/reseller';
const LOGO = {
  version: 'v1abc',
  favicon_url: '/api/v1/stores/s1/logo/32?v=v1abc',
  url: '/api/v1/stores/s1/logo/64?v=v1abc',
  url_2x: '/api/v1/stores/s1/logo/128?v=v1abc',
  apple_touch_url: '/api/v1/stores/s1/logo/180?v=v1abc',
  large_url: '/api/v1/stores/s1/logo/512?v=v1abc',
  fit: 'contain',
  has_alpha: true,
  width: 600,
  height: 600,
  source_format: 'png',
  updated_at: '2026-12-19T10:00:00Z',
};
const png = (name = 'logo.png', size = 1200) => new File([new Uint8Array(size)], name, { type: 'image/png' });

beforeEach(() => {
  URL.createObjectURL = vi.fn(() => 'blob:chosen-logo');
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => vi.restoreAllMocks());

/** Core stub: GET answers `initial`; PUT answers what `put` returns; DELETE clears. */
function stub({ initial = null, put } = {}) {
  const calls = [];
  const coreFetch = vi.fn(async (path, init = {}) => {
    const method = init.method || 'GET';
    calls.push({ path, method, body: init.body });
    if (method === 'GET') return res({ logo: initial });
    if (method === 'PUT') return put ? put() : res({ logo: LOGO });
    if (method === 'DELETE') return res({ logo: null });
    return res({}, 405);
  });
  return { coreFetch, calls };
}

describe('checkLogoFile', () => {
  it('accepts PNG, JPG and WebP within the size limit', () => {
    for (const type of ['image/png', 'image/jpeg', 'image/webp']) {
      expect(checkLogoFile({ name: 'a', type, size: 1000 })).toBeNull();
    }
  });

  it('refuses SVG (also by extension), other types, empty and oversized files, each with a Persian reason', () => {
    expect(checkLogoFile({ name: 'a.svg', type: 'image/svg+xml', size: 10 })).toMatch(/SVG/);
    expect(checkLogoFile({ name: 'a.svg', type: '', size: 10 })).toMatch(/SVG/);
    expect(checkLogoFile({ name: 'a.gif', type: 'image/gif', size: 10 })).toMatch(/PNG/);
    expect(checkLogoFile({ name: 'a.pdf', type: 'application/pdf', size: 10 })).toMatch(/PNG/);
    expect(checkLogoFile({ name: 'a.png', type: 'image/png', size: LOGO_MAX_BYTES + 1 })).toMatch(/مگابایت/);
    expect(checkLogoFile({ name: 'a.png', type: 'image/png', size: 0 })).toMatch(/خالی/);
  });
});

describe('reseller › store logo', () => {
  it('shows the first-letter badge while the store has no logo, and nothing to delete', async () => {
    const { coreFetch } = stub();
    render(<ResellerLogo coreFetch={coreFetch} base={BASE} notify={vi.fn()} storeName="Paris VPN" />);
    expect(await screen.findByTestId('reseller-logo')).toBeInTheDocument();
    expect(coreFetch).toHaveBeenCalledWith(`${BASE}/logo`);
    expect(screen.getAllByText('P').length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: /حذف لوگو/ })).toBeNull();
    expect(screen.getByRole('button', { name: /ذخیرهٔ لوگو/ })).toBeDisabled();
  });

  it('previews the chosen file live (light and dark) and changes nothing until "save"', async () => {
    const { coreFetch, calls } = stub();
    render(<ResellerLogo coreFetch={coreFetch} base={BASE} notify={vi.fn()} storeName="Paris VPN" />);
    await screen.findByTestId('reseller-logo');
    await userEvent.upload(screen.getByLabelText(/انتخاب لوگو/), png());
    const preview = screen.getByTestId('logo-preview');
    const imgs = preview.querySelectorAll('img');
    expect(imgs.length).toBeGreaterThan(0);
    imgs.forEach((i) => expect(i.getAttribute('src')).toBe('blob:chosen-logo'));
    expect(screen.getByText(/این پیش‌نمایش است/)).toBeInTheDocument();
    expect(calls.filter((c) => c.method !== 'GET')).toHaveLength(0);
  });

  it("sends the file and the fit as multipart to the reseller's own logo endpoint, then tells the page to refresh the brand", async () => {
    const { coreFetch, calls } = stub();
    const notify = vi.fn();
    const onChanged = vi.fn();
    render(
      <ResellerLogo coreFetch={coreFetch} base={BASE} notify={notify} storeName="Paris VPN" onChanged={onChanged} />,
    );
    await screen.findByTestId('reseller-logo');
    await userEvent.upload(screen.getByLabelText(/انتخاب لوگو/), png('brand.png'));
    await userEvent.click(screen.getByLabelText(/برش مربع از وسط/));
    await userEvent.click(screen.getByRole('button', { name: /ذخیرهٔ لوگو/ }));
    await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1));
    const put = calls.find((c) => c.method === 'PUT');
    expect(put.path).toBe(`${BASE}/logo`);
    expect(put.body).toBeInstanceOf(FormData);
    expect(put.body.get('file').name).toBe('brand.png');
    expect(put.body.get('fit')).toBe('cover');
    expect(notify).toHaveBeenCalledWith('لوگو ذخیره شد');
    // the saved logo now comes from the server (versioned URL), and a delete button appears
    expect(await screen.findByRole('button', { name: /حذف لوگو/ })).toBeInTheDocument();
    expect(screen.getByTestId('logo-preview').querySelector('img').getAttribute('src')).toBe(LOGO.url);
  });

  it('refuses an SVG in the browser: reason shown, no request, save stays disabled', async () => {
    const { coreFetch, calls } = stub();
    const user = userEvent.setup({ applyAccept: false });
    render(<ResellerLogo coreFetch={coreFetch} base={BASE} notify={vi.fn()} storeName="Paris VPN" />);
    await screen.findByTestId('reseller-logo');
    const svg = new File(['<svg xmlns="http://www.w3.org/2000/svg"/>'], 'logo.svg', { type: 'image/svg+xml' });
    await user.upload(screen.getByLabelText(/انتخاب لوگو/), svg);
    expect(screen.getByTestId('logo-error')).toHaveTextContent('SVG');
    expect(screen.getByRole('button', { name: /ذخیرهٔ لوگو/ })).toBeDisabled();
    expect(calls.filter((c) => c.method !== 'GET')).toHaveLength(0);
  });

  it("shows the server's own reason when it refuses the upload, and keeps the choice so the reseller can try again", async () => {
    const { coreFetch } = stub({
      put: () => res({ error: { code: 'validation_error', message: 'محتوای فایل تصویر معتبر نیست.' } }, 422),
    });
    const onChanged = vi.fn();
    render(<ResellerLogo coreFetch={coreFetch} base={BASE} notify={vi.fn()} storeName="x" onChanged={onChanged} />);
    await screen.findByTestId('reseller-logo');
    await userEvent.upload(screen.getByLabelText(/انتخاب لوگو/), png());
    await userEvent.click(screen.getByRole('button', { name: /ذخیرهٔ لوگو/ }));
    expect(await screen.findByTestId('logo-error')).toHaveTextContent('محتوای فایل تصویر معتبر نیست.');
    expect(onChanged).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: /ذخیرهٔ لوگو/ })).toBeEnabled();
  });

  it('shows the current logo and removes it after confirmation', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    const { coreFetch, calls } = stub({ initial: LOGO });
    const notify = vi.fn();
    const onChanged = vi.fn();
    render(
      <ResellerLogo coreFetch={coreFetch} base={BASE} notify={notify} storeName="Paris VPN" onChanged={onChanged} />,
    );
    const del = await screen.findByRole('button', { name: /حذف لوگو/ });
    expect(screen.getByTestId('logo-preview').querySelector('img').getAttribute('src')).toBe(LOGO.url);
    expect(screen.getByText(/600×600/)).toBeInTheDocument();
    await userEvent.click(del);
    await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1));
    expect(calls.find((c) => c.method === 'DELETE').path).toBe(`${BASE}/logo`);
    expect(notify).toHaveBeenCalledWith('لوگو حذف شد');
    expect(screen.queryByRole('button', { name: /حذف لوگو/ })).toBeNull();
  });

  it('does nothing when the reseller declines the delete confirmation', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(false);
    const { coreFetch, calls } = stub({ initial: LOGO });
    render(<ResellerLogo coreFetch={coreFetch} base={BASE} notify={vi.fn()} storeName="x" />);
    await userEvent.click(await screen.findByRole('button', { name: /حذف لوگو/ }));
    expect(calls.filter((c) => c.method === 'DELETE')).toHaveLength(0);
  });

  it('shows "unavailable" when the settings cannot be loaded', async () => {
    const coreFetch = vi.fn(async () => res({}, 500));
    render(<ResellerLogo coreFetch={coreFetch} base={BASE} notify={vi.fn()} storeName="x" />);
    expect(await screen.findByText(/در دسترس نیست/)).toBeInTheDocument();
  });
});
