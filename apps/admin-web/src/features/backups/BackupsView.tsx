// «پشتیبان‌گیری»: the owner's view of the backup engine (melorin.backup). It lists the backups on the server, edits the schedule and
// retention, queues «back up now», checks a backup's checksum, pins it, and (after the password again) downloads or deletes it.
// Restoring is deliberately NOT here: it replaces the database this very API is connected to, so it is a CLI command on the server
// (`melorin restore`); the last section says so and shows the command.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Clock,
  DatabaseBackup,
  Download,
  HardDrive,
  KeyRound,
  Pin,
  PinOff,
  Play,
  Plus,
  RotateCcw,
  Save,
  ShieldCheck,
  Terminal,
  Trash2,
  TriangleAlert,
  X,
} from 'lucide-react';
import { API_BASE, errorMessage, typedClient } from '../../api/api.ts';
import { CopyButton, Drawer, ErrorBar, Field, KpiBar, Section, Stat, Switch } from '../../shared/kit.tsx';
import { PasswordInput, dt } from '../../shared/ui.tsx';
import { HelpButton } from '../../help/HelpButton.tsx';
import type { Toast } from '../../shared/types.ts';
import {
  DEFAULT_TIME,
  KEEP_MIN_RANGE,
  KEY_COMMAND,
  KEY_COPY_COMMAND,
  KEY_PATH,
  EXPORT_COMMAND,
  MOVE_COMMAND,
  MAX_TIMES,
  RESTORE_STATUS_COMMAND,
  RETENTION_RANGE,
  STALE_HOURS,
  ageHours,
  ageText,
  formatBytes,
  hasPendingRun,
  keepsLess,
  kindLabel,
  newestPresent,
  policyProblem,
  restoreCommand,
  runStatus,
  sameDraft,
  toDraft,
  toPolicyPayload,
} from './backups.ts';
import type { BackupItem, BackupOverview, PolicyDraft } from './backups.ts';

const LIST = '/api/v1/admin/backups' as const;
const POLL_MS = 4000;
const fa = (n: number) => n.toLocaleString('fa-IR');
const EMPTY_DRAFT: PolicyDraft = { enabled: true, times: [DEFAULT_TIME], retention_days: '30', keep_min: '7' };

type Ask = { kind: 'delete' | 'download' | 'unpin'; item: BackupItem } | { kind: 'policy' } | null;
/** What the password step asks about, per kind. */
const ASK_TEXT = {
  delete: {
    title: 'حذف پشتیبان',
    action: 'حذف برای همیشه',
    Icon: Trash2,
    body: 'این فایل پشتیبان برای همیشه پاک می‌شود و برگشتی ندارد. اگر پشتیبان سنجاق‌شده باشد، اول باید سنجاقش را بردارید.',
  },
  download: {
    title: 'دانلود پشتیبان',
    action: 'ساخت پیوند دانلود',
    Icon: Download,
    body: 'فایل پشتیبان رمزشده است و بدون کلید خصوصی age خوانده نمی‌شود، ولی دیتابیس و فایل‌های مشتریان داخل آن است؛ آن را جای امن نگه دارید. پیوند حدود یک دقیقه اعتبار دارد و فقط یک‌بار کار می‌کند.',
  },
  unpin: {
    title: 'برداشتن سنجاق پشتیبان',
    action: 'برداشتن سنجاق',
    Icon: PinOff,
    body: 'بعد از برداشتن سنجاق، اگر این پشتیبان از مدت نگهداری قدیمی‌تر باشد، در اجرای بعدی خودکار پاک می‌شود.',
  },
  policy: {
    title: 'تأیید تغییر نگهداشت',
    action: 'تأیید و ذخیره',
    Icon: Save,
    body: 'این تغییر از مدت یا تعداد نگهداری کم می‌کند یا پشتیبان‌گیری خودکار را خاموش می‌کند؛ پشتیبان‌های قدیمی ممکن است برای همیشه پاک شوند.',
  },
} as const;

/** A browser download cannot send the bearer token, so it goes through the signed one-time link: the page just navigates to it. */
const goTo = (url: string) => window.location.assign(url);

export default function BackupsView({
  api,
  toast,
  navigate = goTo,
}: {
  api?: { base?: string };
  toast: Toast;
  /** Where a download link is opened; tests replace it (jsdom cannot navigate). */
  navigate?: (url: string) => void;
}) {
  const base = api?.base ?? API_BASE;
  const client = useMemo(() => typedClient(base), [base]);
  const [data, setData] = useState<BackupOverview | null>(null);
  const [failed, setFailed] = useState(false);
  const [saved, setSaved] = useState<PolicyDraft>(EMPTY_DRAFT);
  const [draft, setDraft] = useState<PolicyDraft>(EMPTY_DRAFT);
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [ask, setAsk] = useState<Ask>(null);
  const draftRef = useRef(draft);
  draftRef.current = draft;
  const savedRef = useRef(saved);
  savedRef.current = saved;

  /** Reload the overview. The policy editor is only refreshed when the admin has no unsaved edit in it. */
  const load = useCallback(async () => {
    try {
      const { data: d } = await client.get(LIST);
      if (!d) throw new Error('load');
      setData(d);
      setFailed(false);
      const fresh = toDraft(d.policy);
      if (sameDraft(draftRef.current, savedRef.current)) setDraft(fresh);
      setSaved(fresh);
    } catch {
      setFailed(true);
    }
  }, [client]);
  useEffect(() => {
    load();
  }, [load]);

  const pending = data ? hasPendingRun(data.runs) : false;
  useEffect(() => {
    if (!pending) return undefined;
    const t = setInterval(load, POLL_MS);
    return () => clearInterval(t);
  }, [pending, load]);

  const dirty = !sameDraft(draft, saved);
  const problem = policyProblem(draft);

  /** Returns '' on success, or the message to show (in the page, or in the password drawer). */
  const putPolicy = async (password?: string): Promise<string> => {
    const { data: d, error: e } = await client.put('/api/v1/admin/backups/policy', {
      body: { ...toPolicyPayload(draft), ...(password ? { password } : {}) },
    });
    if (!d) return errorMessage(e, 'ذخیرهٔ زمان‌بندی ناموفق بود');
    const fresh = toDraft(d);
    setSaved(fresh);
    setDraft(fresh);
    toast(d.enabled ? 'زمان‌بندی ذخیره شد' : 'زمان‌بندی ذخیره شد (پشتیبان‌گیری خودکار خاموش است)');
    load();
    return '';
  };

  const savePolicy = async () => {
    setError('');
    if (keepsLess(saved, draft)) return setAsk({ kind: 'policy' });
    setBusy('policy');
    try {
      setError(await putPolicy());
    } catch {
      setError('ارتباط با سرور برقرار نشد');
    } finally {
      setBusy('');
    }
  };

  const runNow = async () => {
    setError('');
    setBusy('run');
    try {
      const { response, error: e } = await client.post('/api/v1/admin/backups/run', {
        body: note.trim() ? { note: note.trim() } : {},
      });
      if (!response.ok) return setError(errorMessage(e, 'ثبت درخواست پشتیبان‌گیری ناموفق بود'));
      setNote('');
      toast('درخواست ثبت شد؛ سرویس پشتیبان‌گیری آن را اجرا می‌کند');
      load();
    } catch {
      setError('ارتباط با سرور برقرار نشد');
    } finally {
      setBusy('');
    }
  };

  const verify = async (item: BackupItem) => {
    setError('');
    setBusy(`verify:${item.name}`);
    try {
      const { data: d, error: e } = await client.post('/api/v1/admin/backups/{name}/verify', {
        params: { path: { name: item.name } },
      });
      if (!d) return setError(errorMessage(e, 'بررسی پشتیبان ناموفق بود'));
      toast(d.ok ? 'فایل سالم است (checksum درست است)' : `فایل مشکل دارد: ${d.error ?? 'نامشخص'}`);
    } catch {
      setError('ارتباط با سرور برقرار نشد');
    } finally {
      setBusy('');
    }
  };

  const pin = async (item: BackupItem) => {
    setError('');
    if (item.pinned) return setAsk({ kind: 'unpin', item }); // releasing a protected copy needs the password
    setBusy(`pin:${item.name}`);
    try {
      const { response, error: e } = await client.post('/api/v1/admin/backups/{name}/pin', {
        params: { path: { name: item.name } },
        body: { pinned: true },
      });
      if (!response.ok) return setError(errorMessage(e, 'تغییر سنجاق ناموفق بود'));
      toast('سنجاق شد؛ نگهداشت خودکار آن را پاک نمی‌کند');
      load();
    } catch {
      setError('ارتباط با سرور برقرار نشد');
    } finally {
      setBusy('');
    }
  };

  /** The password step. Returns '' on success, or the message to show in the drawer. */
  const submitAsk = async (password: string): Promise<string> => {
    if (!ask) return '';
    try {
      if (ask.kind === 'policy') {
        const message = await putPolicy(password);
        if (message) return message;
        setAsk(null);
        return '';
      }
      const { name } = ask.item;
      if (ask.kind === 'unpin') {
        const { response, error: e } = await client.post('/api/v1/admin/backups/{name}/pin', {
          params: { path: { name } },
          body: { pinned: false, password },
        });
        if (!response.ok) return errorMessage(e, 'برداشتن سنجاق ناموفق بود');
        toast('سنجاق برداشته شد');
      } else if (ask.kind === 'delete') {
        const { response, error: e } = await client.post('/api/v1/admin/backups/{name}/delete', {
          params: { path: { name } },
          body: { password },
        });
        if (!response.ok) return errorMessage(e, 'حذف ناموفق بود');
        toast('پشتیبان حذف شد');
      } else {
        const { data: d, error: e } = await client.post('/api/v1/admin/backups/{name}/download-link', {
          params: { path: { name } },
          body: { password },
        });
        if (!d) return errorMessage(e, 'ساخت پیوند دانلود ناموفق بود');
        // The link is a signed, one-time ticket (a browser download cannot send the bearer token).
        navigate(`${base}${d.url}`);
        toast(`دانلود شروع شد؛ پیوند ${fa(Math.round(d.expires_in / 60))} دقیقه اعتبار دارد و یک‌بار مصرف است`);
      }
      setAsk(null);
      load();
      return '';
    } catch {
      return 'ارتباط با سرور برقرار نشد';
    }
  };

  if (failed && !data) return <ErrorBar onRetry={load}>دریافت وضعیت پشتیبان‌گیری ناموفق بود.</ErrorBar>;
  if (!data) return <div className="card p-6 text-sm text-[var(--mu)]">در حال بارگذاری…</div>;

  const newest = newestPresent(data.items);
  const age = newest ? ageHours(newest.created_at) : null;
  const stale = age === null || age > STALE_HOURS;
  const total = data.used_bytes + data.free_bytes;

  return (
    <div className="space-y-5">
      <div className="flex justify-end">
        <HelpButton label="راهنمای این صفحه" />
      </div>

      {!data.service_alive && (
        <Banner tone="bd" Icon={TriangleAlert}>
          سرویس پشتیبان‌گیری پاسخ نمی‌دهد. تا برگردد، نه پشتیبان خودکار گرفته می‌شود و نه «همین حالا» اجرا می‌شود. روی
          سرور <code dir="ltr">melorin status</code> را ببینید.
        </Banner>
      )}
      {data.restore_pending && (
        <Banner tone="wn" Icon={TriangleAlert}>
          یک بازگردانی نیمه‌کاره روی سرور هست. روی سرور <code dir="ltr">{RESTORE_STATUS_COMMAND}</code> را اجرا کنید و
          طبق پیام آن ادامه دهید.
        </Banner>
      )}

      <KpiBar cols={4}>
        <Stat
          label="آخرین پشتیبان"
          text={newest ? ageText(newest.created_at) : 'هنوز نیست'}
          Icon={DatabaseBackup}
          tone={stale ? 'bd' : 'ok'}
          sub={newest ? dt(newest.created_at) : undefined}
        />
        <Stat
          label="پشتیبان خودکار بعدی"
          text={data.policy.enabled && data.next_run_at ? dt(data.next_run_at) : 'خاموش'}
          Icon={Clock}
          tone={data.policy.enabled ? 'in' : 'mu'}
        />
        <Stat
          label="تعداد نسخه‌ها"
          value={data.items.length}
          Icon={HardDrive}
          tone="in"
          sub={`${formatBytes(data.used_bytes)} اشغال`}
        />
        <Stat
          label="فضای آزاد دیسک"
          text={formatBytes(data.free_bytes)}
          Icon={HardDrive}
          tone={total && data.free_bytes / total < 0.1 ? 'wn' : 'ok'}
        />
      </KpiBar>
      {stale && (
        <Banner tone="wn" Icon={TriangleAlert}>
          {newest
            ? `آخرین پشتیبان بیش از ${fa(STALE_HOURS)} ساعت پیش گرفته شده است.`
            : 'هنوز هیچ پشتیبانی روی سرور نیست.'}{' '}
          زمان‌بندی را بررسی کنید یا همین حالا یک پشتیبان بگیرید.
        </Banner>
      )}

      <Section
        title="۱ · زمان‌بندی و نگهداشت"
        hint="ساعت‌ها به وقت UTC هستند. نسخه‌های قدیمی‌تر از مدت نگهداری پاک می‌شوند، ولی همیشه چند نسخهٔ تازه می‌مانند."
      >
        <div className="flex flex-wrap items-center gap-3">
          <Switch
            checked={draft.enabled}
            onChange={(v: boolean) => setDraft({ ...draft, enabled: v })}
            label="پشتیبان‌گیری خودکار"
          />
          <span className="text-sm font-bold">{draft.enabled ? 'خودکار روشن است' : 'خودکار خاموش است (فقط دستی)'}</span>
        </div>

        <fieldset className="space-y-2">
          <legend className="mb-1 text-xs font-bold text-[var(--mu)]">
            ساعت اجرا در هر روز (حداکثر {fa(MAX_TIMES)} بار)
          </legend>
          {draft.times.map((t, i) => (
            <div key={i} className="flex items-center gap-2">
              <input
                dir="ltr"
                inputMode="numeric"
                className="inp w-28 font-mono"
                aria-label={`ساعت اجرا ${fa(i + 1)}`}
                placeholder={DEFAULT_TIME}
                maxLength={5}
                value={t}
                onChange={(e) =>
                  setDraft({ ...draft, times: draft.times.map((x, j) => (j === i ? e.target.value : x)) })
                }
              />
              <button
                type="button"
                className="btn btn-g !p-1.5"
                aria-label={`حذف ساعت ${fa(i + 1)}`}
                disabled={draft.times.length <= 1}
                onClick={() => setDraft({ ...draft, times: draft.times.filter((_, j) => j !== i) })}
              >
                <X size={14} />
              </button>
            </div>
          ))}
          <button
            type="button"
            className="btn btn-g !py-1.5 text-xs"
            disabled={draft.times.length >= MAX_TIMES}
            onClick={() => setDraft({ ...draft, times: [...draft.times, ''] })}
          >
            <Plus size={14} /> افزودن ساعت
          </button>
        </fieldset>

        <div className="grid gap-4 sm:grid-cols-2">
          <Field
            label="مدت نگهداری (روز)"
            hint={`بین ${fa(RETENTION_RANGE[0])} تا ${fa(RETENTION_RANGE[1])}. پشتیبان‌های قدیمی‌تر از این پاک می‌شوند.`}
          >
            <input
              dir="ltr"
              inputMode="numeric"
              className="inp"
              value={draft.retention_days}
              onChange={(e) => setDraft({ ...draft, retention_days: e.target.value })}
            />
          </Field>
          <Field
            label="حداقل نسخهٔ نگهداری‌شده"
            hint={`بین ${fa(KEEP_MIN_RANGE[0])} تا ${fa(KEEP_MIN_RANGE[1])}. حتی اگر قدیمی شوند، این تعداد از تازه‌ترین‌ها پاک نمی‌شود.`}
          >
            <input
              dir="ltr"
              inputMode="numeric"
              className="inp"
              value={draft.keep_min}
              onChange={(e) => setDraft({ ...draft, keep_min: e.target.value })}
            />
          </Field>
        </div>

        {dirty && problem && <p className="text-xs font-bold text-[var(--bd)]">{problem}</p>}
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className="btn btn-g" disabled={!dirty || !!busy} onClick={() => setDraft(saved)}>
            <RotateCcw size={15} /> بازگردانی تغییرها
          </button>
          <button type="button" className="btn" disabled={!dirty || !!busy || !!problem} onClick={savePolicy}>
            <Save size={15} /> {busy === 'policy' ? 'در حال ذخیره…' : 'ذخیره'}
          </button>
          {dirty && <span className="text-xs font-bold text-[var(--wn)]">تغییرات ذخیره‌نشده دارید.</span>}
        </div>

        <div className="flex flex-wrap items-end gap-2 border-t border-[var(--ln)] pt-4">
          <Field label="همین حالا پشتیبان بگیر (یادداشت اختیاری)">
            <input
              className="inp w-72 max-w-full"
              maxLength={200}
              placeholder="مثلاً: پیش از تغییر قیمت‌ها"
              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
          </Field>
          <button type="button" className="btn" disabled={!!busy || pending || !data.service_alive} onClick={runNow}>
            <Play size={15} /> {pending ? 'یک پشتیبان در صف یا در حال اجراست' : 'اجرای همین حالا'}
          </button>
        </div>
        {error && <ErrorBar>{error}</ErrorBar>}
      </Section>

      <Section
        title="۲ · پشتیبان‌های روی سرور"
        hint={`تازه‌ترین بالاست. هر پشتیبان یک فایل رمزشده است که دیتابیس، فایل‌های آپلودشده${'، '}و (اگر روشن باشد) کلیدهای رمزنگاری را دارد.`}
      >
        {data.items.length === 0 ? (
          <div className="rounded-xl border border-dashed border-[var(--ln)] p-6 text-center text-sm text-[var(--mu)]">
            هنوز پشتیبانی روی سرور نیست.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm" data-testid="backup-table">
              <thead>
                <tr className="text-right text-xs text-[var(--mu)]">
                  <th className="p-2 font-bold">فایل</th>
                  <th className="p-2 font-bold">نوع</th>
                  <th className="p-2 font-bold">زمان</th>
                  <th className="p-2 font-bold">حجم</th>
                  <th className="p-2 font-bold">ردیف‌ها</th>
                  <th className="p-2 font-bold">کلیدها</th>
                  <th className="p-2 font-bold">اقدام</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((it) => (
                  <ItemRow
                    key={it.name}
                    it={it}
                    busy={busy}
                    onVerify={() => verify(it)}
                    onPin={() => pin(it)}
                    onAsk={(kind) => setAsk({ kind, item: it })}
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data.offsite_enabled ? (
          <p className="text-[11px] leading-6 text-[var(--mu)]">
            کپی بیرون از سرور (S3) روشن است؛ تنظیمات آن در «تنظیمات» ← «پشتیبان‌گیری و ایمیل» است. اگر کپی بیرونی شکست
            بخورد، نسخهٔ محلی می‌ماند و در سابقه «نسخهٔ محلی کامل، کپی بیرونی ناموفق» می‌بینید.
          </p>
        ) : (
          <p className="text-[11px] leading-6 text-[var(--mu)]">
            کپی بیرون از سرور (S3) خاموش است. پشتیبانی که فقط روی همین سرور باشد با خرابی دیسک یا سرور از بین می‌رود؛ در
            «تنظیمات» ← «پشتیبان‌گیری و ایمیل» روشنش کنید.
          </p>
        )}
      </Section>

      <Section title="۳ · سابقهٔ اجرا" hint="آخرین اجراهای سرویس پشتیبان‌گیری، خودکار و دستی.">
        {data.runs.length === 0 ? (
          <div className="rounded-xl border border-dashed border-[var(--ln)] p-6 text-center text-sm text-[var(--mu)]">
            هنوز اجرایی ثبت نشده است.
          </div>
        ) : (
          <ul className="divide-y divide-[var(--ln)]" data-testid="run-list">
            {data.runs.map((r) => {
              const [cls, text] = runStatus(r.status);
              return (
                <li key={r.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2 text-sm">
                  <span className={`badge ${cls}`}>{text}</span>
                  <span className="font-bold">{kindLabel(r.kind)}</span>
                  <span className="text-xs text-[var(--mu)]">{dt(r.created_at)}</span>
                  {r.size != null && <span className="text-xs text-[var(--mu)]">{formatBytes(r.size)}</span>}
                  {r.note && <span className="text-xs">«{r.note}»</span>}
                  {r.details && (
                    <span className="w-full text-xs leading-6 text-[var(--mu)]" dir="auto">
                      {r.details}
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </Section>

      <Section
        title="۴ · بازگردانی"
        hint="بازگردانی از روی سرور انجام می‌شود، نه از این صفحه: دیتابیسی را عوض می‌کند که همین پنل به آن وصل است."
      >
        <CommandRow command={restoreCommand(newest?.name)} label="کپی دستور" />
        <p className="text-xs leading-6 text-[var(--mu)]">
          دستور اول همه‌چیز را بدون تغییر بررسی می‌کند و برنامهٔ کار را نشان می‌دهد، بعد از شما می‌خواهد{' '}
          <code dir="ltr">RESTORE</code> را تایپ کنید. پیش از جایگزینی یک پشتیبان ایمنی از وضعیت فعلی می‌گیرد و اگر چیزی
          خراب شود خودش به حالت قبل برمی‌گردد. کلید خصوصی age به‌طور پیش‌فرض روی همین سرور است و دستور بالا خودش آن را
          برمی‌دارد. اگر آن را از سرور برداشته‌اید یا پشتیبان از سرور دیگری است، کلید همان سرور را با{' '}
          <code dir="ltr">--identity</code> بدهید.
        </p>
      </Section>

      <MoveServerSection />

      {ask && <PasswordDrawer ask={ask} onSubmit={submitAsk} onClose={() => setAsk(null)} />}
    </div>
  );
}

function CommandRow({ command, label }: { command: string; label: string }) {
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-xl bg-[var(--sf2)] p-3">
      <Terminal size={16} className="shrink-0 text-[var(--mu)]" />
      <code dir="ltr" className="min-w-0 flex-1 break-all text-sm font-bold">
        {command}
      </code>
      <CopyButton text={command} label={label} />
    </div>
  );
}

/** Static guidance: the move itself happens on the two servers (`melorin export` there, `melorin move` here). */
function MoveServerSection() {
  return (
    <Section
      title="۵ · انتقال به سرور جدید"
      hint="کلید پشتیبان را از همین حالا بیرون از سرور داشته باشید؛ اگر سرور از دست برود، دیگر راهی برای گرفتنش نیست."
    >
      <div className="space-y-2" data-testid="move-key">
        <p className="text-xs leading-6 text-[var(--mu)]">
          تنها چیزی که پشتیبان‌ها را باز می‌کند فایل <code dir="ltr">{KEY_PATH}</code> است. این دستور روی سرور، اثرانگشت
          فایل و دستور کپی آماده را نشان می‌دهد:
        </p>
        <CommandRow command={KEY_COMMAND} label="کپی دستور کلید" />
        <p className="text-xs leading-6 text-[var(--mu)]">
          یا روی کامپیوتر خودتان (به‌جای <code dir="ltr">SERVER</code> نشانی سرور را بگذارید):
        </p>
        <CommandRow command={KEY_COPY_COMMAND} label="کپی دستور scp" />
      </div>
      <ol className="list-decimal space-y-1 ps-5 text-sm leading-7" data-testid="move-steps">
        <li>
          روی سرور قدیمی دستور <code dir="ltr">{EXPORT_COMMAND}</code> را اجرا کنید. یک فایل رمزشده (پشتیبان تازه، کلید
          و تنظیمات) می‌سازد و کد انتقال را یک بار نشان می‌دهد؛ کد را یادداشت کنید.
        </li>
        <li>
          فایل را به سرور جدید کپی کنید و آنجا <code dir="ltr">{MOVE_COMMAND}</code> را بزنید (روی سرور خالی: همان دستور
          نصب ملورین با <code dir="ltr">move FILE.kit</code> در انتها). خودش نصب و بازگردانی می‌کند.
        </li>
        <li>بازگردانی «مکث‌شده» تمام می‌شود: پنل باز است ولی ربات‌ها و کارهای پس‌زمینه خاموش‌اند.</li>
        <li>
          سرور قدیمی را خاموش کنید، DNS را به سرور جدید ببرید (دامنه‌های اختصاصی نمایندگان را هم) و{' '}
          <code dir="ltr">melorin resume</code> را بزنید. بعد یک پشتیبان تازه بگیرید و کلید سرور جدید را هم ذخیره کنید.
        </li>
        <li>با حساب‌های ادمین سرور قدیمی وارد پنل می‌شوید، چون دیتابیس آن جای دیتابیس نصب تازه را می‌گیرد.</li>
        <li>
          اگر نشانی فروشگاه عوض شده: در هر پنل پاسارگارد که رویداد زنده دارد، زبانهٔ «رویدادهای زنده» ← «چرخش راز» را
          بزنید و درگاه پرداخت و ورود با گوگل و تلگرام را هم با نشانی تازه به‌روز کنید.
        </li>
      </ol>
      <CommandRow command={EXPORT_COMMAND} label="کپی دستور خروجی گرفتن" />
      <CommandRow command={MOVE_COMMAND} label="کپی دستور انتقال" />
    </Section>
  );
}

function Banner({
  tone,
  Icon,
  children,
}: {
  tone: 'bd' | 'wn';
  Icon: typeof TriangleAlert;
  children: React.ReactNode;
}) {
  return (
    <div
      role="status"
      className="flex items-start gap-2 rounded-xl p-3 text-sm leading-7"
      style={{ background: `var(--${tone}b)`, color: `var(--${tone})` }}
    >
      <Icon size={16} className="mt-1 shrink-0" />
      <span>{children}</span>
    </div>
  );
}

function ItemRow({
  it,
  busy,
  onVerify,
  onPin,
  onAsk,
}: {
  it: BackupItem;
  busy: string;
  onVerify: () => void;
  onPin: () => void;
  onAsk: (kind: 'delete' | 'download') => void;
}) {
  return (
    <tr className="border-t border-[var(--ln)] align-top" data-testid="backup-row">
      <td className="p-2">
        <code dir="ltr" className="text-xs font-bold">
          {it.name}
        </code>
        {it.note && <div className="mt-0.5 text-[11px] text-[var(--mu)]">«{it.note}»</div>}
        {!it.present && <div className="mt-0.5 text-[11px] font-bold text-[var(--bd)]">فایل روی دیسک پیدا نشد</div>}
      </td>
      <td className="p-2">
        <span className="badge b-in">{kindLabel(it.kind)}</span>
        {it.pinned && (
          <span className="badge b-wn ms-1">
            <Pin size={11} /> سنجاق‌شده
          </span>
        )}
      </td>
      <td className="p-2 text-xs">{dt(it.created_at)}</td>
      <td className="p-2 text-xs">{formatBytes(it.size)}</td>
      <td className="p-2 text-xs">
        {fa(it.rows_total)}
        <div className="text-[11px] text-[var(--mu)]">{fa(it.storage_files)} فایل</div>
      </td>
      <td className="p-2 text-xs">
        {it.keys_included ? (
          <span className="badge b-ok">
            <KeyRound size={11} /> همراه
          </span>
        ) : (
          <span
            className="badge b-wn"
            title="بدون کلید، توکن‌ها و رمزهای ذخیره‌شده در دیتابیس روی سرور جدید خوانده نمی‌شوند"
          >
            بدون کلید
          </span>
        )}
      </td>
      <td className="p-2">
        <div className="flex flex-wrap gap-1">
          <button
            type="button"
            className="btn btn-g !p-1.5"
            title="بررسی سلامت فایل"
            aria-label={`بررسی ${it.name}`}
            disabled={!it.present || busy === `verify:${it.name}`}
            onClick={onVerify}
          >
            <ShieldCheck size={14} />
          </button>
          <button
            type="button"
            className="btn btn-g !p-1.5"
            title={it.pinned ? 'برداشتن سنجاق' : 'سنجاق (حذف نشود)'}
            aria-label={`${it.pinned ? 'برداشتن سنجاق' : 'سنجاق'} ${it.name}`}
            disabled={busy === `pin:${it.name}`}
            onClick={onPin}
          >
            {it.pinned ? <PinOff size={14} /> : <Pin size={14} />}
          </button>
          <button
            type="button"
            className="btn btn-g !p-1.5"
            title="دانلود (نیاز به رمز)"
            aria-label={`دانلود ${it.name}`}
            disabled={!it.present}
            onClick={() => onAsk('download')}
          >
            <Download size={14} />
          </button>
          <button
            type="button"
            className="btn btn-g !p-1.5 text-[var(--bd)]"
            title="حذف (نیاز به رمز)"
            aria-label={`حذف ${it.name}`}
            onClick={() => onAsk('delete')}
          >
            <Trash2 size={14} />
          </button>
        </div>
      </td>
    </tr>
  );
}

/** Actions that destroy, release or take out a copy need the admin's password again; the server's refusal shows in place. */
function PasswordDrawer({
  ask,
  onSubmit,
  onClose,
}: {
  ask: NonNullable<Ask>;
  onSubmit: (password: string) => Promise<string>;
  onClose: () => void;
}) {
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const text = ASK_TEXT[ask.kind];
  const submit = async () => {
    setBusy(true);
    setError('');
    const message = await onSubmit(password);
    setBusy(false);
    if (message) {
      setError(message);
      setPassword('');
    }
  };
  const shared = {
    title: text.title,
    subtitle: ask.kind === 'policy' ? undefined : ask.item.name,
    busy,
    error,
    onClose,
    footer: (
      <button
        type="button"
        className={`btn ${ask.kind === 'delete' ? 'btn-d' : ''}`}
        disabled={busy || !password}
        onClick={submit}
      >
        <text.Icon size={15} />
        {busy ? 'در حال انجام…' : text.action}
      </button>
    ),
  };
  const body = (
    <>
      <p className="text-sm leading-7">{text.body}</p>
      <Field label="رمز عبور شما">
        <PasswordInput
          data-autofocus
          autoComplete="current-password"
          className="inp"
          value={password}
          onChange={(e: React.ChangeEvent<HTMLInputElement>) => setPassword(e.target.value)}
          onKeyDown={(e: React.KeyboardEvent) => e.key === 'Enter' && password && !busy && submit()}
        />
      </Field>
    </>
  );
  // The help target is written out per drawer (a source-lock test reads it): each kind has its own help.
  if (ask.kind === 'delete')
    return (
      <Drawer help={{ slug: 'backups', anchor: 'delete-backup' }} {...shared}>
        {body}
      </Drawer>
    );
  if (ask.kind === 'download')
    return (
      <Drawer help={{ slug: 'backups', anchor: 'download-backup' }} {...shared}>
        {body}
      </Drawer>
    );
  if (ask.kind === 'unpin')
    return (
      <Drawer help={{ slug: 'backups', anchor: 'unpin-backup' }} {...shared}>
        {body}
      </Drawer>
    );
  return (
    <Drawer help={{ slug: 'backups', anchor: 'keep-less' }} {...shared}>
      {body}
    </Drawer>
  );
}
