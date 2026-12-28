// Product pictures in the admin panel, in a real browser: choosing a file with the real file chooser, the browser's own
// decoding (jsdom cannot decode a picture, so its unit tests replace the preview), the multipart upload that leaves
// the page, and the thumbnail that comes back. Core is mocked with page.route.
import { expect, test } from '@playwright/test';
import { failOnPageErrors, makePng, mockCore } from './helpers.js';

const PERMS = ['overview:rw', 'catalog:rw', 'infrastructure:rw', 'payments:rw', 'customers:rw', 'system:rw', 'self:rw'];
const PICTURE = {
  version: 'abc123abc123abc1',
  url: '/api/v1/products/p1/image/card?v=abc123abc123abc1',
  full_url: '/api/v1/products/p1/image/full?v=abc123abc123abc1',
  url_width: 800,
  width: 1600,
  height: 900, // wider than the 4:3 card: a crop cuts the left and right edges
  fit: 'cover',
  focus_x: 50,
  focus_y: 50,
};
const product = (image = null) => ({
  id: 'p1',
  code: 'vpn-30d-50g',
  name: 'Plan 30d',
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
  image,
});

async function openProducts(page, { image = null } = {}) {
  const state = { product: product(image), requests: [] };
  const record = (route, req) => state.requests.push({ route, method: req.method(), type: req.headers()['content-type'], body: req.postDataBuffer() });
  await mockCore(page, {
    'POST /api/v1/auth/refresh': { body: { access_token: 'test-token' } },
    'GET /api/v1/admin/me': { body: { permissions: PERMS, role: 'owner' } },
    'GET /api/v1/admin/products': () => [state.product],
    'GET /api/v1/admin/stores': [],
    'GET /api/v1/admin/panels': [],
    'GET /api/v1/admin/destinations': [],
    'GET /api/v1/admin/bundles': [],
    'PUT /api/v1/admin/products/p1/image': (req) => {
      record('image', req);
      state.product = product(PICTURE);
      return state.product;
    },
    'PATCH /api/v1/admin/products/p1/image': (req) => {
      record('framing', req);
      state.product = product({ ...PICTURE, ...JSON.parse(req.postData() || '{}') });
      return state.product;
    },
    'DELETE /api/v1/admin/products/p1/image': (req) => {
      record('remove', req);
      state.product = product(null);
      return state.product;
    },
    'PATCH /api/v1/admin/products/p1': (req) => {
      record('product', req);
      return state.product;
    },
  });
  // Registered after mockCore, so it answers first: the thumbnails are real, decodable pictures.
  await page.route('**/api/v1/products/*/image/*', (route) =>
    route.fulfill({ status: 200, contentType: 'image/png', body: makePng(8, 6) }),
  );
  await page.goto('/#/products');
  await page.getByRole('button', { name: 'ویرایش', exact: true }).first().click();
  await expect(page.getByText('ویرایش «Plan 30d»')).toBeVisible();
  return state;
}

const chooseFile = (page, file) => page.getByLabel('فایل تصویر محصول').setInputFiles(file);
const png = (name, width, height) => ({ name, mimeType: 'image/png', buffer: makePng(width, height) });
const save = (page) => page.getByRole('button', { name: 'ذخیره تغییرات' }).click();

test('the admin chooses a picture, sees it decoded, saves it and the product list shows it', async ({ page }) => {
  const assertNoErrors = failOnPageErrors(page);
  const state = await openProducts(page);

  await chooseFile(page, png('plan.png', 800, 600));
  // the browser really decoded the file: the preview is a picture, not a broken-image icon
  const preview = page.getByRole('img', { name: 'تصویر Plan 30d' });
  await expect(preview).toBeVisible();
  await expect.poll(() => preview.evaluate((i) => i.complete && i.naturalWidth)).toBe(800);
  expect(state.requests).toEqual([]); // nothing leaves the page before "save"

  await save(page);
  await expect.poll(() => state.requests.length).toBe(1);
  const [req] = state.requests;
  expect([req.route, req.method]).toEqual(['image', 'PUT']); // only the picture changed: no product PATCH
  expect(req.type).toMatch(/^multipart\/form-data; boundary=/);
  const text = req.body.toString('latin1');
  expect(text).toContain('name="file"; filename="plan.png"');
  expect(text).toContain('Content-Type: image/png');
  expect(text).toContain('\x89PNG');
  expect(text).toMatch(/name="fit"\r\n\r\ncover/);
  expect(text).toMatch(/name="focus_x"\r\n\r\n50/);
  expect(text).toMatch(/name="focus_y"\r\n\r\n50/);

  // the list reloads and shows the stored picture as the product's thumbnail
  await expect(page.getByText('ویرایش «Plan 30d»')).toBeHidden();
  const thumb = page.locator('img[src*="/api/v1/products/p1/image/card?v=abc123abc123abc1"]').first();
  await expect(thumb).toBeVisible();
  await expect.poll(() => thumb.evaluate((i) => i.complete && i.naturalWidth)).toBeGreaterThan(0);
  assertNoErrors();
});

test('a file the server would refuse is explained before anything is uploaded', async ({ page }) => {
  const assertNoErrors = failOnPageErrors(page);
  const state = await openProducts(page);

  await chooseFile(page, png('tiny.png', 100, 100)); // decoded by the browser, then judged by its real size
  await expect(page.getByText('تصویر خیلی کوچک است؛ هر ضلع باید دست‌کم ۲۰۰ پیکسل باشد.')).toBeVisible();

  await chooseFile(page, { name: 'notes.txt', mimeType: 'text/plain', buffer: Buffer.from('not a picture') });
  await expect(page.getByText('فقط تصویر JPG، PNG یا WebP مجاز است.')).toBeVisible();

  // right type, but the bytes are not a picture: the browser cannot decode it
  await chooseFile(page, { name: 'fake.png', mimeType: 'image/png', buffer: Buffer.from('this is not a png') });
  await expect(page.getByText('فایل، تصویر معتبری نیست یا خراب است.')).toBeVisible();

  await expect(page.getByRole('img', { name: 'تصویر Plan 30d' })).toHaveCount(0);
  expect(state.requests).toEqual([]);
  assertNoErrors();
});

test('re-framing a saved picture sends only the framing, never the file', async ({ page }) => {
  const assertNoErrors = failOnPageErrors(page);
  const state = await openProducts(page, { image: PICTURE });

  await expect(page.getByRole('img', { name: 'تصویر Plan 30d' })).toBeVisible();
  await page.getByText('نمایش کامل تصویر', { exact: true }).click();
  await save(page);

  await expect.poll(() => state.requests.length).toBe(1);
  const [req] = state.requests;
  expect([req.route, req.method]).toEqual(['framing', 'PATCH']);
  expect(JSON.parse(req.body.toString())).toEqual({ fit: 'contain' });
  assertNoErrors();
});

test('removing a picture sends DELETE and the thumbnail goes back to the placeholder', async ({ page }) => {
  const assertNoErrors = failOnPageErrors(page);
  const state = await openProducts(page, { image: PICTURE });

  await page.getByRole('button', { name: 'حذف تصویر' }).click();
  await save(page);

  await expect.poll(() => state.requests.length).toBe(1);
  expect(state.requests[0]).toMatchObject({ route: 'remove', method: 'DELETE' });
  await expect(page.getByText('ویرایش «Plan 30d»')).toBeHidden();
  await expect(page.locator('img[src*="/api/v1/products/p1/image/"]')).toHaveCount(0);
  assertNoErrors();
});
