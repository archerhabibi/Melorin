// Product pictures on the storefront, in a real browser: jsdom cannot decode pictures or lay a grid out, so what the
// customer actually sees (a decoded picture, the admin's framing, level cards, a quiet fallback) is checked here.
import { expect, test } from '@playwright/test';
import { failOnPageErrors, makePng, mockCore } from './helpers.js';

// A real PNG: the browser decodes whatever the route answers.
const PIXEL = makePng(8, 6);

const picture = (id, extra = {}) => ({
  version: `v${id}aaaaaaaaaaaaaa`,
  url: `/api/v1/products/${id}/image/card?v=v${id}aaaaaaaaaaaaaa`,
  full_url: `/api/v1/products/${id}/image/full?v=v${id}aaaaaaaaaaaaaa`,
  url_width: 800,
  width: 1600,
  height: 900,
  fit: 'cover',
  focus_x: 20,
  focus_y: 80,
  ...extra,
});
const plan = (id, name, image = null) => ({
  id,
  product_id: id,
  name,
  price: 100000,
  duration_days: 30,
  traffic_gb: 50,
  image,
});

function handlers(packages) {
  return {
    'GET /api/v1/auth/telegram/config': { enabled: false },
    'GET /api/v1/auth/google/config': { enabled: false },
    'GET /api/v1/stores/main': { id: 'store-main', name: 'E2E Shop', bot_username: null },
    'GET /api/v1/stores/store-main/bundles': [{ id: 'b1', name: 'E2E Bundle', selection_mode: 'auto' }],
    'GET /api/v1/stores/store-main/bundles/b1/packages': packages,
    'POST /api/v1/auth/refresh': { status: 401, body: { detail: 'no session' } },
  };
}

// Registered after mockCore: Playwright runs the newest matching route first, so these answer before its 404.
async function servePictures(page, { broken = [] } = {}) {
  const asked = [];
  await page.route('**/api/v1/products/*/image/*', (route) => {
    const url = new URL(route.request().url());
    asked.push(url.pathname + url.search);
    const id = url.pathname.split('/')[4];
    if (broken.includes(id)) return route.fulfill({ status: 404, contentType: 'application/json', body: '{}' });
    return route.fulfill({ status: 200, contentType: 'image/png', body: PIXEL });
  });
  return asked;
}

const card = (page, name) => page.locator('#plans button', { hasText: name });

test('package cards show the admin pictures, keep the framing and stay level', async ({ page }) => {
  const assertNoErrors = failOnPageErrors(page);
  await mockCore(
    page,
    handlers([
      plan('p1', 'Plan Alpha', picture('p1')),
      plan('p2', 'Plan Beta'), // no picture
      plan('p3', 'Plan Gamma', picture('p3', { fit: 'contain' })),
    ]),
  );
  const asked = await servePictures(page);
  await page.goto('/');

  // 1. a cover picture: decoded by the browser, framed on the admin's focus point, two renditions offered
  const alpha = card(page, 'Plan Alpha');
  await alpha.scrollIntoViewIfNeeded(); // pictures are lazy: nothing below the fold is fetched until it scrolls near
  const img = alpha.locator('img');
  await expect(img).toHaveCount(1);
  await expect.poll(() => img.evaluate((i) => i.complete && i.naturalWidth)).toBeGreaterThan(0);
  await expect(img).toHaveCSS('object-position', /20%.*80%/);
  await expect(img).toHaveCSS('object-fit', 'cover');
  await expect(img).toHaveAttribute('src', /\/api\/v1\/products\/p1\/image\/card\?v=vp1aaaaaaaaaaaaaa$/);
  await expect(img).toHaveAttribute('srcset', /image\/card\?v=\S+ 800w, \S+\/image\/full\?v=\S+ 1600w/);
  await expect(img).toHaveAttribute('loading', 'lazy');
  await expect(img).toHaveAttribute('alt', '');

  // 2. no picture: a quiet placeholder of the same size, never a broken-image icon
  const beta = card(page, 'Plan Beta');
  await expect(beta.getByTestId('plan-image-placeholder')).toBeVisible();
  await expect(beta.locator('img')).toHaveCount(0);

  // 3. "show the whole picture": the picture itself is contained, over one blurred copy of the same file
  const gamma = card(page, 'Plan Gamma');
  await expect(gamma.locator('img')).toHaveCount(2);
  await expect(gamma.locator('img[alt=""]:not([aria-hidden])')).toHaveCSS('object-fit', 'contain');
  await expect(gamma.locator('img[aria-hidden="true"]')).toHaveCSS('object-fit', 'cover');

  // 4. the grid does not jump: every card starts its text at the same height, with or without a picture
  const tops = await Promise.all(
    ['Plan Alpha', 'Plan Beta', 'Plan Gamma'].map((n) =>
      card(page, n)
        .getByText(n, { exact: true })
        .evaluate((el) => el.getBoundingClientRect().top),
    ),
  );
  expect(Math.max(...tops) - Math.min(...tops)).toBeLessThan(2);
  const heights = await Promise.all(['Plan Alpha', 'Plan Beta', 'Plan Gamma'].map((n) => card(page, n).boundingBox()));
  expect(Math.max(...heights.map((b) => b.height)) - Math.min(...heights.map((b) => b.height))).toBeLessThan(2);

  // 5. the browser asked for the versioned card URL, not an unversioned one
  expect(asked.some((u) => u.includes('/products/p1/image/card?v=vp1aaaaaaaaaaaaaa'))).toBe(true);
  assertNoErrors();
});

test('a picture whose file cannot be loaded falls back to the placeholder', async ({ page }) => {
  const assertNoErrors = failOnPageErrors(page);
  await mockCore(page, handlers([plan('p1', 'Plan Alpha', picture('p1')), plan('p3', 'Plan Gamma', picture('p3'))]));
  await servePictures(page, { broken: ['p3'] }); // a lost storage volume: the row exists, the file does not

  await page.goto('/');
  await card(page, 'Plan Alpha').scrollIntoViewIfNeeded();
  await expect.poll(() => card(page, 'Plan Alpha').locator('img').evaluate((i) => i.naturalWidth)).toBeGreaterThan(0);
  const gamma = card(page, 'Plan Gamma');
  await expect(gamma.getByTestId('plan-image-placeholder')).toBeVisible();
  await expect(gamma.locator('img')).toHaveCount(0);
  assertNoErrors();
});

test('with no pictures at all the store looks exactly as before: no placeholders, no image requests', async ({ page }) => {
  const assertNoErrors = failOnPageErrors(page);
  await mockCore(page, handlers([plan('p1', 'Plan Alpha'), plan('p2', 'Plan Beta')]));
  const asked = await servePictures(page);
  await page.goto('/');
  await expect(card(page, 'Plan Alpha')).toBeVisible();
  await expect(page.getByTestId('plan-image-placeholder')).toHaveCount(0);
  await expect(page.locator('#plans img')).toHaveCount(0);
  expect(asked).toEqual([]);
  assertNoErrors();
});

test('a picture URL that is not on this API is never rendered', async ({ page }) => {
  const assertNoErrors = failOnPageErrors(page);
  const evil = picture('p1', { url: 'javascript:alert(1)', full_url: 'data:text/html,x' });
  await mockCore(page, handlers([plan('p1', 'Plan Alpha', evil)]));
  await servePictures(page);
  await page.goto('/');
  await expect(card(page, 'Plan Alpha')).toBeVisible();
  await expect(page.locator('#plans img')).toHaveCount(0);
  assertNoErrors();
});
