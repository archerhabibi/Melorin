import type { ChangeEvent, ReactNode } from 'react';
// GoogleLoginSettings.tsx — Admin > Settings > "ورود با گوگل"
// Collects the Google OAuth Client ID + switches and stores them on the server. A Client ID is public by design; the one-tap button
// needs nothing else. The bot's account button opens Google's "Choose an account" page by REDIRECT, which also needs the Client
// Secret (stored encrypted, write-only, never shown again) and the Redirect URIs registered in Google Cloud Console.

import { useEffect, useMemo, useState } from 'react';
import { settled, typedClient } from '../../api/api.ts';
import { PasswordInput } from '../../shared/ui.tsx';
import { Check, ChevronDown, Copy, ExternalLink, ShieldCheck } from 'lucide-react';
import type { Json, Toast } from '../../shared/types.ts';

const CLIENT_ID_RE = /^[0-9]{6,}-[A-Za-z0-9_-]+\.apps\.googleusercontent\.com$/;

export const Field = ({
  label,
  hint,
  error,
  children,
}: {
  label?: Json;
  hint?: Json;
  error?: Json;
  children?: ReactNode;
}) => (
  <label className="block text-xs font-bold text-[var(--mu)]">
    {label}
    <div className="mt-1">{children}</div>
    {error ? (
      <span className="mt-1 block font-normal text-[var(--bd)]">{error}</span>
    ) : hint ? (
      <span className="mt-1 block font-normal">{hint}</span>
    ) : null}
  </label>
);

export const Switch = ({ on, set, label, hint }: { on?: Json; set?: Json; label?: Json; hint?: Json }) => (
  <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-[var(--ln)] p-3">
    <input type="checkbox" className="mt-1" checked={on} onChange={(e) => set(e.target.checked)} />
    <span>
      <span className="block text-sm font-bold">{label}</span>
      {hint && <span className="mt-0.5 block text-xs text-[var(--mu)]">{hint}</span>}
    </span>
  </label>
);

export function CopyBox({ text }: { text?: Json }) {
  const [done, setDone] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setDone(true);
      setTimeout(() => setDone(false), 1500);
    } catch {
      /* clipboard blocked: user can select the text */
    }
  };
  return (
    <div className="flex items-center gap-2 rounded-lg border border-[var(--ln)] bg-[var(--bg)] px-3 py-2">
      <code dir="ltr" className="flex-1 select-all break-all text-xs">
        {text}
      </code>
      <button type="button" className="btn btn-g !px-2 !py-1" onClick={copy} aria-label="کپی">
        {done ? <Check size={14} /> : <Copy size={14} />}
      </button>
    </div>
  );
}

export const Step = ({ n, title, children }: { n?: Json; title?: Json; children?: ReactNode }) => (
  <li className="flex gap-3">
    <span className="grid h-6 w-6 shrink-0 place-items-center rounded-full bg-[var(--btn)] text-xs font-extrabold text-[var(--btntx)]">
      {n}
    </span>
    <div className="min-w-0 flex-1 space-y-1.5">
      <div className="font-bold">{title}</div>
      <div className="space-y-1.5 text-xs leading-7 text-[var(--mu)]">{children}</div>
    </div>
  </li>
);

function Guide({ origins }: { origins?: Json }) {
  return (
    <details className="group rounded-xl border border-[var(--ln)]">
      <summary className="flex cursor-pointer list-none items-center justify-between gap-2 p-4 text-sm font-bold">
        <span>راهنمای کامل اتصال به گوگل (گام‌به‌گام)</span>
        <ChevronDown size={16} className="transition group-open:rotate-180" />
      </summary>
      <div className="space-y-5 border-t border-[var(--ln)] p-4 text-sm">
        <p className="text-xs leading-7 text-[var(--mu)]">
          دو روش ورود با یک Client ID کار می‌کنند: دکمه‌ی <b>Google Identity Services (توکن ID)</b> که فقط به{' '}
          <b>Client ID</b> نیاز دارد، و <b>صفحه‌ی «انتخاب حساب» گوگل</b> (دکمه‌ی «🌐 حساب من در سایت» در ربات تلگرام) که
          علاوه بر آن <b>Client Secret</b> و <b>Authorized redirect URIs</b> می‌خواهد. Client Secret رمزنگاری‌شده ذخیره
          می‌شود و دوباره نمایش داده نمی‌شود.
        </p>
        <ol className="space-y-5">
          <Step n="۱" title="ساخت پروژه در Google Cloud">
            <p>
              وارد{' '}
              <a
                className="inline-flex items-center gap-1 text-[var(--ac)] underline"
                href="https://console.cloud.google.com/projectcreate"
                target="_blank"
                rel="noreferrer noopener"
              >
                console.cloud.google.com <ExternalLink size={11} />
              </a>{' '}
              شوید (با حساب گوگلِ مالک کسب‌وکار، نه حساب شخصی موقت)، یک پروژه‌ی جدید بسازید و نام دلخواه (مثلاً Melorin)
              بدهید.
            </p>
          </Step>
          <Step n="۲" title="تنظیم صفحه‌ی رضایت (Google Auth Platform ← Branding / OAuth consent screen)">
            <p>
              نوع کاربر را <b>External</b> بگذارید. نام برنامه، ایمیل پشتیبانی و ایمیل تماس توسعه‌دهنده را وارد کنید.
              اگر دامنه‌ی فروشگاه دارید، آن را در <b>Authorized domains</b> اضافه کنید.
            </p>
            <p>
              دسترسی‌ها (Scopes) را <b>تغییر ندهید</b>: فقط <code dir="ltr">openid</code>، <code dir="ltr">email</code>{' '}
              و <code dir="ltr">profile</code> کافی است و نیاز به بازبینی گوگل ندارد.
            </p>
            <p className="rounded-lg bg-[var(--bg)] p-2">
              <b>مهم:</b> وضعیت انتشار (Publishing status) را از <b>Testing</b> به <b>In production</b> ببرید. در حالت
              Testing فقط «Test users» (حداکثر ۱۰۰ نفر) می‌توانند وارد شوند و مشتریان عادی خطای «access blocked»
              می‌گیرند.
            </p>
          </Step>
          <Step n="۳" title="ساخت OAuth Client ID">
            <p>
              از بخش <b>Clients</b> (یا APIs &amp; Services ← Credentials) گزینه‌ی{' '}
              <b>Create client / Create credentials ← OAuth client ID</b> را بزنید و{' '}
              <b>Application type = Web application</b> را انتخاب کنید.
            </p>
            <p>
              در <b>Authorized JavaScript origins</b> همه‌ی آدرس‌های زیر را اضافه کنید (هر کدام یک ردیف جدا). مبدأ فقط
              شامل <code dir="ltr">https://دامنه[:پورت]</code> است؛ بدون مسیر و بدون «/» پایانی. به‌جز{' '}
              <code dir="ltr">localhost</code>، آدرس باید HTTPS باشد:
            </p>
            <div className="space-y-1.5">
              {origins.map((o: Json) => (
                <CopyBox key={o} text={o} />
              ))}
            </div>
            <p>
              در <b>Authorized redirect URIs</b> همه‌ی آدرس‌های «Redirect URI» که در همین صفحه نمایش داده می‌شوند را
              اضافه کنید (به ازای هر دامنه‌ی فروشگاه، از جمله دامنه‌ی هر نماینده، یک ردیف). گوگل فقط به آدرسی برمی‌گردد
              که دقیقاً ثبت شده باشد.
            </p>
            <p>تغییرات گوگل ممکن است از چند دقیقه تا چند ساعت طول بکشد تا اعمال شود.</p>
          </Step>
          <Step n="۴" title="کپی Client ID و Client Secret">
            <p>
              بعد از ساخت، مقدار <b>Client ID</b> را کپی کنید. شکل آن این است:{' '}
              <code dir="ltr">123456789012-abc123def456.apps.googleusercontent.com</code>
            </p>
            <p>
              <b>Client Secret</b> (شروع‌شده با <code dir="ltr">GOCSPX-</code>) را هم از همان صفحه کپی کنید؛ برای صفحه‌ی
              «انتخاب حساب» لازم است. بدون آن، دکمه‌ی ربات به همان ورود مستقیم قبلی برمی‌گردد.
            </p>
          </Step>
          <Step n="۵" title="ثبت در ملورین">
            <p>
              Client ID و Client Secret را در فیلدهای بالا بچسبانید، سوئیچ «فعال‌سازی» را روشن و <b>ذخیره</b> کنید. سپس{' '}
              <b>تست اتصال</b> را بزنید تا مطمئن شوید سرور به گوگل دسترسی خروجی دارد. دکمه‌ی «ورود با گوگل» بدون نیاز به
              build مجدد در فروشگاه و پنل ظاهر می‌شود.
            </p>
          </Step>
          <Step n="۶" title="آزمایش ورود">
            <p>
              <b>مشتریان:</b> در فروشگاه، از پنجره‌ی ورود روی «ورود با گوگل» بزنید. حساب جدید خودکار ساخته می‌شود؛ اگر
              ایمیل تأییدشده‌ی گوگل با ایمیلِ یک حساب موجود یکی باشد، به همان حساب وصل می‌شود.
            </p>
            <p>
              <b>ادمین:</b> فقط وقتی کار می‌کند که ایمیل حساب گوگل <b>دقیقاً برابر ایمیل ادمین</b> باشد و TOTP فعال باشد.
              ابتدا کد TOTP را در صفحه‌ی ورود پنل وارد کنید (تا آن موقع دکمه‌ی گوگل غیرفعال است)، بعد روی «ورود با گوگل»
              بزنید. ورود ادمین با گوگل هرگز TOTP را دور نمی‌زند.
            </p>
          </Step>
        </ol>
        <div className="rounded-xl border border-[var(--ln)] p-3">
          <div className="mb-2 flex items-center gap-2 font-bold">
            <ShieldCheck size={16} />
            عیب‌یابی خطاهای رایج
          </div>
          <ul className="list-disc space-y-1.5 pr-5 text-xs leading-7 text-[var(--mu)]">
            <li>
              <code dir="ltr">origin_mismatch</code> / <code dir="ltr">idpiframe_initialization_failed</code>: آدرس
              سایتی که در آن هستید دقیقاً در Authorized JavaScript origins نیست (http/https، www، پورت را بررسی کنید).
            </li>
            <li>
              <code dir="ltr">Error 403: access_denied</code> یا «access blocked»: برنامه هنوز در حالت Testing است یا
              کاربر در Test users نیست.
            </li>
            <li>
              <code dir="ltr">invalid_client</code> / «The OAuth client was not found»: Client ID اشتباه کپی شده یا حذف
              شده است. اگر صفحه‌ی «انتخاب حساب» باز می‌شود ولی بعد از انتخاب حساب خطا می‌گیرید، Client Secret اشتباه یا
              تعویض‌شده است؛ مقدار جدید را ذخیره کنید.
            </li>
            <li>
              <code dir="ltr">redirect_uri_mismatch</code>: آدرس «Redirect URI» همان دامنه‌ای که مشتری در آن است در
              Authorized redirect URIs ثبت نشده است (دامنه‌ی نماینده را فراموش نکنید).
            </li>
            <li>
              <code dir="ltr">disallowed_useragent</code>: لینک داخل مرورگر داخلی یک برنامه (مثل تلگرام) باز شده است؛ از
              منوی ⋮ گزینه‌ی «باز کردن در مرورگر» را بزنید. گوگل ورود در مرورگرهای داخلی برنامه‌ها را مسدود می‌کند.
            </li>
            <li>
              دکمه نمایش داده نمی‌شود: ورود گوگل غیرفعال است، Client ID خالی است، یا ورودِ همان بخش (ادمین/مشتری) در بالا
              خاموش است. مسدودکننده‌ی تبلیغ یا CSP هم می‌تواند اسکریپت{' '}
              <code dir="ltr">accounts.google.com/gsi/client</code> را ببندد.
            </li>
            <li>
              «توکن Google نامعتبر است» هنگام ورود: Client ID ذخیره‌شده با Client ID پروژه‌ای که توکن را صادر کرده یکی
              نیست، یا ساعت سرور درست نیست.
            </li>
            <li>
              تست اتصال ناموفق: سرور API باید بتواند به <code dir="ltr">www.googleapis.com</code> (کلیدهای عمومی گوگل
              برای راستی‌آزمایی توکن) روی پورت ۴۴۳ وصل شود (فایروال، DNS یا پروکسی خروجی را بررسی کنید).
            </li>
            <li>«نشست ورود منقضی شد»: صفحه بیش از ۱۰ دقیقه باز بوده یا کوکی‌ها مسدودند؛ دوباره روی دکمه بزنید.</li>
            <li>
              پنجره‌ی گوگل باز می‌شود ولی ورود کامل نمی‌شود: پروکسی جلوی سایت نباید هدر{' '}
              <code dir="ltr">Cross-Origin-Opener-Policy: same-origin</code> بفرستد (مقدار درست:{' '}
              <code dir="ltr">same-origin-allow-popups</code>).
            </li>
          </ul>
        </div>
      </div>
    </details>
  );
}

export default function GoogleLoginSettings({ api, toast }: { api?: Json; toast: Toast }) {
  const [cfg, setCfg] = useState<Json>(null);
  const [busy, setBusy] = useState('');
  const [testResult, setTestResult] = useState<Json>(null);
  const [secret, setSecret] = useState('');
  const [clearSecret, setClearSecret] = useState(false);

  const load = () =>
    typedClient(api.base)
      .get('/api/v1/admin/integrations')
      .then(({ response: r, data }) => (r.ok ? (data as Json) : Promise.reject()))
      .then((d) => {
        setCfg(d.google);
        setSecret('');
        setClearSecret(false);
      })
      .catch(() => toast('دریافت تنظیمات گوگل ناموفق بود'));
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- T-W08: reviewed, dependency list intentionally limited (adding the flagged value risks refetch loops); verify in a browser before changing
  }, []);

  const origins = useMemo(() => {
    const here = window.location.origin;
    return [...new Set([here, ...(cfg?.suggested_origins || [])])];
  }, [cfg]);

  if (!cfg) return null;

  const id = (cfg.client_id || '').trim();
  const idError =
    id && !CLIENT_ID_RE.test(id) ? 'فرمت Client ID درست نیست (باید به .apps.googleusercontent.com ختم شود).' : '';
  const set = (k: Json) => (v: Json) => {
    setCfg({ ...cfg, [k]: v });
    setTestResult(null);
  };
  const canSave = !idError && (!cfg.enabled || (id && (cfg.admin_login || cfg.store_login)));
  const hasSecret = (cfg.client_secret_set && !clearSecret) || !!secret.trim();
  // The redirect flow (the bot's account button) is usable only with a Client ID, a Client Secret and both switches on.
  const redirectOn = !!(cfg.enabled && id && cfg.store_login && cfg.redirect_login && hasSecret);

  const save = async () => {
    setBusy('save');
    const { r, d } = settled(
      await typedClient(api.base).put('/api/v1/admin/integrations/google', {
        body: {
          enabled: cfg.enabled,
          client_id: id,
          admin_login: cfg.admin_login,
          store_login: cfg.store_login,
          redirect_login: cfg.redirect_login,
          client_secret: secret.trim() ? secret.trim() : clearSecret ? '' : null,
        },
      }),
    );
    setBusy('');
    if (!r.ok) return toast(d?.error?.message || d?.detail?.message || 'ذخیره ناموفق بود');
    toast('تنظیمات ورود با گوگل ذخیره شد');
    load();
  };
  const test = async () => {
    setBusy('test');
    const { r, d } = settled(await typedClient(api.base).post('/api/v1/admin/integrations/google/test', { body: {} }));
    setBusy('');
    setTestResult(r.ok ? d : { ok: false, error: d?.error?.message || 'تست انجام نشد' });
  };

  const sourceLabel =
    cfg.source === 'panel'
      ? 'ذخیره‌شده در پنل'
      : cfg.source === 'env'
        ? 'از متغیر محیطی سرور (هنوز در پنل ذخیره نشده)'
        : 'تنظیم نشده';
  return (
    <section className="card space-y-5 p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-extrabold">
          ورود با گوگل <span className="text-xs font-normal text-[var(--mu)]">(اختیاری)</span>
        </h3>
        <span className={`badge ${cfg.enabled && id ? 'b-ok' : 'b-mu'}`}>{cfg.enabled && id ? 'فعال' : 'غیرفعال'}</span>
      </div>
      <p className="text-xs leading-7 text-[var(--mu)]">
        منبع تنظیم فعلی: {sourceLabel}. تغییرات بلافاصله و بدون build مجدد در فروشگاه و صفحه‌ی ورود پنل اعمال می‌شود.
      </p>

      <div className="grid gap-3 md:grid-cols-2">
        <Switch
          on={cfg.enabled}
          set={set('enabled')}
          label="فعال‌سازی ورود با گوگل"
          hint="کلید اصلی؛ با خاموش بودن، دکمه‌ی گوگل هیچ‌جا نمایش داده نمی‌شود."
        />
        <Switch
          on={cfg.store_login}
          set={set('store_login')}
          label="ورود مشتریان (فروشگاه)"
          hint="دکمه‌ی گوگل در پنجره‌ی ورود فروشگاه."
        />
        <Switch
          on={cfg.admin_login}
          set={set('admin_login')}
          label="ورود ادمین (همین پنل)"
          hint="همچنان نیازمند TOTP است."
        />
        <Switch
          on={cfg.redirect_login}
          set={set('redirect_login')}
          label="صفحه‌ی «انتخاب حساب» گوگل (دکمه‌ی ربات)"
          hint="«🌐 حساب من در سایت» در ربات، مرورگر را مستقیم به گوگل می‌برد. نیازمند Client Secret و Redirect URI."
        />
      </div>

      <Field
        label="Google OAuth Client ID"
        error={idError}
        hint="از Google Cloud Console ← Credentials. نوع Client باید Web application باشد."
      >
        <input
          dir="ltr"
          spellCheck={false}
          autoComplete="off"
          className="inp font-mono text-xs"
          value={cfg.client_id}
          onChange={(e) => set('client_id')(e.target.value)}
          placeholder="123456789012-abc123def456.apps.googleusercontent.com"
        />
      </Field>

      <Field
        label="Google OAuth Client Secret"
        hint={
          cfg.client_secret_set && !clearSecret
            ? 'یک Secret ذخیره شده است و نمایش داده نمی‌شود. برای تغییر، مقدار جدید را وارد کنید.'
            : 'فقط برای صفحه‌ی «انتخاب حساب» لازم است. از همان صفحه‌ی Client در Google Cloud کپی کنید؛ رمزنگاری‌شده ذخیره می‌شود.'
        }
      >
        <PasswordInput
          spellCheck={false}
          autoComplete="new-password"
          className="inp font-mono text-xs"
          value={secret}
          onChange={(e: ChangeEvent<HTMLInputElement>) => {
            setSecret(e.target.value);
            setClearSecret(false);
            setTestResult(null);
          }}
          placeholder={cfg.client_secret_set && !clearSecret ? '••••••••••••• (ذخیره‌شده)' : 'GOCSPX-…'}
        />
        {cfg.client_secret_set && (
          <label className="mt-2 flex cursor-pointer items-center gap-2 text-xs font-normal">
            <input
              type="checkbox"
              checked={clearSecret}
              onChange={(e) => {
                setClearSecret(e.target.checked);
                if (e.target.checked) setSecret('');
              }}
            />
            حذف Secret ذخیره‌شده
          </label>
        )}
      </Field>
      <p
        data-testid="google-redirect-status"
        className={`rounded-xl border p-3 text-xs leading-7 ${redirectOn ? 'border-[var(--ok)] text-[var(--ok)]' : 'border-[var(--ln)] text-[var(--mu)]'}`}
      >
        {redirectOn
          ? 'صفحه‌ی «انتخاب حساب» گوگل برای دکمه‌ی ربات فعال است (پس از ذخیره).'
          : 'صفحه‌ی «انتخاب حساب» غیرفعال است؛ دکمه‌ی «حساب من در سایت» در ربات فعلاً با ورود مستقیم قبلی سایت را باز می‌کند. برای فعال‌شدن: Client ID + Client Secret + روشن‌بودن «ورود مشتریان» و «صفحه‌ی انتخاب حساب».'}
      </p>

      <div className="space-y-2">
        <div className="text-xs font-bold text-[var(--mu)]">Authorized JavaScript origins که باید در گوگل ثبت شوند</div>
        <div className="grid gap-1.5 md:grid-cols-2">
          {origins.map((o) => (
            <CopyBox key={o} text={o} />
          ))}
        </div>
        <p className="text-xs text-[var(--mu)]">
          اولین مورد، آدرسی است که همین پنل از آن باز شده است. اگر فروشگاه یا پنل دامنه‌ی دیگری هم دارند، همان‌ها را نیز
          اضافه کنید.
        </p>
      </div>

      <div className="space-y-2">
        <div className="text-xs font-bold text-[var(--mu)]">
          Authorized redirect URIs که باید در گوگل ثبت شوند (هر دامنه‌ی فروشگاه یک ردیف)
        </div>
        <div className="grid gap-1.5 md:grid-cols-2">
          {(cfg.redirect_uris || []).map((u: string) => (
            <CopyBox key={u} text={u} />
          ))}
        </div>
        <p className="text-xs text-[var(--mu)]">
          گوگل فقط به آدرسی برمی‌گردد که دقیقاً ثبت شده باشد؛ هر دامنه‌ی جدید نماینده باید اینجا هم اضافه شود.
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <button disabled={busy === 'save' || !canSave} className="btn" onClick={save}>
          {busy === 'save' ? 'در حال ذخیره...' : 'ذخیره'}
        </button>
        <button disabled={busy === 'test' || !id || !!idError} className="btn btn-g" onClick={test}>
          {busy === 'test' ? 'در حال تست...' : 'تست اتصال سرور به گوگل'}
        </button>
        {testResult && (
          <span className={`text-xs font-bold ${testResult.ok ? 'text-[var(--ok)]' : 'text-[var(--bd)]'}`}>
            {testResult.ok ? 'اتصال سرور به گوگل برقرار است.' : `ناموفق: ${testResult.error || ''}`}
          </span>
        )}
      </div>
      <p className="text-xs text-[var(--mu)]">
        «تست اتصال» روی مقدار ذخیره‌شده کار می‌کند؛ ابتدا ذخیره کنید. این تست فقط دسترسی خروجی سرور و فرمت Client ID را
        بررسی می‌کند؛ درستیِ Origin‌ها فقط با یک ورود واقعی مشخص می‌شود.
      </p>

      <Guide origins={origins} />
    </section>
  );
}
