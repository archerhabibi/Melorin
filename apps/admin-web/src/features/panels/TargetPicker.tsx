import { useEffect, useMemo, useState } from 'react';
import { AlertTriangle, Layers, RefreshCw, Wand2 } from 'lucide-react';
import { typedClient } from '../../api/api.ts';
import { Drawer, Field, NumInput, Section, Segmented, Toggle, errText, num, tint } from '../../shared/kit.tsx';
import { digits } from '../../shared/kitFormat.ts';
import { capacityLabel } from './targets.ts';
import { GroupList, ManualEntry, TemplateList } from './GroupList.tsx';
import { Chips } from './panelUi.tsx';
import type { Json, Toast } from '../../shared/types.ts';

/** GET /admin/panels/{id}/targets once per panel; `reload` re-asks (the panel may have new groups). */
export function usePanelTargets(api: Json, panelId: Json) {
  const [st, setSt] = useState<{ loading: boolean; data: Json; error: string }>({
    loading: !!panelId,
    data: null,
    error: '',
  });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    if (!panelId) return undefined;
    let live = true;
    setSt((x) => ({ ...x, loading: true, error: '' }));
    typedClient(api.base)
      .get('/api/v1/admin/panels/{panel_id}/targets', { params: { path: { panel_id: panelId } } })
      .then(async ({ response: r, data, error }) => {
        if (!live) return;
        if (r.ok) setSt({ loading: false, data: data as never, error: '' });
        else
          setSt({
            loading: false,
            data: null,
            error: await errText({ json: async () => error }, 'فهرست مقصدها از پنل خوانده نشد'),
          });
      })
      .catch(() => live && setSt({ loading: false, data: null, error: 'ارتباط با سرور برقرار نشد' }));
    return () => {
      live = false;
    };
  }, [api.base, panelId, tick]);
  return { ...st, reload: () => setTick((t) => t + 1) };
}

const Chip = ({
  on,
  dim,
  onClick,
  title,
  sub,
  usedBy,
}: {
  on?: Json;
  dim?: Json;
  onClick?: Json;
  title?: Json;
  sub?: Json;
  usedBy?: Json;
}) => (
  <button
    type="button"
    aria-pressed={on}
    onClick={onClick}
    className={`rounded-xl border px-3 py-2 text-right text-xs transition ${on ? 'border-[var(--ac)] bg-[var(--sf)] font-bold ring-2 ring-[color-mix(in_srgb,var(--ac)_22%,transparent)]' : 'border-[var(--ln)] bg-[var(--sf2)] hover:border-[var(--mu)]'} ${dim ? 'opacity-60' : ''}`}
  >
    <span className="block">{title}</span>
    {sub && (
      <span dir="ltr" className="block text-right text-[10px] text-[var(--mu)]">
        {sub}
      </span>
    )}
    {usedBy?.length > 0 && (
      <span className="block text-[10px] text-[var(--wn)]">
        در «{usedBy[0].name}»{usedBy.length > 1 ? ` و ${num(usedBy.length - 1)} مورد دیگر` : ''}
      </span>
    )}
  </button>
);

/**
 * Choose the ONE panel object a destination creates accounts on: a group or a user template (PasarGuard), or an inbound
 * (Sanaei). `value` is the target object, null while nothing is chosen.
 */
export function TargetPicker({
  api,
  panel,
  value,
  onChange,
  note,
}: {
  api?: Json;
  panel?: Json;
  value?: Json;
  onChange?: Json;
  /** A line under the choice that can name things from the panel's listing (null until it is read). */
  note?: (listing: Json) => React.ReactNode;
}) {
  const { loading, data, error, reload } = usePanelTargets(api, panel?.id);
  const sanaei = panel?.kind === 'sanaei';
  const [mode, setTab] = useState(() => (value?.user_template_id != null ? 'template' : 'set'));
  const ids: number[] = value?.group_ids || value?.inbound_ids || [];
  const setIds = (next: number[]) => {
    // the newest choice wins: a destination is one object, never a set
    const added = next.filter((x) => !ids.includes(x));
    const one = (added.length ? added : next).slice(-1);
    onChange(one.length ? (sanaei ? { inbound_ids: one } : { group_ids: one }) : null);
  };
  const pickTemplate = (id: number) =>
    onChange(id ? { user_template_id: id, ...(value?.limits_from ? { limits_from: value.limits_from } : {}) } : null);
  const setMode = (m: Json) => {
    if (m === mode) return; // clicking the tab that is already open must not empty what was chosen in it
    setTab(m);
    onChange(null);
  };
  return (
    <div className="space-y-3">
      {!sanaei && (
        <Segmented
          label="نوع مقصد"
          value={mode}
          onChange={setMode}
          options={[
            ['set', 'گروه'],
            ['template', 'تمپلیت'],
          ]}
        />
      )}
      {loading && <div className="skel h-16" />}
      {error && (
        <p className="flex items-start gap-2 rounded-lg bg-[var(--wnb)] p-3 text-xs leading-6 text-[var(--wn)]">
          <AlertTriangle size={15} className="mt-1 shrink-0" />
          <span>
            {error}. می‌توانید شناسه را دستی وارد کنید؛ ذخیره مسدود نمی‌شود.{' '}
            <button type="button" className="font-bold underline" onClick={reload}>
              تلاش دوباره
            </button>
          </span>
        </p>
      )}
      {mode === 'set' && data && !sanaei && (
        <GroupList
          groups={data.groups || []}
          detailsAvailable={data.details_available}
          values={ids}
          onChange={setIds}
          single
        />
      )}
      {mode === 'set' && data && sanaei && (
        <div className="flex flex-wrap gap-2">
          {(data.inbounds || []).map((r: Json) => (
            <Chip
              key={r.id}
              on={ids.includes(r.id)}
              dim={r.enabled === false}
              onClick={() => setIds([r.id])}
              title={r.name || r.remark || `#${r.id}`}
              sub={r.protocol ? `${r.protocol}:${r.port}` : `#${r.id}`}
              usedBy={r.used_by}
            />
          ))}
          {!data.inbounds?.length && <p className="text-xs text-[var(--mu)]">پنل موردی برای انتخاب برنگرداند.</p>}
        </div>
      )}
      {mode === 'template' && data && (
        <>
          <TemplateList
            templates={data.templates || []}
            groups={data.groups || []}
            available={data.templates_available}
            values={value?.user_template_id ? [value.user_template_id] : []}
            onChange={(picked) => pickTemplate(picked[0])}
          />
          {value?.user_template_id != null && (
            <>
              <Segmented
                label="حجم و مدت از"
                value={value?.limits_from || 'product'}
                onChange={(v: Json) =>
                  onChange({
                    user_template_id: value.user_template_id,
                    ...(v === 'template' ? { limits_from: v } : {}),
                  })
                }
                options={[
                  ['product', 'پکیج فروش (پیشنهادی)'],
                  ['template', 'خود تمپلیت'],
                ]}
              />
              <p className="text-[11px] leading-5 text-[var(--mu)]">
                با «پکیج فروش» یک تمپلیت برای همه‌ی پلن‌ها کافی است؛ حجم و مدت پکیج بلافاصله بعد از ساخت اعمال می‌شود.
              </p>
            </>
          )}
        </>
      )}
      {mode === 'set' && (
        <ManualEntry>
          <div role="group" aria-label={sanaei ? 'شناسه اینباند' : 'شناسه گروه'}>
            <Chips values={ids} onChange={setIds} placeholder="شناسه را بنویسید و Enter بزنید" />
          </div>
        </ManualEntry>
      )}
      {mode === 'template' && (
        <ManualEntry>
          <input
            dir="ltr"
            inputMode="numeric"
            className="inp"
            aria-label="شناسه قالب کاربر"
            value={value?.user_template_id || ''}
            onChange={(e) => pickTemplate(Number(digits(e.target.value)))}
          />
        </ManualEntry>
      )}
      {note?.(data)}
    </div>
  );
}

/**
 * Wizard (and "sync with panel"): tick several groups / templates / inbounds, one destination is created for each
 * (POST /admin/panels/{id}/destinations/from-targets). Targets that already have a destination are marked and skipped.
 */
export function TargetWizard({
  api,
  panel,
  toast,
  onClose,
  onDone,
}: {
  api?: Json;
  panel?: Json;
  toast: Toast;
  onClose?: Json;
  onDone?: Json;
}) {
  const { loading, data, error, reload } = usePanelTargets(api, panel.id);
  const sanaei = panel.kind === 'sanaei';
  const [kind, setKind] = useState(sanaei ? 'inbound' : 'group');
  const [picked, setPicked] = useState<number[]>([]);
  const [cap, setCap] = useState('');
  const [allowTest, setAllowTest] = useState(true);
  const [limitsFrom, setLimitsFrom] = useState('product');
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState('');
  const rows = useMemo(
    () => (kind === 'group' ? data?.groups : kind === 'template' ? data?.templates : data?.inbounds) || [],
    [data, kind],
  );
  useEffect(() => setPicked([]), [kind]);
  const free = rows.filter((r: Json) => !r.used_by?.length);
  const capacity = Number(cap || data?.capacity_default || 500);
  const toggle = (id: Json) => setPicked((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id]));
  const run = async () => {
    setBusy(true);
    setMsg('');
    try {
      const body = {
        kind,
        ids: picked,
        capacity,
        allow_test: allowTest,
        ...(kind === 'template' ? { limits_from: limitsFrom } : {}),
      };
      const {
        response: r,
        data,
        error,
      } = await typedClient(api.base).post('/api/v1/admin/panels/{panel_id}/destinations/from-targets', {
        params: { path: { panel_id: panel.id } },
        body,
      });
      if (!r.ok) return setMsg(await errText({ json: async () => error }, 'ساخت مقصدها ناموفق بود'));
      const out = data as { created: unknown[]; skipped: unknown[] };
      toast(
        `${num(out.created.length)} مقصد ساخته شد${out.skipped.length ? ` · ${num(out.skipped.length)} مورد قبلاً وجود داشت` : ''}`,
      );
      await onDone();
      onClose();
    } catch {
      setMsg('ارتباط با سرور برقرار نشد');
    } finally {
      setBusy(false);
    }
  };
  return (
    <Drawer
      help={{ slug: 'panels', anchor: 'target-wizard' }}
      title="ساخت مقصد از روی انتخاب‌ها"
      subtitle={`روی پنل «${panel.name}»`}
      icon={
        <span className="grid h-11 w-11 shrink-0 place-items-center rounded-xl" style={tint('in')}>
          <Wand2 size={20} />
        </span>
      }
      dirty={picked.length > 0}
      busy={busy}
      error={msg}
      onClose={onClose}
      footer={
        <button className="btn" disabled={busy || !picked.length} onClick={run}>
          {busy ? <RefreshCw size={15} className="animate-spin" /> : <Layers size={15} />}ساخت {num(picked.length)} مقصد
        </button>
      }
    >
      <Section
        title="مقصدهای پنل"
        hint="هرکدام یک مقصد جدا با ظرفیت خودش می‌شود؛ مواردی که قبلاً مقصد دارند علامت خورده‌اند."
      >
        {!sanaei && (
          <Segmented
            label="نوع"
            value={kind}
            onChange={setKind}
            options={[
              ['group', 'گروه‌ها'],
              ['template', 'تمپلیت‌ها'],
            ]}
          />
        )}
        {loading && <div className="skel h-20" />}
        {error && (
          <p className="text-xs text-[var(--wn)]">
            {error}{' '}
            <button className="font-bold underline" onClick={reload}>
              تلاش دوباره
            </button>
          </p>
        )}
        {data && (
          <>
            {kind !== 'group' && (
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <button type="button" className="btn btn-g" onClick={() => setPicked(free.map((r: Json) => r.id))}>
                  انتخاب همه‌ی بدون مقصد ({num(free.length)})
                </button>
                <button type="button" className="btn btn-g" onClick={() => setPicked([])}>
                  هیچ‌کدام
                </button>
              </div>
            )}
            {kind === 'group' && (
              <GroupList
                groups={data.groups || []}
                detailsAvailable={data.details_available}
                values={picked}
                onChange={setPicked}
                reach={false}
                selectAll="انتخاب همه‌ی بدون مقصد"
                eligible={(g) => !g.disabled && !g.used_by?.length}
              />
            )}
            {kind === 'template' && (
              <TemplateList
                templates={data.templates || []}
                groups={data.groups || []}
                available={data.templates_available}
                values={picked}
                onChange={setPicked}
                multiple
              />
            )}
            {kind === 'inbound' && (
              <div className="flex flex-wrap gap-2">
                {rows.map((r: Json) => (
                  <Chip
                    key={r.id}
                    on={picked.includes(r.id)}
                    dim={r.enabled === false || !!r.used_by?.length}
                    onClick={() => toggle(r.id)}
                    title={r.name || r.remark || `#${r.id}`}
                    sub={r.protocol ? `${r.protocol}:${r.port}` : `#${r.id}`}
                    usedBy={r.used_by}
                  />
                ))}
              </div>
            )}
          </>
        )}
      </Section>
      <Section title="تنظیمات مشترک">
        <Field
          label={capacityLabel(
            panel.kind,
            kind === 'template'
              ? { user_template_id: 0 }
              : kind === 'inbound'
                ? { inbound_ids: [] }
                : { group_ids: [] },
          )}
          hint="برای همه‌ی مقصدهای ساخته‌شده؛ بعداً برای هرکدام قابل ویرایش است."
        >
          <NumInput value={cap} onChange={setCap} suffix="اکانت" placeholder={String(data?.capacity_default || 500)} />
        </Field>
        <Toggle checked={allowTest} onChange={setAllowTest} label="اکانت تست روی این مقصدها مجاز باشد" />
        {kind === 'template' && (
          <Segmented
            label="حجم و مدت از"
            value={limitsFrom}
            onChange={setLimitsFrom}
            options={[
              ['product', 'پکیج فروش'],
              ['template', 'خود تمپلیت'],
            ]}
          />
        )}
      </Section>
    </Drawer>
  );
}
