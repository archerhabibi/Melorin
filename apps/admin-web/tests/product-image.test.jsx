import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ProductsView from '../src/features/catalog/ProductsView.tsx';
import {
  ProductImage,
  ProductThumb,
  NO_IMAGE_CHANGE,
  effectiveFraming,
  framingChanged,
  imageChanged,
} from '../src/features/catalog/ProductImage.tsx';
import { IMAGE_MAX_BYTES, checkImageFile, checkImageSides, readPreview } from '../src/features/catalog/productImage.ts';
import { DialogHost } from '../src/shared/ui.tsx';

// jsdom cannot decode pictures: the browser-side preview is replaced, everything else is the real module.
vi.mock('../src/features/catalog/productImage.ts', async (orig) => ({ ...(await orig()), readPreview: vi.fn() }));

const json = (body, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const api = { base: 'http://core.test' };
const file = (name = 'plan.png', type = 'image/png', bytes = 4) => new File([new Uint8Array(bytes)], name, { type });
const PREVIEW = { url: 'data:image/png;base64,AAAA', width: 800, height: 600 };

const PRODUCT = {
  id: 'p1',
  code: 'vpn-30d-50g',
  name: '۳۰ روزه ۵۰ گیگ',
  description: null,
  category: null,
  duration_days: 30,
  traffic_gb: 50,
  max_devices: null,
  currency: 'IRT',
  main_price: 150000,
  is_active: true,
  is_test: false,
  reseller_enabled: true,
  image: null,
};
const PICTURE = {
  version: 'abc123',
  url: '/api/v1/products/p1/image/card?v=abc123',
  full_url: '/api/v1/products/p1/image/full?v=abc123',
  url_width: 800,
  width: 1600,
  height: 900, // wider than the 4:3 card: a crop cuts the left and right edges
  fit: 'cover',
  focus_x: 50,
  focus_y: 50,
};
const WITH_PICTURE = { ...PRODUCT, image: PICTURE };
const COVER = { fit: 'cover', focus_x: 50, focus_y: 50 };

function mockFetch(products, extra = {}) {
  const calls = [];
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, o = {}) => {
    const method = o.method || 'GET';
    const path = String(url).replace(/^https?:\/\/[^/]+/, '');
    calls.push({ method, path, body: o.body });
    const key = `${method} ${path}`;
    if (extra[key]) return extra[key](o);
    if (method === 'GET' && path === '/api/v1/admin/products') return json(products);
    if (method === 'GET' && path === '/api/v1/admin/stores') return json([]);
    if (method === 'GET') return json([]);
    return json({ id: 'p1' });
  });
  return calls;
}
const writes = (calls) => calls.filter((c) => c.method !== 'GET').map((c) => `${c.method} ${c.path}`);

beforeEach(() => readPreview.mockResolvedValue(PREVIEW));
afterEach(() => {
  vi.restoreAllMocks();
  readPreview.mockReset();
});

describe('product picture rules', () => {
  it('accepts JPG, PNG and WebP up to the server limit and explains everything else', () => {
    for (const type of ['image/jpeg', 'image/png', 'image/webp']) expect(checkImageFile({ type, size: 1000 })).toBe('');
    expect(checkImageFile({ type: 'image/gif', size: 1000 })).toContain('JPG، PNG یا WebP');
    expect(checkImageFile({ type: 'image/svg+xml', size: 1000 })).toContain('JPG، PNG یا WebP');
    expect(checkImageFile({ type: 'image/png', size: 0 })).toBe('فایل خالی است.');
    expect(checkImageFile({ type: 'image/png', size: IMAGE_MAX_BYTES })).toBe('');
    expect(checkImageFile({ type: 'image/png', size: IMAGE_MAX_BYTES + 1 })).toContain('حجم تصویر زیاد است');
  });
  it('refuses a picture the server could not decode safely: 16 MP for PNG/WebP, 40 MP for JPEG', () => {
    expect(checkImageSides(4000, 4000, 'image/png')).toBe(''); // exactly 16 MP
    expect(checkImageSides(4001, 4000, 'image/png')).toContain('۱۶ مگاپیکسل');
    expect(checkImageSides(5000, 4000, 'image/webp')).toContain('JPG');
    expect(checkImageSides(8000, 5000, 'image/jpeg')).toBe(''); // exactly 40 MP: a 50 MP phone photo is fine only below that
    expect(checkImageSides(8001, 5000, 'image/jpeg')).toContain('۴۰ مگاپیکسل');
    expect(checkImageSides(6000, 6000)).toBe(''); // no type given: the JPEG limit
    expect(checkImageSides(150, 9000, 'image/png')).toContain('دست‌کم'); // too small wins over too big
  });
  it('wants at least 200 px on the short side', () => {
    expect(checkImageSides(200, 5000)).toBe('');
    expect(checkImageSides(199, 600)).toContain('دست‌کم');
    expect(checkImageSides(800, 120)).toContain('دست‌کم');
  });
});

describe('ProductImage picker', () => {
  const mount = (props = {}) => {
    const onChange = vi.fn();
    render(<ProductImage edit change={NO_IMAGE_CHANGE} onChange={onChange} {...props} />);
    return onChange;
  };

  it('offers to choose a picture when there is none, and reports the chosen file with its preview', async () => {
    const onChange = mount();
    expect(screen.getByRole('button', { name: 'انتخاب تصویر' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'حذف تصویر' })).not.toBeInTheDocument();
    const f = file();
    await userEvent.upload(screen.getByLabelText('فایل تصویر محصول'), f);
    await waitFor(() =>
      expect(onChange).toHaveBeenCalledWith({ file: f, preview: PREVIEW, remove: false, framing: COVER }),
    );
  });

  it('refuses a wrong file type before reading it', async () => {
    const onChange = mount();
    const input = screen.getByLabelText('فایل تصویر محصول');
    await userEvent.upload(input, file('x.gif', 'image/gif'), { applyAccept: false });
    expect(await screen.findByRole('alert')).toHaveTextContent('JPG، PNG یا WebP');
    expect(readPreview).not.toHaveBeenCalled();
    expect(onChange).not.toHaveBeenCalled();
  });

  it('refuses a PNG with too many pixels before uploading anything', async () => {
    const onChange = mount();
    readPreview.mockResolvedValueOnce({ url: 'data:x', width: 5000, height: 4000 });
    await userEvent.upload(screen.getByLabelText('فایل تصویر محصول'), file('big.png', 'image/png'));
    expect(await screen.findByRole('alert')).toHaveTextContent('بیش از حد بزرگ');
    expect(onChange).not.toHaveBeenCalled();
  });

  it('refuses a picture that is too small or that the browser cannot decode', async () => {
    const onChange = mount();
    readPreview.mockResolvedValueOnce({ url: 'data:x', width: 150, height: 900 });
    await userEvent.upload(screen.getByLabelText('فایل تصویر محصول'), file());
    expect(await screen.findByRole('alert')).toHaveTextContent('خیلی کوچک');
    readPreview.mockRejectedValueOnce(new Error('unreadable'));
    await userEvent.upload(screen.getByLabelText('فایل تصویر محصول'), file());
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('تصویر معتبری نیست'));
    expect(onChange).not.toHaveBeenCalled();
  });

  it('shows the current picture and marks it for removal; the removal can be undone', async () => {
    const onChange = mount({ current: PICTURE, name: PRODUCT.name });
    expect(screen.getByRole('img', { name: `تصویر ${PRODUCT.name}` })).toHaveAttribute('src', PICTURE.url);
    expect(screen.getByRole('button', { name: 'تغییر تصویر' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'حذف تصویر' }));
    expect(onChange).toHaveBeenCalledWith({ file: null, preview: null, remove: true, framing: null });
  });

  it('says what saving will do, and lets the admin back out', async () => {
    const onChange = vi.fn();
    const pending = { file: file(), preview: PREVIEW, remove: false, framing: null };
    const { rerender } = render(<ProductImage edit current={null} change={pending} onChange={onChange} />);
    expect(screen.getByRole('img')).toHaveAttribute('src', PREVIEW.url);
    expect(screen.getByText(/با «ذخیره تغییرات» در فروشگاه نمایش داده می‌شود/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'انصراف از تصویر جدید' }));
    expect(onChange).toHaveBeenLastCalledWith(NO_IMAGE_CHANGE);

    rerender(
      <ProductImage
        current={PICTURE}
        change={{ file: null, preview: null, remove: true, framing: null }}
        onChange={onChange}
      />,
    );
    expect(screen.queryByRole('img')).not.toBeInTheDocument();
    expect(screen.getByText('تصویر با «ساخت محصول» حذف می‌شود.')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'بازگرداندن تصویر' }));
    expect(onChange).toHaveBeenLastCalledWith(NO_IMAGE_CHANGE);
  });

  it('falls back to the plan icon when a thumbnail cannot be loaded', () => {
    const { container } = render(<ProductThumb p={WITH_PICTURE} />);
    const img = container.querySelector('img');
    expect(img).toHaveAttribute('src', PICTURE.url);
    img.dispatchEvent(new Event('error'));
    return waitFor(() => expect(container.querySelector('img')).toBeNull());
  });
});

describe('products screen: saving the picture', () => {
  const openEdit = async (product) => {
    render(
      <>
        <DialogHost />
        <ProductsView api={api} toast={vi.fn()} />
      </>,
    );
    await screen.findByText(product.name);
    await userEvent.click(screen.getByRole('button', { name: 'ویرایش' }));
    return screen.findByRole('dialog');
  };
  const pickFile = (f = file()) => userEvent.upload(screen.getByLabelText('فایل تصویر محصول'), f);

  it('shows the picture in the product list, resolved against the API base', async () => {
    mockFetch([WITH_PICTURE]);
    const { container } = render(<ProductsView api={api} toast={vi.fn()} />);
    await screen.findByText(PRODUCT.name);
    expect(container.querySelector(`img[src="${api.base}${PICTURE.url}"]`)).not.toBeNull();
  });

  it('uploads a picked picture with PUT and sends no product update when only the picture changed', async () => {
    const calls = mockFetch([PRODUCT]);
    await openEdit(PRODUCT);
    const f = file();
    await pickFile(f);
    await userEvent.click(await screen.findByRole('button', { name: 'ذخیره تغییرات' }));
    await waitFor(() => expect(writes(calls)).toEqual(['PUT /api/v1/admin/products/p1/image']));
    const put = calls.find((c) => c.method === 'PUT');
    expect(put.body).toBeInstanceOf(FormData);
    expect(put.body.get('file')).toBe(f);
    // a new picture is framed by what the form says: fill the card, centred, until the admin changes it
    expect([put.body.get('fit'), put.body.get('focus_x'), put.body.get('focus_y')]).toEqual(['cover', '50', '50']);
  });

  it('updates the fields first and then the picture when both changed', async () => {
    const calls = mockFetch([PRODUCT]);
    await openEdit(PRODUCT);
    const name = screen.getByDisplayValue(PRODUCT.name);
    await userEvent.clear(name);
    await userEvent.type(name, 'پلن جدید');
    await pickFile();
    await userEvent.click(screen.getByRole('button', { name: 'ذخیره تغییرات' }));
    await waitFor(() =>
      expect(writes(calls)).toEqual(['PATCH /api/v1/admin/products/p1', 'PUT /api/v1/admin/products/p1/image']),
    );
  });

  it('removes the current picture with DELETE', async () => {
    const calls = mockFetch([WITH_PICTURE]);
    await openEdit(WITH_PICTURE);
    await userEvent.click(screen.getByRole('button', { name: 'حذف تصویر' }));
    await userEvent.click(screen.getByRole('button', { name: 'ذخیره تغییرات' }));
    await waitFor(() => expect(writes(calls)).toEqual(['DELETE /api/v1/admin/products/p1/image']));
  });

  const createProduct = async (toast, f = file()) => {
    render(
      <>
        <DialogHost />
        <ProductsView api={api} toast={toast} />
      </>,
    );
    await screen.findByText(PRODUCT.name);
    await userEvent.click(screen.getByRole('button', { name: /افزودن محصول/ }));
    const dialog = await screen.findByRole('dialog');
    await userEvent.type(within(dialog).getByPlaceholderText(/۳۰ روزه ۵۰ گیگ/), 'پلن تازه');
    await userEvent.click(within(dialog).getByRole('switch', { name: 'نامحدود' }));
    const nums = dialog.querySelectorAll('input[inputmode="numeric"]');
    await userEvent.type(nums[nums.length - 1], '90000'); // the last numeric field is the store price
    await pickFile(f);
    await userEvent.click(within(dialog).getByRole('button', { name: 'ساخت محصول' }));
  };

  it('uploads the picture of a new product only after the product has been created', async () => {
    const calls = mockFetch([PRODUCT], {
      'POST /api/v1/admin/products': () => json({ ...PRODUCT, id: 'p9' }, 201),
    });
    const toast = vi.fn();
    const f = file();
    await createProduct(toast, f);
    await waitFor(() =>
      expect(writes(calls)).toEqual(['POST /api/v1/admin/products', 'PUT /api/v1/admin/products/p9/image']),
    );
    expect(calls.find((c) => c.method === 'PUT').body.get('file')).toBe(f);
    await waitFor(() => expect(toast).toHaveBeenCalledWith('محصول ساخته شد'));
  });

  it('closes the drawer after a created product whose picture failed, so retrying cannot create a second product', async () => {
    const calls = mockFetch([PRODUCT], {
      'POST /api/v1/admin/products': () => json({ ...PRODUCT, id: 'p9' }, 201),
      'PUT /api/v1/admin/products/p9/image': () => json({ error: { message: 'حجم تصویر زیاد است.' } }, 413),
    });
    const toast = vi.fn();
    await createProduct(toast);
    await waitFor(() => expect(toast).toHaveBeenCalledTimes(1));
    expect(toast.mock.calls[0][0]).toContain('محصول ساخته شد اما تصویر ذخیره نشد: حجم تصویر زیاد است.');
    expect(toast.mock.calls[0][0]).toContain('ویرایش');
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(writes(calls).filter((w) => w.startsWith('POST'))).toHaveLength(1);
  });

  it('keeps the drawer open with the reason when the picture is refused for an existing product', async () => {
    const calls = mockFetch([PRODUCT], {
      'PUT /api/v1/admin/products/p1/image': () =>
        json({ error: { message: 'فایل، تصویر معتبری نیست یا خراب است.' } }, 422),
    });
    await openEdit(PRODUCT);
    await pickFile();
    await userEvent.click(screen.getByRole('button', { name: 'ذخیره تغییرات' }));
    expect(await screen.findByText(/تصویر ذخیره نشد: فایل، تصویر معتبری نیست/)).toBeInTheDocument();
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(writes(calls)).toEqual(['PUT /api/v1/admin/products/p1/image']);
  });
});

describe('ProductImage framing controls', () => {
  const mount = (props = {}) => {
    const onChange = vi.fn();
    render(<ProductImage edit current={PICTURE} change={NO_IMAGE_CHANGE} onChange={onChange} {...props} />);
    return onChange;
  };
  const SLIDER_X = 'موقعیت افقی تصویر';
  const SLIDER_Y = 'موقعیت عمودی تصویر';

  it('offers no framing controls while the product has no picture', () => {
    mount({ current: null });
    expect(screen.queryByRole('radiogroup', { name: 'نحوه‌ی نمایش در کارت فروشگاه' })).not.toBeInTheDocument();
    expect(screen.queryByRole('slider')).not.toBeInTheDocument();
  });

  it('shows only the slider of the axis a crop really cuts: a wide picture loses its sides, a tall one top and bottom', () => {
    const wide = render(<ProductImage edit current={PICTURE} change={NO_IMAGE_CHANGE} onChange={vi.fn()} />);
    expect(screen.getByRole('slider', { name: SLIDER_X })).toBeInTheDocument();
    expect(screen.queryByRole('slider', { name: SLIDER_Y })).not.toBeInTheDocument();
    wide.unmount();
    const tall = render(
      <ProductImage
        edit
        current={{ ...PICTURE, width: 900, height: 1600 }}
        change={NO_IMAGE_CHANGE}
        onChange={vi.fn()}
      />,
    );
    expect(screen.getByRole('slider', { name: SLIDER_Y })).toBeInTheDocument();
    expect(screen.queryByRole('slider', { name: SLIDER_X })).not.toBeInTheDocument();
    tall.unmount();
  });

  it('says nothing is cut for a picture that already is 4:3', () => {
    mount({ current: { ...PICTURE, width: 1200, height: 900 } });
    expect(screen.queryByRole('slider')).not.toBeInTheDocument();
    expect(screen.getByText(/هم‌نسبت کادر ۴ به ۳ است/)).toBeInTheDocument();
  });

  it('reports the focus point the admin chooses, keeping the rest of the framing', () => {
    const onChange = mount();
    fireEvent.change(screen.getByRole('slider', { name: SLIDER_X }), { target: { value: '20' } });
    expect(onChange).toHaveBeenLastCalledWith({
      file: null,
      preview: null,
      remove: false,
      framing: { fit: 'cover', focus_x: 20, focus_y: 50 },
    });
  });

  it('switches between filling the card and showing the picture whole; whole needs no focus point', async () => {
    const onChange = mount();
    expect(screen.getByRole('radio', { name: 'پر کردن کادر' })).toHaveAttribute('aria-checked', 'true');
    await userEvent.click(screen.getByRole('radio', { name: 'نمایش کامل تصویر' }));
    expect(onChange).toHaveBeenLastCalledWith({
      file: null,
      preview: null,
      remove: false,
      framing: { fit: 'contain', focus_x: 50, focus_y: 50 },
    });
  });

  it('draws the preview the way the store does', () => {
    const { container, rerender } = render(
      <ProductImage edit current={{ ...PICTURE, focus_x: 20 }} change={NO_IMAGE_CHANGE} onChange={vi.fn()} />,
    );
    const shown = screen.getByRole('img');
    expect(shown.style.objectPosition).toBe('20% 50%');
    expect(shown.className).toContain('object-cover');
    expect(container.querySelectorAll('img')).toHaveLength(1);
    rerender(
      <ProductImage edit current={{ ...PICTURE, fit: 'contain' }} change={NO_IMAGE_CHANGE} onChange={vi.fn()} />,
    );
    expect(screen.getByRole('img').className).toContain('object-contain');
    expect(container.querySelectorAll('img')).toHaveLength(2); // the blurred backdrop of the whole picture
  });

  it('tells the admin when only the framing changes that no new upload happens', () => {
    mount({ change: { ...NO_IMAGE_CHANGE, framing: { ...COVER, focus_x: 10 } } });
    expect(screen.getByText(/نحوه‌ی نمایش جدید با «ذخیره تغییرات» در فروشگاه اعمال می‌شود/)).toBeInTheDocument();
  });
});

describe('what counts as a picture change', () => {
  it('counts a new file, a removal and a framing that differs from the saved one - nothing else', () => {
    expect(imageChanged(NO_IMAGE_CHANGE, PICTURE)).toBe(false);
    expect(imageChanged({ ...NO_IMAGE_CHANGE, framing: COVER }, PICTURE)).toBe(false); // touched, but the same as saved
    expect(imageChanged({ ...NO_IMAGE_CHANGE, framing: { ...COVER, focus_y: 10 } }, PICTURE)).toBe(true);
    expect(imageChanged({ ...NO_IMAGE_CHANGE, remove: true }, PICTURE)).toBe(true);
    expect(imageChanged({ ...NO_IMAGE_CHANGE, file: file(), preview: PREVIEW, framing: COVER }, null)).toBe(true);
    // without a saved picture there is nothing to re-frame
    expect(framingChanged({ ...NO_IMAGE_CHANGE, framing: { ...COVER, fit: 'contain' } }, null)).toBe(false);
  });

  it("gives a replacement the framing sent with it and never the old picture's", () => {
    const saved = { ...PICTURE, fit: 'contain', focus_x: 10, focus_y: 90 };
    expect(effectiveFraming(NO_IMAGE_CHANGE, saved)).toEqual({ fit: 'contain', focus_x: 10, focus_y: 90 });
    expect(effectiveFraming({ ...NO_IMAGE_CHANGE, file: file(), preview: PREVIEW }, saved)).toEqual(COVER);
  });
});

describe('products screen: framing a saved picture', () => {
  const openEdit = async (product) => {
    render(
      <>
        <DialogHost />
        <ProductsView api={api} toast={vi.fn()} />
      </>,
    );
    await screen.findByText(product.name);
    await userEvent.click(screen.getByRole('button', { name: 'ویرایش' }));
    return screen.findByRole('dialog');
  };

  it('sends only what changed, with PATCH, and uploads nothing', async () => {
    const calls = mockFetch([WITH_PICTURE]);
    await openEdit(WITH_PICTURE);
    await userEvent.click(screen.getByRole('radio', { name: 'نمایش کامل تصویر' }));
    await userEvent.click(screen.getByRole('button', { name: 'ذخیره تغییرات' }));
    await waitFor(() => expect(writes(calls)).toEqual(['PATCH /api/v1/admin/products/p1/image']));
    expect(JSON.parse(calls.find((c) => c.method === 'PATCH').body)).toEqual({ fit: 'contain' });
  });

  it('saves a moved focus point without touching the product fields', async () => {
    const calls = mockFetch([WITH_PICTURE]);
    await openEdit(WITH_PICTURE);
    fireEvent.change(screen.getByRole('slider', { name: 'موقعیت افقی تصویر' }), { target: { value: '15' } });
    await userEvent.click(screen.getByRole('button', { name: 'ذخیره تغییرات' }));
    await waitFor(() => expect(writes(calls)).toEqual(['PATCH /api/v1/admin/products/p1/image']));
    expect(JSON.parse(calls.find((c) => c.method === 'PATCH').body)).toEqual({ focus_x: 15 });
  });

  it('uploads a new file with the framing the admin chose for it', async () => {
    const calls = mockFetch([{ ...WITH_PICTURE, image: { ...PICTURE, fit: 'contain', focus_x: 10 } }]);
    await openEdit(WITH_PICTURE);
    await userEvent.upload(screen.getByLabelText('فایل تصویر محصول'), file());
    // the replacement starts from the default framing, not from the old picture's
    expect(await screen.findByRole('radio', { name: 'پر کردن کادر' })).toHaveAttribute('aria-checked', 'true');
    await userEvent.click(screen.getByRole('button', { name: 'ذخیره تغییرات' }));
    await waitFor(() => expect(writes(calls)).toEqual(['PUT /api/v1/admin/products/p1/image']));
    const put = calls.find((c) => c.method === 'PUT').body;
    expect([put.get('fit'), put.get('focus_x'), put.get('focus_y')]).toEqual(['cover', '50', '50']);
  });

  it('keeps the drawer open with the reason when the framing is refused', async () => {
    const calls = mockFetch([WITH_PICTURE], {
      'PATCH /api/v1/admin/products/p1/image': () => json({ error: { message: 'تصویری برای این محصول نیست.' } }, 404),
    });
    await openEdit(WITH_PICTURE);
    await userEvent.click(screen.getByRole('radio', { name: 'نمایش کامل تصویر' }));
    await userEvent.click(screen.getByRole('button', { name: 'ذخیره تغییرات' }));
    expect(await screen.findByText(/تصویر ذخیره نشد: تصویری برای این محصول نیست/)).toBeInTheDocument();
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(writes(calls)).toEqual(['PATCH /api/v1/admin/products/p1/image']);
  });
});
