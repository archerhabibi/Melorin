import { renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useCoreFetch } from '../src/useCoreFetch.ts';

const json = (body, status = 200) => new Response(JSON.stringify(body), { status });
const isRefresh = (url) => String(url).endsWith('/api/v1/auth/refresh');
const bearer = (init) => init?.headers?.Authorization;

afterEach(() => vi.unstubAllGlobals());

describe('useCoreFetch: one silent refresh at a time', () => {
  it('several requests that fail with 401 together share ONE refresh (a second one would look like token theft)', async () => {
    let refreshes = 0;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url, init) => {
        if (isRefresh(url)) {
          refreshes += 1;
          await new Promise((resolve) => setTimeout(resolve, 20));
          return json({ access_token: 'new', refresh_token: 'r2' });
        }
        return json({}, bearer(init) === 'Bearer new' ? 200 : 401);
      }),
    );
    const setAccessToken = vi.fn();
    const { result } = renderHook(() => useCoreFetch('http://core', 'old', setAccessToken));
    const answers = await Promise.all([result.current('/a'), result.current('/b'), result.current('/c')]);
    expect(answers.map((r) => r.status)).toEqual([200, 200, 200]);
    expect(refreshes).toBe(1);
    expect(setAccessToken).toHaveBeenCalledWith('new');
  });

  it('refreshes again for a later 401 (the shared refresh is not kept forever)', async () => {
    let refreshes = 0;
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url, init) => {
        if (isRefresh(url)) {
          refreshes += 1;
          return json({ access_token: `t${refreshes}` });
        }
        return json({}, String(bearer(init)).startsWith('Bearer t') ? 200 : 401);
      }),
    );
    const { result } = renderHook(() => useCoreFetch('http://core', 'old', vi.fn()));
    expect((await result.current('/a')).status).toBe(200);
    expect(refreshes).toBe(1);
    expect((await result.current('/b')).status).toBe(200); // still carries the OLD token from the hook's point of view
    expect(refreshes).toBe(2);
  });

  it('hands the 401 back when the refresh is refused (the login has ended)', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url) => (isRefresh(url) ? json({}, 401) : json({}, 401))),
    );
    const setAccessToken = vi.fn();
    const { result } = renderHook(() => useCoreFetch('http://core', 'old', setAccessToken));
    const answers = await Promise.all([result.current('/a'), result.current('/b')]);
    expect(answers.map((r) => r.status)).toEqual([401, 401]);
    expect(setAccessToken).not.toHaveBeenCalled();
  });
});
