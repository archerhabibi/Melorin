import { Suspense, lazy, useEffect, useState } from 'react';
import GoogleLinkFlow from './GoogleLinkFlow.tsx';
import { googleLinkedNotice } from './googleLink.ts';
import { Bell, LogOut, Package, Store, Wallet as WalletIcon, ArrowRight } from 'lucide-react';
import { Empty, Loading, PageTitle, PasswordInput, fa, fd } from './ui.tsx';
import { J, tabs, card, btn, inp, Orders, Vpn } from './dashboard/DashboardAccounts.tsx';
import { Wallet } from './dashboard/DashboardWallet.tsx';
import { PendingPurchases } from './dashboard/PendingPurchases.tsx';
import { Tickets, msgOf } from './dashboard/DashboardTickets.tsx';
import { LINKING_TAB_KEY } from './linkingTab.ts';
import type { Json } from './types';

// Rarely opened tab: keep it (and its Google/e-mail forms) out of the first-load chunk (bundle budget).
const LinkedAccounts = lazy(() => import('./dashboard/DashboardLinking.tsx'));
// Profile-tab cards (loyalty club + referral) are only needed once the profile tab opens: own chunks keep first-load JS under budget.
const Loyalty = lazy(() => import('./Loyalty.tsx'));
const Referral = lazy(() => import('./Referral.tsx'));

export { Wallet } from './dashboard/DashboardWallet.tsx';
export { Tickets } from './dashboard/DashboardTickets.tsx';

function Notifications({
  coreFetch,
  storeId,
  notify,
  onCount,
}: {
  coreFetch?: Json;
  storeId?: Json;
  notify?: Json;
  onCount?: Json;
}) {
  const [d, setD] = useState<Json>(null);
  const load = () =>
    coreFetch(`/api/v1/stores/${storeId}/notifications`)
      .then((r: Json) => r.json())
      .then((x: Json) => {
        setD(x);
        onCount?.(x.unread);
      })
      .catch(() => setD({ items: [], unread: 0 }));
  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- T-W08: reviewed, dependency list intentionally limited (adding the flagged value risks refetch loops); verify in a browser before changing
  }, []);
  const read = async (n: Json) => {
    if (!n.read) {
      await coreFetch(`/api/v1/stores/${storeId}/notifications/${n.id}/read`, { method: 'POST' });
      load();
    }
  };
  const all = async () => {
    const r = await coreFetch(`/api/v1/stores/${storeId}/notifications/read-all`, { method: 'POST' });
    r.ok ? load() : notify('ناموفق بود');
  };
  if (!d) return <Loading rows={3} />;
  return (
    <div>
      <div className="mb-3 flex items-center justify-between">
        <span className="text-sm text-muted">{fa(d.unread)} اعلان خوانده‌نشده</span>
        <button
          disabled={!d.unread}
          onClick={all}
          className="rounded-lg border border-line px-3 py-1.5 text-xs font-bold disabled:opacity-40"
        >
          علامت‌گذاری همه
        </button>
      </div>
      {d.items.length ? (
        <div className="space-y-2">
          {d.items.map((n: Json) => (
            <button
              key={n.id}
              onClick={() => read(n)}
              className={`${card} block w-full text-right ${n.read ? 'opacity-60' : 'border-coral'}`}
            >
              <div className="flex justify-between">
                <b>{n.title}</b>
                {!n.read && <span className="h-2 w-2 rounded-full bg-coral" />}
              </div>
              <p className="mt-1 text-sm leading-7 text-muted">{n.body}</p>
              <div className="mt-1 text-[10px] text-muted">{fd(n.created_at)}</div>
            </button>
          ))}
        </div>
      ) : (
        <Empty text="اعلانی ندارید." />
      )}
    </div>
  );
}

export function Profile({
  coreFetch,
  storeId,
  account,
  notify,
  reload,
  onGoogleRelogin,
}: {
  coreFetch?: Json;
  storeId?: Json;
  account?: Json;
  notify?: Json;
  reload?: Json;
  onGoogleRelogin: (idToken: string) => void;
}) {
  const [name, setName] = useState(account?.display_name || '');
  const [link, setLink] = useState<Json>(null);
  const [pw, setPw] = useState('');
  // The proof a password change needs (R-13): the current password, or a code e-mailed to an account that has none yet.
  const [pwMethod, setPwMethod] = useState<string | null>(null);
  const [pwProof, setPwProof] = useState('');
  const [totp, setTotp] = useState<Json>(null);
  const [code, setCode] = useState('');
  const post = (p: Json, body?: Json) =>
    coreFetch(p, { method: 'POST', headers: J, body: body ? JSON.stringify(body) : undefined });
  async function saveName() {
    const r = await coreFetch('/api/v1/me', {
      method: 'PATCH',
      headers: J,
      body: JSON.stringify({ display_name: name }),
    });
    notify(r.ok ? 'ذخیره شد' : 'ذخیره ناموفق بود');
    r.ok && reload();
  }
  async function tg() {
    const r = await post('/api/v1/me/link-codes/telegram');
    r.ok ? setLink(await r.json()) : notify('ساخت کد ناموفق بود');
  }
  const googleLinked = (account?.identities || []).some((i: Json) => i.provider === 'google');
  useEffect(() => {
    let alive = true;
    Promise.resolve(coreFetch('/api/v1/identity/reauth'))
      .then((r: Json) => (r?.ok ? r.json() : null))
      .then((j: Json) => alive && j?.method && setPwMethod(j.method))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, [coreFetch, account?.id]);
  const needsProof = pwMethod === 'password' || pwMethod === 'email_code';
  async function sendPwCode() {
    const r = await post('/api/v1/identity/reauth/email/start');
    notify(r.ok ? 'کد به ایمیل شما ارسال شد' : await msgOf(r, 'ارسال کد ناموفق بود'));
  }
  async function setPass() {
    const body: Json = { password: pw };
    if (pwMethod === 'password') body.current_password = pwProof;
    if (pwMethod === 'email_code') body.reauth_code = pwProof;
    const r = await post('/api/v1/me/password', body);
    notify(r.ok ? 'رمز عبور تنظیم شد' : await msgOf(r, 'رمز یا کد نامعتبر است (رمز حداقل ۸ کاراکتر)'));
    if (r.ok) {
      setPw('');
      setPwProof('');
      setPwMethod('password'); // from now on the current password is the proof
    }
  }
  async function setup2fa() {
    const r = await post('/api/v1/me/2fa/setup');
    r.ok ? setTotp(await r.json()) : notify('راه‌اندازی ناموفق بود');
  }
  async function enable2fa() {
    const r = await post('/api/v1/me/2fa/enable', { code });
    if (r.ok) {
      notify('۲FA فعال شد');
      setTotp(null);
      setCode('');
      reload();
    } else notify('کد نادرست است');
  }
  return (
    <div className="grid gap-5 md:grid-cols-2">
      <div className={card}>
        <h4 className="font-extrabold">پروفایل</h4>
        <div className="mt-2 text-xs text-muted">{account?.email || 'ایمیل ثبت نشده'}</div>
        <input
          className={`${inp} mt-3`}
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="نام نمایشی"
        />
        <button onClick={saveName} className={`${btn} mt-3`}>
          ذخیره
        </button>
      </div>
      <Suspense fallback={<Loading />}>
        <Loyalty
          key={String(storeId) + ':' + (account?.id ?? '')}
          coreFetch={coreFetch}
          storeId={storeId}
          accountId={account?.id}
          notify={notify}
        />
      </Suspense>
      <Suspense fallback={<Loading />}>
        <Referral coreFetch={coreFetch} storeId={storeId} notify={notify} />
      </Suspense>
      <div className={card}>
        <h4 className="font-extrabold">اتصال تلگرام</h4>
        {link ? (
          <div className="mt-3 text-sm leading-7">
            کد: <b className="latin">{link.code}</b> (تا {Math.round(link.expires_in / 60)} دقیقه معتبر)
            {link.telegram_deeplink && (
              <a
                href={link.telegram_deeplink}
                target="_blank"
                rel="noopener noreferrer"
                className={`${btn} mt-3 block text-center`}
              >
                باز کردن در تلگرام
              </a>
            )}
          </div>
        ) : (
          <button onClick={tg} className={`${btn} mt-3`}>
            ساخت کد اتصال
          </button>
        )}
      </div>
      <div className={card}>
        <h4 className="font-extrabold">اتصال گوگل</h4>
        {googleLinked ? (
          <div className="mt-3 text-sm font-bold text-mint">✓ حساب گوگل به این حساب متصل است</div>
        ) : (
          <>
            <GoogleLinkFlow
              coreFetch={coreFetch}
              onLinked={(info) => {
                notify(googleLinkedNotice(info));
                reload();
              }}
              onRelogin={onGoogleRelogin}
              intro="با اتصال گوگل، هم با تلگرام و هم با گوگل وارد همین حساب می‌شوید؛ اگر قبلاً با همین Google در سایت خرید کرده‌اید، سفارش‌ها و موجودی‌تان هم یکی می‌شود."
            />
          </>
        )}
      </div>
      <div className={card}>
        <h4 className="font-extrabold">امنیت</h4>
        {pwMethod === 'password' && (
          <PasswordInput
            aria-label="رمز فعلی"
            autoComplete="current-password"
            wrapClassName="mt-3"
            className={inp}
            value={pwProof}
            onChange={(e: Json) => setPwProof(e.target.value)}
            placeholder="رمز فعلی"
          />
        )}
        {pwMethod === 'email_code' && (
          <div className="mt-3 flex gap-2">
            <input
              aria-label="کد ایمیل"
              dir="ltr"
              className={inp}
              value={pwProof}
              onChange={(e) => setPwProof(e.target.value)}
              placeholder="کد ایمیل"
            />
            <button className="rounded-xl border border-line px-3" onClick={sendPwCode}>
              ارسال کد
            </button>
          </div>
        )}
        <PasswordInput
          autoComplete="new-password"
          wrapClassName="mt-3"
          className={inp}
          value={pw}
          onChange={(e: Json) => setPw(e.target.value)}
          placeholder="رمز عبور جدید"
        />
        <button disabled={pw.length < 8 || (needsProof && !pwProof)} onClick={setPass} className={`${btn} mt-3`}>
          {pwMethod === 'password' ? 'تغییر رمز' : 'تنظیم رمز'}
        </button>
        <div className="mt-5 border-t border-line pt-4 text-sm">
          {account?.totp_enabled ? (
            <b className="text-mint">✓ ورود دومرحله‌ای فعال است</b>
          ) : totp ? (
            <>
              <div>این کلید را در برنامه Authenticator وارد کنید:</div>
              <code dir="ltr" className="latin mt-2 block break-all rounded-xl bg-surface2 p-3 text-xs">
                {totp.secret}
              </code>
              <input
                dir="ltr"
                className={`${inp} mt-3`}
                value={code}
                onChange={(e) => setCode(e.target.value)}
                placeholder="کد ۶ رقمی"
              />
              <button disabled={!code} onClick={enable2fa} className={`${btn} mt-3`}>
                فعال‌سازی
              </button>
            </>
          ) : (
            <button onClick={setup2fa} className={btn}>
              راه‌اندازی ورود دومرحله‌ای
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

export default function Dashboard({
  coreFetch,
  storeId,
  account,
  wallet,
  orders,
  reload,
  notify,
  onLogout,
  onGoogleRelogin,
  purchaseIntent,
  purchaseIntentApproved,
  onResumePurchase,
}: {
  coreFetch?: Json;
  storeId?: Json;
  account?: Json;
  wallet?: Json;
  orders?: Json;
  reload?: Json;
  notify?: Json;
  onLogout?: Json;
  onGoogleRelogin: (idToken: string) => void;
  purchaseIntent?: Json;
  purchaseIntentApproved?: boolean;
  onResumePurchase?: (intent: Json) => void;
}) {
  const [tab, setTab] = useState(() => {
    try {
      const dashboardTab = localStorage.getItem('melorin:dashboard-tab');
      localStorage.removeItem('melorin:dashboard-tab');
      const pending = JSON.parse(localStorage.getItem('melorin:pending-purchase') || 'null');
      const hasPendingPurchase = pending?.account_id === account?.id && pending?.store_id === storeId;
      const want = sessionStorage.getItem(LINKING_TAB_KEY); // set by the landing page entry point, used once
      sessionStorage.removeItem(LINKING_TAB_KEY);
      if (dashboardTab === 'wallet' || hasPendingPurchase) return 'wallet';
      return want === 'linking' ? 'linking' : 'orders';
    } catch {
      return 'orders';
    }
  });
  const [unread, setUnread] = useState(0);
  useEffect(() => {
    coreFetch(`/api/v1/stores/${storeId}/notifications?unread_only=true&limit=1`)
      .then((r: Json) => (r.ok ? r.json() : null))
      .then((d: Json) => d && setUnread(d.unread))
      .catch(() => {});
  }, [coreFetch, storeId]);
  const name = account?.display_name || account?.email || 'کاربر';
  const stats = [
    ['موجودی کیف پول', wallet ? `${fa(wallet.balance)} ${wallet.currency || ''}` : '—', WalletIcon, 'tab:wallet'],
    ['سفارش‌ها', fa(orders.length), Package, 'tab:orders'],
    ['اعلان خوانده‌نشده', fa(unread), Bell, 'tab:notifications'],
  ];
  return (
    <div className="mx-auto max-w-6xl px-5 py-10">
      <PageTitle eyebrow="حساب من" title={`سلام، ${name}`}>
        <a href="#/reseller" className="btn-soft btn-pill !py-2.5">
          <Store size={16} />
          پنل نماینده
        </a>
        <a href="#/" className="btn-soft btn-pill !py-2.5">
          <ArrowRight size={16} />
          صفحه اصلی
        </a>
        <button onClick={onLogout} className="btn btn-pill bg-danger-soft !py-2.5 text-danger hover:brightness-95">
          <LogOut size={16} />
          خروج
        </button>
      </PageTitle>
      <div className="mb-8 grid grid-cols-2 gap-4 sm:grid-cols-3">
        {stats.map(([l, v, Icon, k]: Json, i: number) => (
          <button
            key={l}
            onClick={() => setTab(k.slice(4))}
            className={`card text-right transition hover:-translate-y-0.5 hover:shadow-lift ${i === 0 ? 'col-span-2 !border-0 bg-hero !text-white sm:col-span-1' : ''}`}
          >
            <div className="flex items-center justify-between">
              <span className={`text-sm ${i === 0 ? 'text-white/60' : 'text-muted'}`}>{l}</span>
              <Icon size={18} className={i === 0 ? 'text-[#f7c85c]' : 'text-coral'} />
            </div>
            <div className="mt-3 text-2xl font-black">{v}</div>
          </button>
        ))}
      </div>
      <div className="grid gap-8 md:grid-cols-[220px_1fr]">
        <nav
          aria-label="بخش‌های حساب"
          className="-mx-5 flex gap-2 overflow-x-auto px-5 pb-1 md:sticky md:top-24 md:mx-0 md:h-fit md:flex-col md:gap-1 md:overflow-visible md:px-0"
        >
          {tabs.map(([k, l, Icon]: Json) => (
            <button
              key={k}
              onClick={() => setTab(k)}
              aria-current={tab === k}
              className={`flex shrink-0 items-center gap-2.5 whitespace-nowrap rounded-xl px-4 py-3 text-sm font-bold transition ${tab === k ? 'bg-primary text-onprimary shadow-soft' : 'text-muted hover:bg-surface2 hover:text-ink'}`}
            >
              <Icon size={18} />
              {l}
              {k === 'notifications' && unread > 0 && (
                <span className="mr-auto rounded-full bg-coral px-2 py-0.5 text-[10px] text-onprimary">
                  {fa(unread)}
                </span>
              )}
            </button>
          ))}
        </nav>
        <section aria-live="polite" className="min-w-0">
          {tab === 'notifications' && (
            <Notifications coreFetch={coreFetch} storeId={storeId} notify={notify} onCount={setUnread} />
          )}
          {tab === 'orders' && (
            <>
              <PendingPurchases
                coreFetch={coreFetch}
                storeId={storeId}
                accountId={account?.id}
                notify={notify}
                reload={reload}
              />
              <Orders orders={orders} />
            </>
          )}
          {tab === 'vpn' && (
            <Vpn
              key={String(storeId) + ':' + (account?.id ?? '')}
              coreFetch={coreFetch}
              storeId={storeId}
              userId={account?.id}
              notify={notify}
              reload={reload}
            />
          )}
          {tab === 'wallet' && (
            <Wallet
              key={`${storeId}:${account?.id ?? ''}`}
              coreFetch={coreFetch}
              storeId={storeId}
              accountId={account?.id}
              wallet={wallet}
              reload={reload}
              notify={notify}
              purchaseIntent={purchaseIntent}
              purchaseIntentApproved={purchaseIntentApproved}
              onResumePurchase={onResumePurchase}
            />
          )}
          {tab === 'profile' && (
            <Profile
              coreFetch={coreFetch}
              storeId={storeId}
              account={account}
              notify={notify}
              reload={reload}
              onGoogleRelogin={onGoogleRelogin}
            />
          )}
          {tab === 'linking' && (
            <Suspense fallback={<Loading />}>
              <LinkedAccounts coreFetch={coreFetch} notify={notify} reload={reload} />
            </Suspense>
          )}
          {tab === 'tickets' && <Tickets coreFetch={coreFetch} storeId={storeId} notify={notify} />}
        </section>
      </div>
    </div>
  );
}
