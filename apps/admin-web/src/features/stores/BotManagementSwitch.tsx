import { useCallback, useEffect, useState } from 'react';
import { ErrorBar, Toggle, errText } from '../../shared/kit.tsx';
import { CallFn, Toast } from '../../shared/types.ts';

const KEY = 'reseller.bot_management_enabled';

// The platform switch for «🏪 مدیریت فروشگاه» in reseller bots. Core enforces it; only the owner admin role may read or change it.
export default function BotManagementSwitch({ call, toast }: { call: CallFn; toast: Toast }) {
  const [state, setState] = useState<boolean | 'loading' | 'forbidden' | 'failed'>('loading');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setState('loading');
    try {
      const r = await call('/api/v1/admin/settings');
      if (r.status === 403) return setState('forbidden');
      if (!r.ok) return setState('failed');
      setState((await r.json())[KEY] === true);
    } catch {
      setState('failed');
    }
  }, [call]);
  useEffect(() => {
    void load();
  }, [load]);

  const change = async (on: boolean) => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      const r = await call(`/api/v1/admin/settings/${KEY}`, { method: 'PUT', body: JSON.stringify({ value: on }) });
      if (!r.ok) return setError(await errText(r, 'ذخیره ناموفق بود'));
      setState(on);
      toast(on ? 'مدیریت فروشگاه در ربات نمایندگان روشن شد' : 'مدیریت فروشگاه در ربات نمایندگان خاموش شد');
    } catch {
      setError('ارتباط با سرور برقرار نشد');
    } finally {
      setBusy(false);
    }
  };

  if (state === 'loading' || state === 'forbidden') return null;
  if (state === 'failed')
    return <ErrorBar onRetry={load}>وضعیت «مدیریت فروشگاه» در ربات نمایندگان خوانده نشد</ErrorBar>;
  return (
    <section className="card space-y-2 p-4">
      <Toggle
        checked={state}
        onChange={change}
        label="«🏪 مدیریت فروشگاه» در ربات نمایندگان"
        hint="برای همهٔ نمایندگان؛ پیش‌فرض خاموش. خاموش: دکمه دیده نمی‌شود و دستورهای مدیریت ربات هم رد می‌شوند؛ نماینده از «پنل نماینده» در وب‌سایت فروشگاه اصلی کار می‌کند."
      />
      {error && <ErrorBar>{error}</ErrorBar>}
    </section>
  );
}
