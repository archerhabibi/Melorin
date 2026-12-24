import { useCallback, useRef, useState } from 'react';
import type { components } from '@melorin/api-client';
import { errorMessage, typedClient } from '../../api/api.ts';

/** The fields of the panel form this feature reads. */
export type ScopeForm = {
  url: string;
  verifyTls: boolean;
  auth: string;
  token: string;
  user?: string;
  pass?: string;
  scope: string;
  groups: number[];
  tpl: string;
};
export type SavedPanel = { id: string; has_credentials?: boolean } | null;
export type Api = { base: string };

export type Preview = components['schemas']['TargetsPreviewOut'];
export type PreviewGroup = components['schemas']['PreviewGroup'];
export type PreviewRequest = components['schemas']['TargetsPreview'];

/**
 * What to send to POST /admin/panels/targets-preview for the form as it is now, or null while it is incomplete.
 * With `withCreds` false (editing, credential untouched) the server uses the stored credential of `panelId`.
 */
export function previewRequest(f: ScopeForm, withCreds: boolean, panel?: SavedPanel): PreviewRequest | null {
  const base_url = (f.url || '')
    .trim()
    .replace(/\/+$/, '');
  if (!/^https?:\/\/[^/\s]+/i.test(base_url)) return null;
  const common = { kind: 'pasarguard', base_url, verify_tls: !!f.verifyTls, ...(panel ? { panel_id: panel.id } : {}) };
  if (!withCreds) return panel?.has_credentials ? common : null;
  if (f.auth === 'token') return f.token.trim() ? { ...common, credentials: { api_key: f.token.trim() } } : null;
  return f.user?.trim() && f.pass ? { ...common, credentials: { username: f.user.trim(), password: f.pass } } : null;
}

type State = { loading: boolean; data: Preview | null; error: string; key: string };

/** One listing of the panel on demand (never per keystroke); `stale` once the connection fields differ from it. */
export function usePanelPreview(api: Api | undefined, request: PreviewRequest | null) {
  const [st, setSt] = useState<State>({ loading: false, data: null, error: '', key: '' });
  const latest = useRef(0);
  const key = request ? JSON.stringify(request) : '';
  const load = useCallback(async () => {
    if (!key) return;
    const turn = ++latest.current;
    setSt((x) => ({ ...x, loading: true, error: '' }));
    let next: Pick<State, 'data' | 'error'>;
    try {
      const res = await typedClient(api?.base ?? '').post('/api/v1/admin/panels/targets-preview', {
        body: JSON.parse(key) as PreviewRequest,
      });
      next = res.response.ok
        ? { data: res.data as Preview, error: '' }
        : { data: null, error: errorMessage(res.error, 'گروه‌ها از پنل خوانده نشد') };
    } catch {
      next = { data: null, error: 'ارتباط با سرور ملورین برقرار نشد' };
    }
    if (turn === latest.current) setSt({ loading: false, key, ...next });
  }, [api?.base, key]);
  return { ...st, ready: !!key, stale: !!st.key && st.key !== key, load };
}
