import { useEffect, useId } from 'react';
import { RefreshCw } from 'lucide-react';
import { Segmented } from '../../shared/kit.tsx';
import { digits } from '../../shared/kitFormat.ts';
import { Chips } from './panelUi.tsx';
import { GroupList, ManualEntry, Notice, TemplateList } from './GroupList.tsx';
import { previewRequest, usePanelPreview, type Api, type SavedPanel, type ScopeForm } from './panelPreview.ts';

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
            <button
              type="button"
              className="btn btn-g !py-1 !text-xs [@media(pointer:coarse)]:!min-h-9"
              disabled={!ready || loading}
              onClick={load}
            >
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
            <GroupList
              groups={data.groups}
              detailsAvailable={data.details_available}
              values={f.groups}
              onChange={set('groups')}
            />
          ) : (
            <TemplateList
              templates={data.templates}
              groups={data.groups}
              available={data.templates_available}
              values={f.tpl ? [Number(f.tpl)] : []}
              onChange={(ids) => set('tpl')(String(ids[0]))}
            />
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

        <ManualEntry>
          {byGroup ? (
            <div aria-label="شناسه گروه‌ها" role="group">
              <Chips values={f.groups} onChange={set('groups')} placeholder="شناسه را بنویسید و Enter بزنید" />
            </div>
          ) : (
            <input
              dir="ltr"
              inputMode="numeric"
              className="inp"
              aria-label="شناسه قالب کاربر"
              value={f.tpl}
              onChange={(e) => set('tpl')(digits(e.target.value))}
            />
          )}
        </ManualEntry>
      </div>
    </div>
  );
}
