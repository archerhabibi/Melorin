// «درگاه‌ها» — where the main store receives money. Every destination is editable: the tab loads them, saves a change with PATCH
// (PUT the first time a destination is configured) and flips the on/off switch on its own. Secrets are write-only on the server,
// so nothing secret is ever held here: the forms only know whether a merchant id / token is stored.
import { useCallback, useEffect, useState } from 'react';
import type { RequestBody } from '@melorin/api-client';
import { errorMessage } from '../../api/api.ts';
import type { typedClient } from '../../api/api.ts';
import GatewayCards from './GatewayCards.tsx';
import type { Destination, FieldErrors, SaveInput, SaveOutcome } from './GatewayCards.tsx';
import type { Toast } from '../../shared/types.ts';

type Client = ReturnType<typeof typedClient>;
const PATH = '/api/v1/admin/payment-destinations/{provider}' as const;
type PutBody = RequestBody<typeof PATH, 'put'>;
type PatchBody = RequestBody<typeof PATH, 'patch'>;

/** `error.details.fields` of the API's 422 PAYMENT_CONFIG_INVALID: field name -> message. */
function fieldErrorsOf(error: unknown): FieldErrors {
  const fields = (error as { error?: { details?: { fields?: unknown } } } | undefined)?.error?.details?.fields;
  if (!fields || typeof fields !== 'object') return {};
  return Object.fromEntries(Object.entries(fields).filter(([, v]) => typeof v === 'string')) as FieldErrors;
}

const sortOf = (d: Destination) => {
  const n = d.public_config?.sort_order;
  return typeof n === 'number' ? n : 0;
};
/** Keep the server's display order (sort_order, then provider) after a local change. */
const upsert = (rows: Destination[], next: Destination) =>
  [...rows.filter((r) => r.provider !== next.provider), next].sort(
    (a, b) => sortOf(a) - sortOf(b) || a.provider.localeCompare(b.provider),
  );

export default function GatewaysTab({ client, toast }: { client: Client; toast: Toast }) {
  const [rows, setRows] = useState<Destination[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [rev, setRev] = useState<Record<string, number>>({});

  const load = useCallback(async () => {
    try {
      const r = await client.get('/api/v1/admin/payment-destinations');
      if (!r.response.ok) throw new Error(String(r.response.status));
      setRows((r.data as Destination[] | undefined) ?? []);
      setFailed(false);
    } catch {
      // never show empty forms after a failed load: saving one would replace a destination the admin cannot see
      setFailed(true);
    }
  }, [client]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- fetch on mount; the setters run after the awaited response
    void load();
  }, [load]);

  const save = async (provider: string, input: SaveInput): Promise<SaveOutcome> => {
    const exists = !!rows?.some((r) => r.provider === provider);
    const params = { path: { provider } };
    setBusy(provider);
    try {
      // the OpenAPI schema renders free-form objects as Record<string, never>; the server validates the real shape
      const res = exists
        ? await client.patch(PATH, { params, body: input as unknown as PatchBody })
        : await client.put(PATH, { params, body: { is_enabled: true, ...input } as unknown as PutBody });
      if (res.response.ok && res.data) {
        setRows((cur) => upsert(cur ?? [], res.data as Destination));
        setRev((cur) => ({ ...cur, [provider]: (cur[provider] ?? 0) + 1 }));
        toast('تنظیمات ذخیره شد');
        return { ok: true };
      }
      toast(errorMessage(res.error, 'ذخیره تنظیمات ناموفق بود'));
      return { ok: false, fields: fieldErrorsOf(res.error) };
    } catch {
      toast('ارتباط با سرور برقرار نشد');
      return { ok: false, fields: {} };
    } finally {
      setBusy(null);
    }
  };

  const toggle = async (provider: string, enabled: boolean) => {
    setBusy(provider);
    try {
      const res = await client.patch(PATH, {
        params: { path: { provider } },
        body: { is_enabled: enabled } as PatchBody,
      });
      if (res.response.ok && res.data) {
        setRows((cur) => upsert(cur ?? [], res.data as Destination));
        toast(enabled ? 'روش پرداخت فعال شد' : 'روش پرداخت غیرفعال شد');
      } else toast(errorMessage(res.error, 'تغییر وضعیت ناموفق بود'));
    } catch {
      toast('ارتباط با سرور برقرار نشد');
    } finally {
      setBusy(null);
    }
  };

  if (failed)
    return (
      <div className="card flex flex-wrap items-center justify-between gap-3 p-4" role="alert">
        <span className="text-sm">
          بارگذاری روش‌های دریافت ناموفق بود؛ برای جلوگیری از بازنویسی تنظیمات، فرم‌ها نمایش داده نمی‌شوند.
        </span>
        <button className="btn" onClick={() => void load()}>
          تلاش دوباره
        </button>
      </div>
    );
  if (!rows) return <div className="card skel h-48" />;
  return <GatewayCards rows={rows} rev={rev} busy={busy} onSave={save} onToggle={toggle} />;
}
