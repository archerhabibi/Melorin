// Store, bundle and package loading for the storefront (split out of App.jsx, T-R11).
import { useEffect, useState } from 'react';
import { publicGet } from './coreApi.ts';
import type { Json } from './types';
import { cleanStoreLogo, cleanStoreName, cleanStoreSettings } from './storeBrand.tsx';
import type { StoreLogo, StoreSettings } from './storeBrand.tsx';

export function useStoreCatalog(coreFetch: Json, reloadKey: Json) {
  const [catalog, setCatalog] = useState<Json>([]);
  const [catalogLoading, setCatalogLoading] = useState(true);
  const [bundles, setBundles] = useState<Json>([]);
  const [bundleId, setBundleId] = useState('');
  const [pkgLoading, setPkgLoading] = useState(false);
  const [apiState, setApiState] = useState('در حال اتصال به Core');
  const [storeId, setStoreId] = useState('');
  const [hasBot, setHasBot] = useState(false);
  const [storeName, setStoreName] = useState('');
  const [storeLogo, setStoreLogo] = useState<StoreLogo | null>(null);
  const [storeSettings, setStoreSettings] = useState<StoreSettings>({});
  useEffect(() => {
    setCatalogLoading(true);
    // A reseller's own domain shows that reseller's store; any other host (main domain, localhost) shows the main store.
    coreFetch(`/api/v1/stores/by-domain/${encodeURIComponent(window.location.hostname.toLowerCase())}`, {
      headers: { Accept: 'application/json' },
    })
      .then((r: Json) => (r.ok ? r : coreFetch(`/api/v1/stores/main`, { headers: { Accept: 'application/json' } })))
      .then((r: Json) => (r.ok ? r.json() : Promise.reject(new Error(String(r.status)))))
      .then((store: Json) => {
        setStoreId(store.id);
        setHasBot(Boolean(store.bot_username));
        setStoreName(cleanStoreName(store.name));
        setStoreLogo(cleanStoreLogo(store.logo));
        setStoreSettings(cleanStoreSettings(store.branding, store.bot_messages));
        return publicGet(`/api/v1/stores/${store.id}/bundles`);
      })
      .then((data: Json) => {
        const list = Array.isArray(data) ? data : data.items || [];
        setBundles(list);
        setBundleId((cur) => (list.some((x: Json) => x.id === cur) ? cur : list.length === 1 ? list[0].id : ''));
        setApiState('اتصال Core برقرار است');
      })
      .catch(() => {
        setBundles([]);
        setApiState('Core در دسترس نیست؛ سرویس‌ها موقتاً نمایش داده نمی‌شود');
      })
      .finally(() => setCatalogLoading(false));
  }, [reloadKey, coreFetch]);
  useEffect(() => {
    setCatalog([]);
    if (!storeId || !bundleId) return;
    let live = true;
    setPkgLoading(true);
    publicGet(`/api/v1/stores/${storeId}/bundles/${bundleId}/packages`)
      .then((data: Json) => live && setCatalog(Array.isArray(data) ? data : data.items || []))
      .catch(() => live && setCatalog([]))
      .finally(() => live && setPkgLoading(false));
    return () => {
      live = false;
    };
  }, [storeId, bundleId, reloadKey]);
  return {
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
    storeSettings,
  };
}
