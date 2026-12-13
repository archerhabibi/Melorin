import { deflateSync } from 'node:zlib';

// Minimal Core API double. Unmocked /api/ calls answer 404 so a spec never silently depends on a real backend.
export async function mockCore(page, handlers = {}) {
  const seen = [];
  await page.route('**/api/v1/**', async (route) => {
    const url = new URL(route.request().url());
    const key = `${route.request().method()} ${url.pathname}`;
    seen.push(key);
    const h = handlers[key];
    if (h === undefined)
      return route.fulfill({ status: 404, contentType: 'application/json', body: '{"detail":"not mocked"}' });
    // A handler is a function, an explicit `{ status, body }` response, or a bare JSON body (answered with 200).
    const spec = typeof h === 'function' ? h(route.request()) : h;
    const explicit = spec !== null && typeof spec === 'object' && !Array.isArray(spec) && typeof spec.status === 'number';
    const { status = 200, body = {} } = explicit ? spec : { body: spec };
    return route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
  });
  return seen;
}

/** Fail the test on uncaught page errors (a white screen is the most common frontend regression). */
export function failOnPageErrors(page) {
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  return () => {
    if (errors.length) throw new Error(`Uncaught page errors:\n${errors.join('\n')}`);
  };
}

const CRC_TABLE = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    t[n] = c >>> 0;
  }
  return t;
})();
const crc32 = (buf) => {
  let c = 0xffffffff;
  for (const b of buf) c = CRC_TABLE[(c ^ b) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
};

/** A real, decodable single-colour PNG of the given size (no image dependency: the browser decodes it for real). */
export function makePng(width, height, [r, g, b] = [200, 40, 40]) {
  const chunk = (type, data) => {
    const body = Buffer.concat([Buffer.from(type), data]);
    const out = Buffer.alloc(12 + data.length);
    out.writeUInt32BE(data.length, 0);
    body.copy(out, 4);
    out.writeUInt32BE(crc32(body), 8 + data.length);
    return out;
  };
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(width, 0);
  ihdr.writeUInt32BE(height, 4);
  ihdr[8] = 8; // bit depth
  ihdr[9] = 2; // truecolour
  const row = Buffer.alloc(1 + width * 3); // filter byte 0 + pixels
  for (let x = 0; x < width; x++) row.set([r, g, b], 1 + x * 3);
  const raw = Buffer.concat(Array.from({ length: height }, () => row));
  const signature = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  return Buffer.concat([signature, chunk('IHDR', ihdr), chunk('IDAT', deflateSync(raw)), chunk('IEND', Buffer.alloc(0))]);
}
