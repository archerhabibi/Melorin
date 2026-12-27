import { useCallback, useEffect, useMemo, useState } from 'react';
import { replaceHash } from '../../shared/location.ts';
import { typedClient } from '../../api/api.ts';
import { confirmDialog } from '../../shared/ui.tsx';
import { clearParam, health, useHashParams, useInfra } from '../panel-operations/infra.tsx';
import { InfraChain } from '../panel-operations/InfraChain.tsx';
import { Empty, ErrorBar, Paginator, Segmented, errText, num, removeEntity, useAlive } from '../../shared/kit.tsx';
import { AlertTriangle, Plus, Server } from 'lucide-react';
import { capacityOf, countPanels, filterPanels, sortPanels } from './panelsList.ts';
import { PanelSection } from './PanelSection.tsx';
import { PanelsToolbar } from './PanelsToolbar.tsx';
import { DestinationsView } from './DestinationsView.tsx';
import type { Json, Toast } from '../../shared/types.ts';
import { PanelsOverlays } from './PanelsOverlays.tsx';
import { needsTarget } from './targets.ts';

// Panels and their destinations are ONE screen: a destination belongs to a single panel,
// so it is created, edited and enabled right under the panel it belongs to. Group membership of a
// panel can be set here too (it is saved through the same API the group screen uses).

// ---------- page ----------
// Deep links: #/panels?id=<panel> · ?group=<group id> · ?product=<code> · ?add=1 (new panel) · ?id=<panel>&add=destination
const PAGE_SIZE = 10;
export default function PanelsView({ api, toast }: { api?: Json; toast: Toast }) {
  const infra = useInfra(api);
  const { idx } = infra;
  const params = useHashParams();
  const alive = useAlive();
  const [q, setQ] = useState('');
  const [filter, setFilter] = useState('all');
  const [only, setOnly] = useState(params.get('id') || '');
  const [groupF, setGroupF] = useState(params.get('group') || '');
  const [productF, setProductF] = useState(params.get('product') || '');
  const [drawer, setDrawer] = useState<Json>(null);
  const [busy, setBusy] = useState(new Set());
  const [bulk, setBulk] = useState<Json>(null);
  const [destDrawer, setDestDrawer] = useState<Json>(null);
  const [destBusy, setDestBusy] = useState(new Set());
  const [wizardFor, setWizardFor] = useState<Json>(null);
  const [detailFor, setDetailFor] = useState<Json>(null); // {id, tab}: panel operations, opened by #/panels?detail=<id>[&tab=]
  const [page, setPage] = useState(0);
  const [sort, setSort] = useState('attention');
  const [dense, setDense] = useState('full');
  useEffect(() => {
    setOnly(params.get('id') || '');
    setGroupF(params.get('group') || '');
    setProductF(params.get('product') || '');
  }, [params]);
  useEffect(() => {
    if (params.get('detail')) {
      setDetailFor({ id: params.get('detail'), tab: params.get('tab') });
      clearParam('detail');
      clearParam('tab');
    }
  }, [params]); // eslint-disable-line react-hooks/exhaustive-deps -- same pattern as the add-deep-link effect below
  useEffect(() => {
    if (params.get('add') === '1') {
      setDrawer('add');
      clearParam('add');
    } else if (params.get('add') === 'destination' && params.get('id')) {
      setDestDrawer({ panelId: params.get('id'), destinationId: null });
      clearParam('add');
    }
  }, [params]);
  useEffect(() => {
    setPage(0);
  }, [filter, q, only, groupF, productF]);

  const rows = infra.panels.rows,
    failed = infra.panels.failed,
    load = infra.panels.load;
  // eslint-disable-next-line react-hooks/exhaustive-deps -- T-W08: reviewed, dependency list intentionally limited (adding the flagged value risks refetch loops); verify in a browser before changing
  const allDestinations = infra.destinations.rows || [];

  const probe = useCallback(
    async (p: Json) => {
      setBusy((s) => new Set(s).add(p.id));
      let ok = false,
        healthy = false;
      try {
        const { response: r, data } = await typedClient(api.base).post('/api/v1/admin/panels/{panel_id}/health', {
          params: { path: { panel_id: p.id } },
        });
        ok = r.ok;
        healthy = ok && !!(data as { healthy?: boolean } | undefined)?.healthy;
      } catch {
        /* network */
      }
      if (alive.current)
        setBusy((s) => {
          const n = new Set(s);
          n.delete(p.id);
          return n;
        });
      return { ok, healthy };
    },
    [api.base, alive],
  );
  const healthToast = useCallback(
    (p: Json, { ok, healthy }: Json) =>
      toast(!ok ? `بررسی «${p.name}» ناموفق بود` : healthy ? `«${p.name}» سالم است` : `«${p.name}» پاسخ سالم نداد`),
    [toast],
  );
  const check = useCallback(
    async (p: Json, quiet: Json) => {
      const res = await probe(p);
      if (!quiet) {
        healthToast(p, res);
        await infra.reload();
      }
      return res.healthy;
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps -- T-W08: reviewed, dependency list intentionally limited (adding the flagged value risks refetch loops); verify in a browser before changing
    [probe, healthToast],
  );

  const checkAll = async () => {
    const list = (rows || []).filter((p) => p.is_enabled);
    if (!list.length) return;
    if (
      !(await confirmDialog(`سلامت ${num(list.length)} پنل فعال بررسی شود؟`, {
        help: { slug: 'panels', anchor: 'check-health' },
        title: 'بررسی همه پنل‌ها',
        ok: 'شروع',
      }))
    )
      return;
    let done = 0,
      bad = 0;
    setBulk({ done, total: list.length });
    const queue = [...list];
    await Promise.all(
      Array.from({ length: Math.min(3, queue.length) }, async () => {
        for (let p = queue.shift(); p; p = queue.shift()) {
          if (!(await check(p, true))) bad++;
          done++;
          if (alive.current) setBulk({ done, total: list.length });
        }
      }),
    );
    if (alive.current) setBulk(null);
    toast(bad ? `${num(bad)} پنل از ${num(list.length)} مورد ناسالم است` : 'همه پنل‌ها سالم هستند');
    await infra.reload();
  };

  // One save = panel (+ its first destination where the provider has no targets). Every step reports its own failure.
  // Which bundle sells a destination is decided on the bundle screen only.
  const save = async (payload: Json, withCheck: Json, { destination }: Json) => {
    const editing = drawer !== 'add';
    const client = typedClient(api.base);
    const {
      response: r,
      data,
      error,
    } = editing
      ? await client.patch('/api/v1/admin/panels/{panel_id}', { params: { path: { panel_id: drawer } }, body: payload })
      : await client.post('/api/v1/admin/panels', { body: payload });
    // the typed client already consumed the body, so errText reads the parsed error
    if (!r.ok) return errText({ json: async () => error }, editing ? 'ذخیره تغییرات ناموفق بود' : 'ثبت پنل ناموفق بود');
    const id = editing ? drawer : (data as { id?: string } | undefined)?.id;
    const notes: Json[] = [];
    if (!editing && destination && id) {
      const { response: sr, error: serr } = await client.post('/api/v1/admin/destinations', {
        body: {
          name: destination.name,
          panel_id: id,
          location: destination.location || null,
          capacity: destination.capacity,
          allow_test: true,
        },
      });
      if (!sr.ok)
        notes.push(
          `ساخت مقصد ناموفق بود (${await errText({ json: async () => serr }, 'خطا')}) — از «مقصد جدید» اضافه کنید`,
        );
    }
    setDrawer(null);
    const pick = !editing && !!id && needsTarget(payload.kind); // next step: choose what to sell on the new panel
    toast(
      notes.length
        ? notes.join(' · ')
        : editing
          ? 'تغییرات ذخیره شد'
          : destination
            ? 'پنل و مقصد ثبت شد'
            : pick
              ? 'پنل ثبت شد — حالا مقصدهای فروش آن را انتخاب کنید'
              : 'پنل ثبت شد — مرحله بعد: افزودن مقصد',
    );
    // Health probe runs BEFORE the single reload so the reloaded list already shows the fresh status.
    if (withCheck && id) healthToast({ id, name: payload.name }, await probe({ id, name: payload.name }));
    await infra.reload();
    if (pick) setWizardFor({ id, name: payload.name, kind: payload.kind });
    return '';
  };

  const toggle = async (p: Json, next: Json) => {
    if (
      !next &&
      !(await confirmDialog(
        `«${p.name}» غیرفعال شود؟ برای ساخت اکانت جدید استفاده نمی‌شود و بررسی سلامت خودکار آن هم متوقف می‌شود.`,
        {
          help: { slug: 'panels', anchor: 'disable-panel' },
          title: 'غیرفعال‌سازی پنل',
          danger: true,
          ok: 'غیرفعال کن',
        },
      ))
    )
      return;
    setBusy((x) => new Set(x).add(p.id));
    let ok = false;
    try {
      ok = (
        await typedClient(api.base).post('/api/v1/admin/panels/{panel_id}/state', {
          params: { path: { panel_id: p.id } },
          body: { is_enabled: next },
        })
      ).response.ok;
    } catch {
      /* network */
    }
    if (alive.current)
      setBusy((x) => {
        const n = new Set(x);
        n.delete(p.id);
        return n;
      });
    toast(ok ? (next ? `«${p.name}» فعال شد` : `«${p.name}» غیرفعال شد`) : 'تغییر وضعیت ناموفق بود');
    if (ok) await load();
  };
  const destToggle = async (s: Json, next: Json) => {
    if (
      !next &&
      !(await confirmDialog(
        `«${s.name}» غیرفعال شود؟ برای ساخت اکانت جدید انتخاب نمی‌شود؛ اکانت‌های موجود حذف نمی‌شوند.`,
        {
          help: { slug: 'panels', anchor: 'destination-drawer' },
          title: 'غیرفعال‌سازی مقصد',
          danger: true,
          ok: 'غیرفعال کن',
        },
      ))
    )
      return;
    setDestBusy((x) => new Set(x).add(s.id));
    let ok = false;
    try {
      ok = (
        await typedClient(api.base).post('/api/v1/admin/destinations/{destination_id}/state', {
          params: { path: { destination_id: s.id } },
          body: { is_enabled: next },
        })
      ).response.ok;
    } catch {
      /* network */
    }
    if (alive.current)
      setDestBusy((x) => {
        const n = new Set(x);
        n.delete(s.id);
        return n;
      });
    toast(ok ? (next ? `«${s.name}» فعال شد` : `«${s.name}» غیرفعال شد`) : 'تغییر وضعیت ناموفق بود');
    if (ok) await infra.destinations.load();
  };

  const removePanel = async (p: Json) => {
    const n = (idx.destinationsByPanel.get(p.id) || []).length;
    setBusy((x) => new Set(x).add(p.id));
    const ok = await removeEntity(infra.call, `/api/v1/admin/panels/${p.id}`, {
      toast,
      title: 'حذف پنل',
      help: { slug: 'panels', anchor: 'delete-panel' },
      done: `«${p.name}» حذف شد`,
      message: `«${p.name}» برای همیشه حذف شود؟${n ? ` ${num(n)} مقصد آن هم حذف می‌شود و` : ''} از بسته‌ها خارج می‌شود. پنل واقعی (سنایی/پاسارگارد) دست‌نخورده می‌ماند. اگر روی این پنل اکانت ساخته شده باشد حذف انجام نمی‌شود و باید آن را غیرفعال کنید.`,
    });
    if (alive.current)
      setBusy((x) => {
        const m = new Set(x);
        m.delete(p.id);
        return m;
      });
    if (ok) {
      setDrawer(null);
      setDestDrawer(null);
      await infra.reload();
    }
  };
  const removeDestination = async (s: Json) => {
    setDestBusy((x) => new Set(x).add(s.id));
    const ok = await removeEntity(infra.call, `/api/v1/admin/destinations/${s.id}`, {
      toast,
      title: 'حذف مقصد',
      help: { slug: 'panels', anchor: 'destination-drawer' },
      done: `«${s.name}» حذف شد`,
      message: `«${s.name}» برای همیشه حذف شود؟ اگر روی این مقصد اکانت ساخته شده باشد حذف انجام نمی‌شود و باید آن را غیرفعال کنید.`,
    });
    if (alive.current)
      setDestBusy((x) => {
        const m = new Set(x);
        m.delete(s.id);
        return m;
      });
    if (ok) {
      setDestDrawer(null);
      await infra.reload();
    }
  };

  // Two views of one screen: the technical connections, and the places accounts are sold on.
  const view = params.get('view') === 'destinations' ? 'destinations' : 'panels';
  const setView = (next: string) => replaceHash(next === 'destinations' ? '#/panels?view=destinations' : '#/panels');
  const counts = useMemo(() => countPanels(rows || []), [rows]);
  const cap = useMemo(() => capacityOf(allDestinations, idx), [allDestinations, idx]);
  const group: Json = groupF ? idx.groupById.get(groupF) : null;
  const groupPanels = useMemo(
    () => (group ? new Set(idx.membersOf(group).map((s: Json) => s.panel_id)) : null),
    [group, idx],
  );
  const productObj = productF ? (infra.products.rows || []).find((x) => x.code === productF) : null;
  const productPanels = productObj
    ? new Set(
        (idx.groupsByProduct.get(productObj.id) || [])
          .flatMap((g: Json) => idx.membersOf(g))
          .map((s: Json) => s.panel_id),
      )
    : null;
  const destinationsOf = (p: Json) => idx.destinationsByPanel.get(p.id) || [];
  const filtered = useMemo(
    () => filterPanels(rows || [], { filter, q, only, groupPanels, productPanels }, idx),
    [rows, filter, q, only, groupPanels, productF, idx, productObj],
  );
  const sorted = useMemo(() => sortPanels(filtered, sort, idx), [filtered, sort, idx]);
  const shown = sorted.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  const loading = rows === null || infra.loading;
  const editing = drawer && drawer !== 'add' ? (rows || []).find((p) => p.id === drawer) : null;
  const destPanel = destDrawer ? (rows || []).find((p) => p.id === destDrawer.panelId) : null;
  const destEditing = destDrawer?.destinationId ? allDestinations.find((s) => s.id === destDrawer.destinationId) : null;
  const locations = useMemo(
    () => [...new Set(allDestinations.map((s) => s.location).filter(Boolean))].sort(),
    [allDestinations],
  );
  const hasScope = only || groupF || productF;
  const clearScope = () => {
    setOnly('');
    setGroupF('');
    setProductF('');
    if (window.location.hash.includes('?')) replaceHash(window.location.hash.split('?')[0]);
  };

  return (
    <div className="space-y-5">
      <InfraChain current="panels" infra={infra} />
      <Segmented
        label="نمای صفحه"
        value={view}
        onChange={setView}
        options={[
          ['panels', 'پنل‌های متصل'],
          ['destinations', 'مقصدهای فروش'],
        ]}
      />
      {view === 'panels' && (
        <PanelsToolbar
          counts={counts}
          cap={cap}
          filter={filter}
          setFilter={setFilter}
          q={q}
          setQ={setQ}
          groups={infra.groups.rows || []}
          groupF={groupF}
          setGroupF={setGroupF}
          sort={sort}
          setSort={setSort}
          dense={dense}
          setDense={setDense}
          bulk={bulk}
          checkAll={checkAll}
          onAdd={() => setDrawer('add')}
          hasScope={!!hasScope}
          only={only}
          group={group}
          productObj={productObj}
          clearScope={clearScope}
        />
      )}

      {failed && (
        <ErrorBar onRetry={infra.reload}>
          <AlertTriangle size={16} />
          دریافت پنل‌ها ناموفق بود.
        </ErrorBar>
      )}

      {loading ? (
        <div className="space-y-4">
          {[0, 1].map((i) => (
            <div key={i} className="card skel h-56" />
          ))}
        </div>
      ) : view === 'destinations' ? (
        <DestinationsView
          rows={allDestinations}
          panelById={idx.panelById}
          bundlesOf={idx.groupsByDestination}
          busy={destBusy}
          onEdit={(d: Json) => setDestDrawer({ panelId: d.panel_id, destinationId: d.id })}
          onToggle={destToggle}
          onPanels={() => setView('panels')}
        />
      ) : !filtered.length ? (
        <Empty
          Icon={Server}
          title={counts.all ? 'پنلی با این فیلتر پیدا نشد' : 'هنوز پنلی اضافه نشده'}
          text={
            counts.all
              ? 'جستجو یا فیلتر را تغییر دهید.'
              : 'برای فروش اکانت، ابتدا یک پنل سنایی یا پاسارگارد به Core وصل کنید؛ سپس گروه‌ها یا اینباندهای قابل فروش آن را به‌عنوان مقصد ثبت کنید.'
          }
        >
          {!counts.all && (
            <button className="btn" onClick={() => setDrawer('add')}>
              <Plus size={16} />
              افزودن اولین پنل
            </button>
          )}
        </Empty>
      ) : (
        <>
          <div className="space-y-4">
            {shown.map((p) => (
              <PanelSection
                key={p.id}
                api={api}
                p={p}
                destinations={destinationsOf(p)}
                stat={idx.panelStat(p.id)}
                groups={idx.groupsByPanel.get(p.id) || []}
                busy={busy.has(p.id)}
                destBusy={destBusy}
                filtered={!!productF || !!q.trim()}
                dense={dense === 'dense'}
                onCheck={check}
                onEdit={(x: Json) => setDrawer(x.id)}
                onToggle={toggle}
                onDelete={removePanel}
                onDestDelete={removeDestination}
                onDestAdd={(x: Json) => setDestDrawer({ panelId: x.id, destinationId: null })}
                onDestEdit={(s: Json) => setDestDrawer({ panelId: s.panel_id, destinationId: s.id })}
                onDestToggle={destToggle}
                onWizard={setWizardFor}
              />
            ))}
          </div>
          <Paginator page={page} setPage={setPage} total={filtered.length} pageSize={PAGE_SIZE} />
        </>
      )}

      <PanelsOverlays
        api={api}
        toast={toast}
        infra={infra}
        idx={idx}
        drawer={drawer}
        setDrawer={setDrawer}
        editing={editing}
        busy={busy}
        save={save}
        toggle={toggle}
        removePanel={removePanel}
        detailFor={detailFor}
        setDetailFor={setDetailFor}
        destDrawer={destDrawer}
        setDestDrawer={setDestDrawer}
        destPanel={destPanel}
        destEditing={destEditing}
        locations={locations}
        destBusy={destBusy}
        destToggle={destToggle}
        removeDestination={removeDestination}
        wizardFor={wizardFor}
        setWizardFor={setWizardFor}
      />
    </div>
  );
}
