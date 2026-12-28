import type { Rec } from './types';
// Subject + plan: a VPN store's storefront for its customers (shown under the store's own name, ADR-R3). A warm Persian service counter meets a precise account console: dusk navy, saffron, and mint; hero catalog, store-scoped quote, wallet, and orders in one calm flow.
// Design system v2: tokens live in styles.css (light + dark), shared primitives in ui.jsx.
import { Suspense, lazy, useCallback, useEffect, useMemo, useState } from 'react';
import { clearTokens, getAccessToken, setTokens } from './auth.ts';
import { publicGetOrNull } from './coreApi.ts';
import { useCoreFetch } from './useCoreFetch.ts';
import { submitOrder } from './orderRequest.ts';
import { useStoreCatalog } from './useStoreCatalog.ts';
import { NEUTRAL_STORE_NAME, StoreBrandProvider, useDocumentBrand } from './storeBrand.tsx';
import { googleSignOut } from './GoogleSignIn.tsx';
import TelegramLogin from './TelegramLogin.tsx';
import { PurchaseResult } from './Subscription.tsx';
import { parseHandoffHash } from './linkingTab.ts';
import GoogleConfirm from './GoogleConfirm.tsx';
import { GOOGLE_CONFIRM_HASH, googleReturnMessage, takeGoogleReturn } from './googleRedirect.ts';
import { Modal, Toast } from './ui.tsx';
import { NAME_RE, TG_ERRORS, TG_RETRY, errOf, refusedChoice } from './landing.tsx';
import { SiteHeader } from './SiteHeader.tsx';
import { HeroSection } from './HeroSection.tsx';
import { PlansSection } from './PlansSection.tsx';
import { Faq, HowSection, WhySection } from './InfoSections.tsx';
import { AccountBanner } from './AccountBanner.tsx';
import { SiteFooter } from './SiteFooter.tsx';
import { MobileNav } from './MobileNav.tsx';
import { AccountDialog, CheckoutDialog, CodeDialog, GoogleLinkDialog, LoginDialog } from './StoreDialogs.tsx';
import { googleLinkedNotice } from './googleLink.ts';
import type { Json } from './types';

// Account and reseller consoles are only needed after navigating away from the landing page.
const Dashboard = lazy(() => import('./Dashboard.tsx'));
const Reseller = lazy(() => import('./Reseller.tsx'));
// Below-the-fold landing block: its own chunk keeps the first-load JS under budget.
const LinkAccountsSection = lazy(() => import('./LinkAccountsSection.tsx'));

export default function App() {
  const [active, setActive] = useState('Orbit');
  const [notice, setNotice] = useState('');
  const [pickedDestinationId, setDestinationId] = useState('');
  const [accountName, setAccountName] = useState('');
  const [accessToken, setAccessToken] = useState(() => getAccessToken());
  const [modal, setModal] = useState('');
  const [purchasedOrder, setPurchasedOrder] = useState<Json>(null);
  const [email, setEmail] = useState('');
  const [loginCode, setLoginCode] = useState('');
  const [account, setAccount] = useState<Json>(null);
  const [wallet, setWallet] = useState<Json>(null);
  const [orders, setOrders] = useState<Json>([]);
  const [tgCfg, setTgCfg] = useState<Json>(null); // which Telegram login buttons the admin enabled (null = unknown -> legacy behaviour)
  const [selectedQuote, setSelectedQuote] = useState<Json>(null);
  const [pendingPurchase, setPendingPurchase] = useState<Json>(() => {
    try {
      return JSON.parse(sessionStorage.getItem('melorin:pending-purchase') || 'null');
    } catch {
      return null;
    }
  });
  const [hash, setHash] = useState(window.location.hash);
  const [menu, setMenu] = useState(false);
  const [askGoogle, setAskGoogle] = useState(false);
  const [busy, setBusy] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  useEffect(() => {
    const h = () => {
      setHash(window.location.hash);
      setMenu(false);
    };
    window.addEventListener('hashchange', h);
    return () => window.removeEventListener('hashchange', h);
  }, []);
  const notify = useCallback((m: Json, ms = 2800) => {
    setNotice(m);
    setTimeout(() => setNotice(''), ms);
  }, []);
  const clearPendingPurchase = () => {
    setPendingPurchase(null);
    try {
      sessionStorage.removeItem('melorin:pending-purchase');
      sessionStorage.removeItem('melorin:dashboard-tab');
    } catch {
      /* Session storage is optional; the server-side payment intent remains owner-scoped. */
    }
  };
  const logout = () => {
    clearPendingPurchase();
    googleSignOut();
    clearTokens();
    setAccessToken('');
    setAccount(null);
    setWallet(null);
    setOrders([]);
    window.location.hash = '';
  };
  const base = (import.meta.env?.VITE_MELORIN_API_URL || window.location.origin).replace(/\/$/, '');
  const coreFetch = useCoreFetch(base, accessToken, setAccessToken);
  const {
    catalog,
    catalogLoading,
    bundles,
    bundleId,
    setBundleId,
    pkgLoading,
    apiState,
    storeId,
    hasBot,
    storeName,
    storeLogo,
  } = useStoreCatalog(coreFetch, reloadKey);
  // ADR-R3: the store's own name is the brand; the platform's name is never assumed. Neutral until the store is known.
  const brand = useMemo(
    () => ({ name: storeName || NEUTRAL_STORE_NAME, loading: catalogLoading && !storeName, logo: storeLogo }),
    [storeName, catalogLoading, storeLogo],
  );
  useDocumentBrand(brand);
  const tgBot = hasBot && (tgCfg ? tgCfg.bot_login : true);
  const tgOidc = Boolean(tgCfg?.oidc_login && storeId);
  const showTg = tgBot || tgOidc;
  const onDash = hash === '#/dashboard' && accessToken;
  const onReseller = hash === '#/reseller' && accessToken;
  // ─── Google Sign-In ───
  function completeLogin(pair: Json) {
    setTokens(pair);
    setAccessToken(pair.access_token);
    setModal('');
    notify('خوش آمدی');
    if (pair.is_admin) {
      // Admins sign in on the admin panel (password + TOTP); never keep an admin session in the storefront.
      clearTokens();
      setAccessToken('');
      notify('ورود ادمین فقط از پنل مدیریت انجام می‌شود.');
      return;
    }
    window.location.hash = '#/dashboard';
  }
  async function handleGoogleCredential(idToken: Json) {
    setBusy(true);
    try {
      const r = await fetch(`${base}/api/v1/auth/google`, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id_token: idToken }),
      });
      if (!r.ok) {
        const code = (await r.json().catch(() => ({})))?.error?.code;
        throw new Error(code || 'google_failed');
      }
      completeLogin(await r.json());
    } catch (e: Json) {
      notify(
        e.message === 'GOOGLE_NONCE_INVALID'
          ? 'نشست ورود منقضی شده بود؛ دوباره روی ورود با گوگل بزنید.'
          : e.message === 'GOOGLE_STORE_DISABLED'
            ? 'ورود با گوگل در حال حاضر فعال نیست.'
            : e.message === 'GOOGLE_UNREACHABLE'
              ? 'ارتباط سرور با گوگل برقرار نشد؛ کمی بعد دوباره تلاش کنید.'
              : 'ورود با گوگل ناموفق بود. دوباره تلاش کنید.',
      );
    } finally {
      setBusy(false);
    }
  }
  async function loadAccount() {
    if (!accessToken || !storeId) return;
    try {
      const [me, w, os] = await Promise.all([
        coreFetch('/api/v1/me').then((r) => r.json()),
        coreFetch(`/api/v1/stores/${storeId}/wallet`).then((r) => r.json()),
        coreFetch(`/api/v1/stores/${storeId}/orders`).then((r) => r.json()),
      ]);
      setAccount(me);
      setWallet(w);
      setOrders(Array.isArray(os) ? os : os.items || []);
    } catch {
      setNotice('ورود را کامل کنید تا حساب نمایش داده شود');
    }
  }
  async function requestCode() {
    const r = await fetch(`${base}/api/v1/auth/email/request-code`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email }),
    });
    if (!r.ok) throw Error('login request failed');
    setModal('code');
    setNotice('کد ورود ارسال شد');
  }
  async function verifyCode() {
    const r = await fetch(`${base}/api/v1/auth/email/verify-code`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, code: loginCode }),
    });
    if (!r.ok) throw Error('invalid code');
    const pair = await r.json();
    setTokens(pair);
    setAccessToken(pair.access_token);
    setModal('');
    setNotice('خوش آمدی');
  }
  const bundle = bundles.find((x: Json) => x.id === bundleId);
  const manual = bundle?.selection_mode === 'manual';
  const customName = bundle?.naming_mode === 'custom';
  // With a single possible destination there is nothing to choose: it is taken without asking.
  const choices: Json[] = bundle?.destinations || [];
  const destinationId =
    choices.length === 1
      ? choices[0].id
      : choices.some((x: Json) => x.id === pickedDestinationId)
        ? pickedDestinationId
        : '';
  const destinationLabel = choices.find((x: Json) => x.id === destinationId)?.label;
  const bundleBody = () => ({ bundle_id: bundleId, ...(manual ? { selected_destination_id: destinationId } : {}) });
  async function buySelected() {
    const { response, order } = await submitOrder({
      coreFetch,
      storeId,
      accountId: account?.id,
      body: {
        product_id: selectedQuote?.product_id || selectedQuote?.id,
        payment_method: 'wallet',
        kind: 'purchase',
        ...bundleBody(),
        ...(customName && accountName.trim() ? { account_name: accountName.trim() } : {}),
        ...(selectedQuote?.coupon_code ? { coupon_code: selectedQuote.coupon_code } : {}),
      },
    });
    if (!response.ok) {
      if (await refusedChoice(response)) chooseAgain();
      throw Error(await errOf(response, 'order failed'));
    }
    if (!order) throw Error('نتیجه سفارش مشخص نیست.');
    setPurchasedOrder(order.id);
    clearPendingPurchase();
    setModal('delivery');
    loadAccount();
  }
  const run = async (fn: Json, failMsg: Json) => {
    setBusy(true);
    try {
      await fn();
    } catch (e: Json) {
      setNotice(
        e?.message && !/^(order failed|login request failed|invalid code)$/.test(e.message) ? e.message : failMsg,
      );
    } finally {
      setBusy(false);
    }
  };

  // Fallback (Google's redirect flow not configured): #/auth/handoff?t=<single-use token> signs the Telegram user in directly.
  useEffect(() => {
    const handoff = parseHandoffHash(window.location.hash);
    if (!handoff) return;
    window.history.replaceState(null, '', window.location.pathname + window.location.search + '#/dashboard'); // never leave the token in the URL/history
    fetch(`${base}/api/v1/auth/web-handoff/redeem`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: handoff.token }),
    })
      .then((r) => (r.ok ? r.json() : r.json().then((e: Json) => Promise.reject(e))))
      .then((pair: Json) => {
        setTokens(pair);
        setAccessToken(pair.access_token);
        setHash('#/dashboard');
        setAskGoogle(true);
      })
      .catch(() => {
        setNotice('لینک ورود منقضی شده است؛ دوباره از ربات تلگرام بزنید.');
        setModal('login');
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- T-W08: reviewed, dependency list intentionally limited (adding the flagged value risks refetch loops); verify in a browser before changing
  }, []);
  // After an automatic sign-in, offer the one-tap Google link (Google always needs the user's own consent) until it is linked.
  useEffect(() => {
    if (askGoogle && account) {
      setAskGoogle(false);
      if (!(account.identities || []).some((i: Json) => i.provider === 'google')) setModal('googlelink');
    }
  }, [askGoogle, account]);
  function onGoogleLinked(info: { merged: boolean; consolidation?: string }) {
    setModal('');
    notify(googleLinkedNotice(info));
    loadAccount();
  }
  async function onGoogleRelogin(idToken: string) {
    setModal('');
    notify('حساب‌ها یکی شدند؛ در حال ورود به حساب اصلی…');
    await handleGoogleCredential(idToken);
  }
  useEffect(() => {
    if (accessToken || /^#\/auth\/handoff/.test(window.location.hash)) return;
    fetch(`${base}/api/v1/auth/refresh`, {
      method: 'POST',
      credentials: 'include',
      headers: { 'Content-Type': 'application/json' },
      body: '{}',
    })
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((pair: Json) => {
        setTokens(pair);
        setAccessToken(pair.access_token);
      })
      // Opened from the bot's account button (#/dashboard) without a session: ask the visitor to sign in (Telegram / Google).
      .catch(() => {
        if (window.location.hash === '#/dashboard') setModal('login');
      });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- T-W08: reviewed, dependency list intentionally limited (adding the flagged value risks refetch loops); verify in a browser before changing
  }, []);
  useEffect(() => {
    if (storeId && accessToken) loadAccount();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- T-W08: reviewed, dependency list intentionally limited (adding the flagged value risks refetch loops); verify in a browser before changing
  }, [storeId, accessToken]);
  // Bot account button -> Google's account page -> back here. Either a confirmation is waiting (#/auth/google-confirm), or Google did not
  // open an account (?g=<reason>): the visitor just sees the shop as a guest, with the reason. No login pop-up is forced on them.
  useEffect(() => {
    if (window.location.hash === GOOGLE_CONFIRM_HASH) setModal('googleconfirm');
    const { reason, rest } = takeGoogleReturn(window.location.search);
    if (reason === null) return;
    window.history.replaceState(null, '', window.location.pathname + rest + window.location.hash);
    notify(googleReturnMessage(reason), 7000);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- runs once on arrival
  }, []);
  // The customer confirmed the first link (Core linked the Google account and issued the session), declined it, or it timed out.
  function closeGoogleConfirm() {
    setModal('');
    if (window.location.hash === GOOGLE_CONFIRM_HASH) {
      window.history.replaceState(null, '', window.location.pathname + window.location.search);
      setHash('');
    }
  }
  function onGoogleConfirmed(pair: Json) {
    setTokens(pair);
    setAccessToken(pair.access_token);
    setModal('');
    window.history.replaceState(null, '', window.location.pathname + window.location.search + '#/dashboard');
    setHash('#/dashboard');
    notify('Google به حساب شما وصل شد و وارد شدید.');
  }
  // Telegram login settings (Admin > Settings > Telegram login) and the result of a direct-login redirect (?tg_error=...).
  useEffect(() => {
    publicGetOrNull('/api/v1/auth/telegram/config')
      .then(setTgCfg)
      .catch(() => {});
    const q = new URLSearchParams(window.location.search);
    const err = q.get('tg_error');
    if (!err) return;
    q.delete('tg_error');
    window.history.replaceState(
      null,
      '',
      window.location.pathname + (q.toString() ? `?${q}` : '') + window.location.hash,
    );
    notify((TG_ERRORS as Rec)[err] || TG_ERRORS.failed);
    if (TG_RETRY.has(err)) setModal('login'); // let the visitor try again (or pick another method) right away
    // eslint-disable-next-line react-hooks/exhaustive-deps -- T-W08: reviewed, dependency list intentionally limited (adding the flagged value risks refetch loops); verify in a browser before changing
  }, []);
  const pickBundle = (id: Json) => {
    clearPendingPurchase();
    setBundleId(id);
    setDestinationId('');
    setSelectedQuote(null);
    setActive('');
  };
  // Forget the refused choice and read the list again, so the customer picks from what Core sells now.
  const chooseAgain = () => {
    setDestinationId('');
    setSelectedQuote(null);
    setActive('');
    setModal('');
    setReloadKey((k: number) => k + 1);
  };
  const choose = async (product: Json) => {
    clearPendingPurchase();
    const name = product.name || product.title || product.code;
    setActive(name);
    if (!accessToken) {
      setModal('login');
      setNotice('برای خرید وارد شوید');
      return;
    }
    if (!bundleId || (manual && !destinationId)) {
      setNotice('ابتدا بسته فروش و گزینه را انتخاب کنید');
      return;
    }
    if (customName && accountName.trim() && !NAME_RE.test(accountName.trim())) {
      setNotice('نام کاربری حداقل ۳ کاراکتر و فقط شامل حروف انگلیسی، عدد، _ و - باشد');
      return;
    }
    try {
      const r = await coreFetch(`/api/v1/stores/${storeId}/checkout/quote`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ product_id: product.product_id || product.id, ...bundleBody() }),
      });
      if (!r.ok) {
        if (await refusedChoice(r)) chooseAgain();
        setNotice(await errOf(r, 'پیش‌فاکتور از Core دریافت نشد'));
        return;
      }
      const q = await r.json();
      setSelectedQuote({ product_id: product.product_id || product.id, ...q });
      setModal('checkout');
    } catch {
      setNotice('پیش‌فاکتور از Core دریافت نشد');
    }
  };
  const goAccount = () => (accessToken ? (window.location.hash = '#/dashboard') : setModal('login'));
  const goWalletFromCheckout = () => {
    const intent = {
      kind: 'purchase',
      product_id: selectedQuote?.product_id || selectedQuote?.id,
      bundle_id: bundleId || null,
      selected_destination_id: manual ? destinationId || null : null,
      account_name: customName ? accountName.trim() || null : null,
      coupon_code: selectedQuote?.coupon_code || null,
    };
    if (!intent.product_id || !account?.id || !storeId) {
      notify('اطلاعات سفارش برای ادامه خرید کامل نیست؛ لطفاً دوباره سرویس را انتخاب کنید.');
      return;
    }
    const envelope = { account_id: account.id, store_id: storeId, intent };
    try {
      sessionStorage.setItem('melorin:pending-purchase', JSON.stringify(envelope));
      sessionStorage.setItem('melorin:dashboard-tab', 'wallet');
    } catch {
      notify('ذخیره موقت سفارش در مرورگر ممکن نیست؛ لطفاً صفحه را نبندید.');
      return;
    }
    setPendingPurchase(envelope);
    setModal('');
    window.location.hash = '#/dashboard';
  };
  const resumePurchase = async (intent: Json) => {
    if (!intent?.product_id || !account?.id || !storeId) {
      notify('اطلاعات خرید قبلی در دسترس نیست؛ لطفاً خرید تازه‌ای آغاز کنید.');
      return;
    }
    const product = catalog.find((item: Json) => String(item.product_id || item.id) === String(intent.product_id));
    if (!product) {
      notify('سرویس انتخاب‌شده دیگر در فروشگاه موجود نیست؛ لطفاً سرویس دیگری انتخاب کنید.');
      return;
    }
    if (intent.bundle_id && !bundles.some((item: Json) => String(item.id) === String(intent.bundle_id))) {
      notify('بسته انتخاب‌شده دیگر قابل فروش نیست؛ لطفاً بسته دیگری انتخاب کنید.');
      return;
    }
    setBundleId(intent.bundle_id || '');
    setDestinationId(intent.selected_destination_id || '');
    setAccountName(intent.account_name || '');
    setActive(product.name || product.title || product.code || 'سرویس');
    const approvedEnvelope = { account_id: account.id, store_id: storeId, intent, approved: true };
    setPendingPurchase(approvedEnvelope);
    try {
      sessionStorage.setItem('melorin:pending-purchase', JSON.stringify(approvedEnvelope));
    } catch {
      /* The approved payment still retains its server-side intent. */
    }
    try {
      const quoteBody = {
        product_id: intent.product_id,
        ...(intent.bundle_id ? { bundle_id: intent.bundle_id } : {}),
        ...(intent.selected_destination_id ? { selected_destination_id: intent.selected_destination_id } : {}),
        ...(intent.coupon_code ? { coupon_code: intent.coupon_code } : {}),
      };
      const r = await coreFetch(`/api/v1/stores/${storeId}/checkout/quote`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(quoteBody),
      });
      if (!r.ok) {
        notify(await errOf(r, 'امکان ادامه خرید قبلی وجود ندارد؛ لطفاً انتخاب خود را بررسی کنید.'));
        return;
      }
      const quote = await r.json();
      setSelectedQuote({ product_id: intent.product_id, coupon_code: intent.coupon_code || null, ...quote });
      setModal('checkout');
      window.location.hash = '';
    } catch {
      notify('دریافت پیش‌فاکتور جدید ناموفق بود؛ موجودی شارژشده در کیف پول شما باقی است.');
    }
  };
  const validEmail = /^\S+@\S+\.\S+$/.test(email.trim());
  const inApp = onDash || onReseller;

  const page = (
    <div className="min-h-screen" dir="rtl">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:right-4 focus:top-4 focus:z-[70] focus:rounded-xl focus:bg-surface focus:px-4 focus:py-2"
      >
        پرش به محتوا
      </a>
      <SiteHeader
        inApp={inApp}
        goAccount={goAccount}
        account={account}
        accessToken={accessToken}
        menu={menu}
        setMenu={setMenu}
      />

      <main id="main" className="pb-24 md:pb-0">
        {onReseller ? (
          <Suspense
            fallback={
              <div className="py-24 text-center text-sm opacity-70" role="status" aria-live="polite">
                در حال بارگذاری…
              </div>
            }
          >
            <Reseller coreFetch={coreFetch} notify={notify} onBrandChange={() => setReloadKey((k: number) => k + 1)} />
          </Suspense>
        ) : onDash ? (
          <Suspense
            fallback={
              <div className="py-24 text-center text-sm opacity-70" role="status" aria-live="polite">
                در حال بارگذاری…
              </div>
            }
          >
            <Dashboard
              coreFetch={coreFetch}
              storeId={storeId}
              account={account}
              wallet={wallet}
              orders={orders}
              reload={loadAccount}
              notify={notify}
              onLogout={logout}
              onGoogleRelogin={onGoogleRelogin}
              purchaseIntent={
                pendingPurchase?.account_id === account?.id && pendingPurchase?.store_id === storeId
                  ? pendingPurchase.intent
                  : null
              }
              purchaseIntentApproved={pendingPurchase?.approved === true}
              onResumePurchase={resumePurchase}
            />
          </Suspense>
        ) : (
          <>
            <HeroSection />

            <PlansSection
              apiState={apiState}
              bundles={bundles}
              bundle={bundle}
              bundleId={bundleId}
              catalog={catalog}
              catalogLoading={catalogLoading}
              pkgLoading={pkgLoading}
              manual={manual}
              customName={customName}
              destinationId={destinationId}
              setDestinationId={setDestinationId}
              accountName={accountName}
              setAccountName={setAccountName}
              active={active}
              pickBundle={pickBundle}
              choose={choose}
              setSelectedQuote={setSelectedQuote}
              setReloadKey={setReloadKey}
            />

            <HowSection />

            <WhySection />

            <Suspense fallback={<div className="min-h-40" aria-hidden="true" />}>
              <LinkAccountsSection goAccount={goAccount} />
            </Suspense>

            <AccountBanner wallet={wallet} orders={orders} goAccount={goAccount} accessToken={accessToken} />
            <Faq />
          </>
        )}
      </main>

      <SiteFooter inApp={inApp} goAccount={goAccount} accessToken={accessToken} />

      <MobileNav inApp={inApp} goAccount={goAccount} />

      {modal && (
        <Modal
          onClose={modal === 'googleconfirm' ? () => closeGoogleConfirm() : () => setModal('')}
          title={
            {
              login: `ورود به ${brand.name}`,
              telegram: 'ورود با تلگرام',
              code: 'کد ورود را وارد کن',
              checkout: `پیش‌فاکتور ${active}`,
              account: 'حساب من',
              googlelink: 'اتصال حساب گوگل',
              googleconfirm: 'تأیید اتصال Google',
              delivery: 'اکانت شما',
            }[modal]
          }
        >
          {modal === 'login' && (
            <LoginDialog
              showTg={showTg}
              base={base}
              storeId={storeId}
              tgBot={tgBot}
              tgOidc={tgOidc}
              setModal={setModal}
              email={email}
              setEmail={setEmail}
              validEmail={validEmail}
              busy={busy}
              run={run}
              requestCode={requestCode}
              handleGoogleCredential={handleGoogleCredential}
            />
          )}
          {modal === 'googlelink' && (
            <GoogleLinkDialog
              coreFetch={coreFetch}
              setModal={setModal}
              onLinked={onGoogleLinked}
              onRelogin={onGoogleRelogin}
            />
          )}
          {modal === 'delivery' && purchasedOrder && (
            <PurchaseResult orderId={purchasedOrder} storeId={storeId} coreFetch={coreFetch} notify={notify} />
          )}
          {modal === 'googleconfirm' && (
            <GoogleConfirm
              base={base}
              onConfirmed={onGoogleConfirmed}
              onDeclined={() => {
                closeGoogleConfirm();
                notify('اتصال انجام نشد؛ فروشگاه را به‌صورت مهمان می‌بینید.', 5000);
              }}
              onExpired={(message) => {
                closeGoogleConfirm();
                notify(message, 7000);
              }}
            />
          )}
          {modal === 'telegram' && (
            <TelegramLogin base={base} storeId={storeId} onTokens={completeLogin} onBack={() => setModal('login')} />
          )}
          {modal === 'code' && (
            <CodeDialog
              email={email}
              loginCode={loginCode}
              setLoginCode={setLoginCode}
              busy={busy}
              run={run}
              verifyCode={verifyCode}
              setModal={setModal}
            />
          )}
          {modal === 'checkout' && (
            <CheckoutDialog
              active={active}
              bundle={bundle}
              destinationLabel={destinationLabel}
              customName={customName}
              accountName={accountName}
              selectedQuote={selectedQuote}
              accountReady={Boolean(account?.id)}
              busy={busy}
              run={run}
              buySelected={buySelected}
              goWallet={goWalletFromCheckout}
            />
          )}
          {modal === 'account' && <AccountDialog wallet={wallet} orders={orders} />}
        </Modal>
      )}
      <Toast message={notice} />
    </div>
  );
  return <StoreBrandProvider value={brand}>{page}</StoreBrandProvider>;
}
