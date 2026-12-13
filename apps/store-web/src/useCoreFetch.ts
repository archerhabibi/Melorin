// Authenticated fetch against Core with one silent token refresh on 401 (split out of App.jsx, T-R11).
import { useCallback, useRef } from 'react';
import { setTokens } from './auth.ts';
import type { Json, Rec } from './types';

// ONE refresh at a time. Several requests that fail with 401 together (a page loads many things at once after the access token
// expired) must share a single refresh: every refresh rotates the token, so a second one with the same cookie is a "reused token",
// which the server treats as theft and answers by ending the whole login (audit R-03 note; admin-web already does the same).
let refreshing: Promise<Json | null> | null = null;
function refreshPair(base: Json): Promise<Json | null> {
  if (!refreshing) {
    refreshing = fetch(`${base}/api/v1/auth/refresh`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    })
      .then((rr) => (rr.ok ? rr.json() : null))
      .catch(() => null)
      .finally(() => {
        refreshing = null;
      });
  }
  return refreshing;
}

// Stable identity (so effects can depend on it); the token is read from a ref at call time, so callers never send a stale one.
export function useCoreFetch(base: Json, accessToken: Json, setAccessToken: Json) {
  // Stable identity (so effects can list it as a dependency without re-running every render); the token is
  // read from a ref at call time, which also means callers never send a stale token.
  const accessTokenRef = useRef(accessToken);
  accessTokenRef.current = accessToken;
  const coreFetch = useCallback(
    async (path: Json, options = {}) => {
      let token = accessTokenRef.current;
      let response = await fetch(`${base}${path}`, {
        ...options,
        credentials: 'include',
        headers: { ...((options as Rec).headers || {}), ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      });
      if (response.status === 401) {
        const pair = await refreshPair(base);
        if (pair) {
          setTokens(pair);
          setAccessToken(pair.access_token);
          response = await fetch(`${base}${path}`, {
            ...options,
            headers: { ...((options as Rec).headers || {}), Authorization: `Bearer ${pair.access_token}` },
          });
        }
      }
      return response;
    },
    [base, setAccessToken],
  );
  return coreFetch;
}
