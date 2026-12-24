import { useEffect, useId, useMemo, useState } from 'react';
import { AlertTriangle, ChevronDown, RefreshCw, Search, X } from 'lucide-react';
import { Segmented, num } from '../../shared/kit.tsx';
import { Chips } from './panelUi.tsx';
import {
  previewRequest,
  usePanelPreview,
  type Api,
  type Preview,
  type PreviewGroup,
  type SavedPanel,
  type ScopeForm,
} from './panelPreview.ts';

const Notice = ({ children }: { children: React.ReactNode }) => (
  <div className="flex items-start gap-2 rounded-lg bg-[var(--wnb)] p-3 text-xs leading-6 text-[var(--wn)]">
    <AlertTriangle size={15} className="mt-1 shrink-0" />
    <div className="min-w-0 flex-1">{children}</div>
  </div>
);

const Tag = ({ children }: { children: React.ReactNode }) => (
  <bdi dir="ltr" className="max-w-full truncate rounded-md bg-[var(--mb)] px-1.5 py-0.5 text-[10px] font-semibold">
    {children}
  </bdi>
);

/** The inbounds a new account would actually get: the union over the chosen, enabled groups. */
export function reachedInbounds(groups: PreviewGroup[], ids: number[]) {
  const tags = groups.filter((g) => ids.includes(g.id) && !g.disabled).flatMap((g) => g.inbound_tags || []);
  return [...new Set(tags)].sort();
}

function GroupRow({ group, on, onToggle }: { group: PreviewGroup; on: boolean; onToggle: () => void }) {
  const tags = group.inbound_tags;
  return (
    <li>
      <label
        className={`flex cursor-pointer items-start gap-3 px-3 py-2.5 transition ${on ? 'bg-[var(--acb)]' : 'hover:bg-[var(--sf2)]'}`}
      >
        <input type="checkbox" className="mt-1 h-4 w-4 shrink-0 accent-[var(--ac)]" checked={on} onChange={onToggle} />
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-2">
            <bdi className="truncate text-sm font-extrabold text-[var(--tx)]">{group.name}</bdi>
            <bdi dir="ltr" className="text-[11px] text-[var(--mu)]">
              #{group.id}
            </bdi>
            {group.disabled && (
              <span className="rounded-md bg-[var(--wnb)] px-1.5 py-0.5 text-[10px] font-bold text-[var(--wn)]">
                غیرفعال در پنل
              </span>
            )}
          </span>
          {tags && (
            <span className="mt-1.5 flex flex-wrap items-center gap-1 text-[var(--mu)]">
              {tags.slice(0, 4).map((t) => (
                <Tag key={t}>{t}</Tag>
              ))}
              {tags.length > 4 && <span className="text-[10px]">و {num(tags.length - 4)} مورد دیگر</span>}
              {!tags.length && <span className="text-[10px]">بدون inbound</span>}
            </span>
          )}
        </span>
        {group.total_users != null && (
          <span className="shrink-0 text-[11px] text-[var(--mu)]">{num(group.total_users)} کاربر</span>
        )}
      </label>
    </li>
  );
}

/** Choose groups by name. `values` are group ids; ids the panel does not list are reported, never dropped silently. */
export function GroupList({
  data,
  values,
  onChange,
}: {
  data: Preview;
  values: number[];
  onChange: (ids: number[]) => void;
}) {
  const [query, setQuery] = useState('');
  const groups = data.groups;
  const q = query.trim().toLowerCase().replace(/^#/, '');
  const shown = q ? groups.filter((g) => g.name.toLowerCase().includes(q) || String(g.id) === q) : groups;
  const chosen = groups.filter((g) => values.includes(g.id));
  const missing = values.filter((id) => !groups.some((g) => g.id === id));
  const off = chosen.filter((g) => g.disabled);
  const inbounds = useMemo(() => reachedInbounds(groups, values), [groups, values]);
  const toggle = (id: number) => onChange(values.includes(id) ? values.filter((x) => x !== id) : [...values, id]);
  const without = (ids: number[]) => onChange(values.filter((x) => !ids.includes(x)));

  if (!groups.length && !missing.length)
    return (
      <p className="rounded-xl border border-dashed border-[var(--ln)] p-4 text-center text-xs leading-6 text-[var(--mu)]">
        این پنل هنوز گروهی ندارد. در پاسارگارد از بخش Groups یک گروه بسازید و «دریافت دوباره» را بزنید.
      </p>
    );
  return (
    <div className="space-y-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-[10rem] flex-1">
          <Search size={14} className="absolute top-1/2 right-3 -translate-y-1/2 text-[var(--mu)]" />
          <input
            type="search"
            className="inp w-full !pr-9"
            aria-label="جست‌وجوی گروه"
            placeholder="جست‌وجوی نام یا شناسه"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
        <button
          type="button"
          className="btn btn-g !py-1.5 !text-xs"
          disabled={!shown.some((g) => !g.disabled && !values.includes(g.id))}
          onClick={() => onChange([...new Set([...values, ...shown.filter((g) => !g.disabled).map((g) => g.id)])])}
        >
          انتخاب همه
        </button>
        <button
          type="button"
          className="btn btn-g !py-1.5 !text-xs"
          disabled={!values.length}
          onClick={() => onChange([])}
        >
          هیچ‌کدام
        </button>
      </div>

      <ul
        aria-label="گروه‌های پنل"
        className="max-h-80 divide-y divide-[var(--ln)] overflow-y-auto rounded-xl border border-[var(--ln)]"
      >
        {shown.map((g) => (
          <GroupRow key={g.id} group={g} on={values.includes(g.id)} onToggle={() => toggle(g.id)} />
        ))}
        {!shown.length && <li className="p-4 text-center text-xs text-[var(--mu)]">گروهی با این نام پیدا نشد.</li>}
      </ul>

      <div className="rounded-xl bg-[var(--sf2)] p-3" aria-live="polite">
        {values.length ? (
          <>
            <div className="flex flex-wrap items-center gap-1.5">
              <b className="text-xs">{num(values.length)} گروه انتخاب شده</b>
              {chosen.map((g) => (
                <button
                  key={g.id}
                  type="button"
                  className="inline-flex max-w-full items-center gap-1 rounded-full border border-[var(--ac)] px-2.5 py-0.5 text-xs font-bold"
                  aria-label={`حذف گروه ${g.name}`}
                  onClick={() => without([g.id])}
                >
                  <bdi className="truncate">{g.name}</bdi>
                  <X size={12} />
                </button>
              ))}
            </div>
            {data.details_available && (
              <div className="mt-2.5 border-t border-[var(--ln)] pt-2.5 text-[11px] leading-5 text-[var(--mu)]">
                {inbounds.length ? (
                  <>
                    <span>اکانت‌های جدید به این {num(inbounds.length)} inbound دسترسی می‌گیرند:</span>
                    <span className="mt-1.5 flex flex-wrap gap-1">
                      {inbounds.map((t) => (
                        <Tag key={t}>{t}</Tag>
                      ))}
                    </span>
                  </>
                ) : (
                  <span className="text-[var(--wn)]">
                    این انتخاب هیچ inbound فعالی ندارد؛ اکانت ساخته‌شده سرویسی نمی‌گیرد.
                  </span>
                )}
              </div>
            )}
          </>
        ) : (
          <p className="text-xs text-[var(--mu)]">هنوز گروهی انتخاب نشده است.</p>
        )}
      </div>

      {missing.length > 0 && (
        <Notice>
          این شناسه‌ها روی پنل پیدا نشدند: <bdi dir="ltr">{missing.map((id) => `#${id}`).join(', ')}</bdi>{' '}
          <button type="button" className="font-bold underline" onClick={() => without(missing)}>
            حذف از انتخاب
          </button>
        </Notice>
      )}
      {off.length > 0 && <Notice>گروه غیرفعال انتخاب شده است؛ تا فعال نشود اکانت از آن سرویس نمی‌گیرد.</Notice>}
      {!data.details_available && (
        <p className="text-[11px] leading-5 text-[var(--mu)]">
          نقش این حساب فقط اجازه‌ی دیدن نام گروه‌ها را دارد؛ وضعیت، تعداد کاربر و inboundها نمایش داده نمی‌شود.
        </p>
      )}
    </div>
  );
}

function TemplateList({ data, value, onChange }: { data: Preview; value: string; onChange: (v: string) => void }) {
  const name = useId();
  const names = (ids: number[]) => ids.map((id) => data.groups.find((g) => g.id === id)?.name || `#${id}`).join('، ');
  if (!data.templates_available)
    return <Notice>این حساب اجازه‌ی دیدن قالب‌ها را ندارد؛ شناسه‌ی قالب را دستی وارد کنید.</Notice>;
  if (!data.templates.length)
    return (
      <p className="rounded-xl border border-dashed border-[var(--ln)] p-4 text-center text-xs leading-6 text-[var(--mu)]">
        این پنل هنوز قالب کاربر (User Template) ندارد.
      </p>
    );
  return (
    <div
      role="radiogroup"
      aria-label="قالب‌های پنل"
      className="max-h-80 divide-y divide-[var(--ln)] overflow-y-auto rounded-xl border border-[var(--ln)]"
    >
      {data.templates.map((t) => {
        const on = value === String(t.id);
        return (
          <label
            key={t.id}
            className={`flex cursor-pointer items-start gap-3 px-3 py-2.5 ${on ? 'bg-[var(--acb)]' : 'hover:bg-[var(--sf2)]'}`}
          >
            <input
              type="radio"
              name={name}
              className="mt-1 h-4 w-4 shrink-0 accent-[var(--ac)]"
              checked={on}
              onChange={() => onChange(String(t.id))}
            />
            <span className="min-w-0">
              <span className="flex flex-wrap items-center gap-2">
                <bdi className="truncate text-sm font-extrabold text-[var(--tx)]">{t.name}</bdi>
                <bdi dir="ltr" className="text-[11px] text-[var(--mu)]">
                  #{t.id}
                </bdi>
                {t.disabled && <span className="text-[10px] font-bold text-[var(--wn)]">غیرفعال در پنل</span>}
              </span>
              {!!t.group_ids?.length && (
                <span className="mt-1 block text-[11px] text-[var(--mu)]">گروه‌ها: {names(t.group_ids)}</span>
              )}
            </span>
          </label>
        );
      })}
    </div>
  );
}

/**
 * The PasarGuard part of the add / edit panel form: read the panel's groups and templates by name and tick them.
 * Typing ids stays possible (a panel that is down must never block saving).
 */
export function PasarguardScope({
  api,
  panel,
  f,
  withCreds,
  set,
  error,
}: {
  api?: Api;
  panel?: SavedPanel;
  f: ScopeForm;
  withCreds: boolean;
  set: (k: 'scope' | 'groups' | 'tpl') => (v: unknown) => void;
  error?: string;
}) {
  const request = previewRequest(f, withCreds, panel);
  const { data, loading, error: failed, ready, stale, load } = usePanelPreview(api, request);
  const [manual, setManual] = useState(false);
  const title = useId();
  const byGroup = f.scope === 'groups';

  // Editing: the connection is already stored, so show names without asking for a click.
  useEffect(() => {
    if (panel && !withCreds) load();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once per opened drawer; later edits mark the list stale instead
  }, []);

  return (
    <div className="space-y-3">
      <Segmented
        label="محدوده"
        value={f.scope}
        onChange={set('scope')}
        options={[
          ['groups', 'گروه‌ها'],
          ['template', 'قالب کاربر'],
        ]}
      />
      <div role="group" aria-labelledby={title} className="space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <b id={title} className="text-xs text-[var(--mu)]">
            {byGroup ? 'گروه‌هایی که اکانت روی آن‌ها ساخته می‌شود' : 'قالبی که اکانت از آن ساخته می‌شود'}
          </b>
          {data && (
            <button type="button" className="btn btn-g !py-1 !text-xs" disabled={!ready || loading} onClick={load}>
              <RefreshCw size={13} className={loading ? 'animate-spin' : ''} />
              دریافت دوباره
            </button>
          )}
        </div>

        {!data && !loading && !failed && (
          <div className="rounded-xl border border-dashed border-[var(--ln)] p-4 text-center">
            <p className="text-xs leading-6 text-[var(--mu)]">
              {ready
                ? 'نام گروه‌ها را از خود پنل بخوانید و هر کدام را خواستید انتخاب کنید.'
                : 'برای دریافت گروه‌ها، آدرس پنل و API Key (یا نام کاربری و رمز عبور) را کامل کنید.'}
            </p>
            <button type="button" className="btn mt-3 !text-sm" disabled={!ready} onClick={load}>
              <RefreshCw size={14} />
              دریافت گروه‌ها از پنل
            </button>
          </div>
        )}
        {loading && !data && (
          <div role="status" aria-label="در حال خواندن از پنل" className="space-y-2">
            <div className="skel h-12" />
            <div className="skel h-12" />
            <div className="skel h-12" />
          </div>
        )}
        {failed && !loading && (
          <Notice>
            {failed}{' '}
            <button type="button" className="font-bold underline" disabled={!ready} onClick={load}>
              تلاش دوباره
            </button>
          </Notice>
        )}
        {stale && data && !loading && (
          <Notice>
            آدرس یا اعتبارنامه تغییر کرده است؛ برای فهرست تازه «دریافت دوباره» را بزنید. انتخاب شما حفظ می‌شود.
          </Notice>
        )}

        {data &&
          (byGroup ? (
            <GroupList data={data} values={f.groups} onChange={set('groups')} />
          ) : (
            <TemplateList data={data} value={f.tpl} onChange={set('tpl')} />
          ))}
        {!data && (byGroup ? f.groups.length > 0 : !!f.tpl) && (
          <p className="text-[11px] text-[var(--mu)]">
            انتخاب فعلی:{' '}
            <bdi dir="ltr">{byGroup ? f.groups.map((id: number) => `#${id}`).join(', ') : `#${f.tpl}`}</bdi>
          </p>
        )}
        {error && (
          <p role="alert" className="text-[11px] leading-5 text-[var(--bd)]">
            {error}
          </p>
        )}

        <button
          type="button"
          className="flex items-center gap-1.5 text-[11px] font-bold text-[var(--mu)]"
          aria-expanded={manual}
          onClick={() => setManual(!manual)}
        >
          <ChevronDown size={13} className={manual ? '' : 'rotate-90'} />
          ورود دستی شناسه
        </button>
        {manual &&
          (byGroup ? (
            <div aria-label="شناسه گروه‌ها" role="group">
              <Chips values={f.groups} onChange={set('groups')} placeholder="شناسه را بنویسید و Enter بزنید" />
            </div>
          ) : (
            <input
              dir="ltr"
              inputMode="numeric"
              className="inp w-full"
              aria-label="شناسه قالب کاربر"
              value={f.tpl}
              onChange={(e) => set('tpl')(e.target.value.replace(/\D/g, ''))}
            />
          ))}
      </div>
    </div>
  );
}
