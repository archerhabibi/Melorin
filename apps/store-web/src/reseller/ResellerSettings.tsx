import { useCallback, useEffect, useState } from 'react';
import PrimaryOnlyNotice from './PrimaryOnlyNotice.tsx';
import { J, card, btn, ghost, inp, useGet } from './ResellerData.tsx';
import type { Json, Rec } from '../types';

// the same keys, names and limits the core accepts (reseller/bot_texts.py) and the store bot offers
const BOT_TEXTS = [
  ['welcome', 'متن خوشامد', 1000],
  ['support', 'متن پشتیبانی', 500],
  ['rules', 'قوانین فروشگاه', 3000],
] as const;
const NO_TEXTS: Record<string, string> = { welcome: '', support: '', rules: '' };

export function Branding({
  coreFetch,
  base,
  storeId,
  notify,
}: {
  coreFetch?: Json;
  base?: Json;
  storeId?: Json;
  notify?: Json;
}) {
  const [b, setB] = useState({ title: '', primary_color: '#10233f', support_url: '' });
  const [texts, setTexts] = useState(NO_TEXTS);
  const [saved, setSaved] = useState(NO_TEXTS);
  // nothing may be saved over settings that have not been read: that would replace them with the empty form
  const [state, setState] = useState<'loading' | 'ready' | 'failed'>('loading');
  const load = useCallback(async () => {
    setState('loading');
    try {
      const r = await coreFetch(`/api/v1/stores/${storeId}`);
      if (!r.ok) return setState('failed');
      const s = await r.json();
      const current = { ...NO_TEXTS, ...(s.bot_messages || {}) };
      setB((x) => ({ ...x, ...(s.branding || {}) }));
      setTexts(current);
      setSaved(current);
      setState('ready');
    } catch {
      setState('failed');
    }
  }, [storeId, coreFetch]);
  useEffect(() => {
    void load();
  }, [load]);
  const save = async () => {
    const body: Rec = { branding: b };
    const changed = BOT_TEXTS.filter(([k]) => texts[k] !== saved[k]);
    if (changed.length) body.bot_messages = Object.fromEntries(changed.map(([k]) => [k, texts[k]]));
    const r = await coreFetch(`${base}/branding`, { method: 'PATCH', headers: J, body: JSON.stringify(body) });
    if (r.ok) setSaved(texts);
    notify(r.ok ? 'برندینگ ذخیره شد' : await errOf(r, 'ذخیره ناموفق بود'));
  };
  return (
    <div className={card}>
      <h4 className="font-extrabold">برندینگ فروشگاه</h4>
      <div className="mt-3 grid gap-3 md:grid-cols-3">
        <label className="text-xs font-bold">
          عنوان
          <input
            className={`${inp} mt-1`}
            value={b.title || ''}
            onChange={(e) => setB({ ...b, title: e.target.value })}
          />
        </label>
        <label className="text-xs font-bold">
          رنگ اصلی
          <input
            type="color"
            className={`${inp} mt-1 h-11`}
            value={b.primary_color || '#10233f'}
            onChange={(e) => setB({ ...b, primary_color: e.target.value })}
          />
        </label>
        <label className="text-xs font-bold">
          لینک پشتیبانی
          <input
            dir="ltr"
            className={`${inp} mt-1`}
            value={b.support_url || ''}
            onChange={(e) => setB({ ...b, support_url: e.target.value })}
          />
        </label>
      </div>
      <p className="mt-4 text-xs text-muted">متن‌های ربات فروشگاه؛ کادر خالی یعنی متن پیش‌فرض.</p>
      {BOT_TEXTS.map(([k, label, max]) => (
        <label key={k} className="mt-3 block text-xs font-bold">
          {label}
          <textarea
            rows={k === 'rules' ? 5 : 3}
            maxLength={max}
            disabled={state !== 'ready'}
            className={`${inp} mt-1`}
            value={texts[k]}
            onChange={(e) => setTexts({ ...texts, [k]: e.target.value })}
          />
        </label>
      ))}
      {state === 'failed' && (
        <div role="alert" className="mt-3 flex flex-wrap items-center gap-2 text-sm text-danger">
          دریافت تنظیمات فعلی ناموفق بود؛ تا بارگیری نشود چیزی ذخیره نمی‌شود.
          <button className={ghost} onClick={() => void load()}>
            تلاش دوباره
          </button>
        </div>
      )}
      <button disabled={state !== 'ready'} onClick={save} className={`${btn} mt-4`}>
        ذخیره
      </button>
    </div>
  );
}

export function PayConfig({
  coreFetch,
  base,
  notify,
  primary = true,
}: {
  coreFetch?: Json;
  base?: Json;
  notify?: Json;
  primary?: boolean;
}) {
  const [rows, reload] = useGet(coreFetch, `${base}/payment-config`);
  const cur = (rows || []).find((r: Json) => r.provider === 'manual_card');
  const [f, setF] = useState({ card_number: '', holder: '', bank: '', min_amount: '', max_amount: '', enabled: true });
  useEffect(() => {
    if (cur) setF((x) => ({ ...x, ...cur.public_config, enabled: cur.is_enabled }));
    // eslint-disable-next-line react-hooks/exhaustive-deps -- T-W08: reviewed, dependency list intentionally limited (adding the flagged value risks refetch loops); verify in a browser before changing
  }, [rows]);
  const save = async () => {
    const { enabled, ...pub } = f;
    ['min_amount', 'max_amount'].forEach((k) => {
      (pub as Rec)[k] = (pub as Rec)[k] === '' ? undefined : Number((pub as Rec)[k]);
    });
    const r = await coreFetch(`${base}/payment-config/manual_card`, {
      method: 'PUT',
      headers: J,
      body: JSON.stringify({ is_enabled: enabled, public_config: pub }),
    });
    notify(r.ok ? 'اطلاعات کارت ذخیره شد' : await errOf(r, 'ذخیره ناموفق بود'));
    r.ok && reload();
  };
  const zcur = (rows || []).find((r: Json) => r.provider === 'zarinpal');
  const [zp, setZp] = useState({ merchant_id: '', access_token: '', clear: false });
  useEffect(() => {
    if (zcur) setZp({ merchant_id: '', access_token: '', clear: false }); // write-only: the server never sends the stored value
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset the write-only fields whenever the server rows reload
  }, [rows]);
  const zpValid = (!!zp.merchant_id.trim() || !!zcur?.has_merchant_id) && !(zp.clear && zp.access_token.trim());
  const saveZp = async () => {
    const secret: Rec = {};
    if (zp.merchant_id.trim()) secret.merchant_id = zp.merchant_id.trim(); // blank keeps the stored one
    if (zp.access_token.trim()) secret.access_token = zp.access_token.trim();
    if (zp.clear) secret.clear_access_token = true;
    const r = await coreFetch(`${base}/payment-config/zarinpal`, {
      method: 'PUT',
      headers: J,
      body: JSON.stringify({ is_enabled: true, public_config: zcur?.public_config || {}, secret }),
    });
    notify(r.ok ? 'درگاه ذخیره شد' : await errOf(r, 'ذخیره ناموفق بود'));
    r.ok && reload();
  };
  const fld = (k: Json, l: Json, t?: Json) => (
    <label className="text-xs font-bold">
      {l}
      <input
        type={t || 'text'}
        dir="ltr"
        className={`${inp} mt-1`}
        value={(f as Rec)[k] ?? ''}
        onChange={(e) => setF({ ...f, [k]: e.target.value })}
      />
    </label>
  );
  return (
    <>
      {!primary && <PrimaryOnlyNotice />}
      <fieldset disabled={!primary} className="min-w-0">
        <div className="grid gap-4 md:grid-cols-2">
          <div className={card}>
            <h4 className="font-extrabold">کارت‌به‌کارت</h4>
            <div className="mt-3 grid gap-3">
              {fld('card_number', 'شماره کارت')}
              {fld('holder', 'صاحب کارت')}
              {fld('bank', 'بانک')}
              <div className="grid grid-cols-2 gap-3">
                {fld('min_amount', 'حداقل مبلغ', 'number')}
                {fld('max_amount', 'حداکثر مبلغ', 'number')}
              </div>
              <label className="flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={f.enabled}
                  onChange={(e) => setF({ ...f, enabled: e.target.checked })}
                />
                فعال
              </label>
            </div>
            <button onClick={save} className={`${btn} mt-4`}>
              ذخیره
            </button>
          </div>
          <div className={card}>
            <h4 className="font-extrabold">درگاه زرین‌پال</h4>
            <p className="mt-2 text-xs text-muted">
              وضعیت: {zcur?.has_merchant_id ? `Merchant ID ثبت شده (${zcur.merchant_id_hint})` : 'تنظیم نشده'} ·{' '}
              {zcur?.has_access_token ? 'استرداد خودکار فعال است' : 'بدون Access Token استرداد خودکار انجام نمی‌شود'}
            </p>
            <input
              dir="ltr"
              className={`${inp} mt-3`}
              placeholder={zcur?.has_merchant_id ? 'Merchant ID ذخیره شده؛ برای حفظ آن خالی بگذارید' : 'Merchant ID'}
              value={zp.merchant_id}
              onChange={(e) => setZp({ ...zp, merchant_id: e.target.value })}
            />
            <input
              dir="ltr"
              type="password"
              autoComplete="new-password"
              className={`${inp} mt-3`}
              placeholder={
                zcur?.has_access_token ? 'توکن ذخیره شده؛ برای حفظ آن خالی بگذارید' : 'Access Token (فقط برای استرداد)'
              }
              value={zp.access_token}
              onChange={(e) => setZp({ ...zp, access_token: e.target.value, clear: false })}
            />
            {zcur?.has_access_token && (
              <label className="mt-2 flex items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={zp.clear}
                  onChange={(e) => setZp({ ...zp, clear: e.target.checked, access_token: '' })}
                />
                حذف توکن ذخیره‌شده
              </label>
            )}
            <button disabled={!zpValid} onClick={saveZp} className={`${btn} mt-3`}>
              ذخیره
            </button>
          </div>
        </div>
      </fieldset>
    </>
  );
}

export async function errOf(r: Json, fallback: Json) {
  try {
    const d = await r.json();
    return (
      d?.error?.message ||
      (typeof d?.detail === 'string' ? d.detail : Array.isArray(d?.detail) ? 'اطلاعات واردشده معتبر نیست.' : '') ||
      fallback
    );
  } catch {
    return fallback;
  }
}
export const TOKEN_RE = /^\d{6,15}:[A-Za-z0-9_-]{30,64}$/;
