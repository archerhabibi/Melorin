// Pure logic of the backups screen (no React): Core payload types (from the OpenAPI snapshot), the policy check that mirrors
// melorin.domain.backup_policy (the server stays the authority), and the display helpers (sizes, ages, labels, restore command).
import type { components } from '@melorin/api-client';

export type BackupOverview = components['schemas']['BackupOverviewOut'];
export type BackupItem = components['schemas']['BackupItemOut'];
export type BackupRun = components['schemas']['BackupRunOut'];
export type BackupPolicy = components['schemas']['BackupPolicyOut'];
export type BackupPolicyIn = components['schemas']['BackupPolicyIn'];

/** Same bounds as apps/api/melorin/domain/backup_policy.py. */
export const MAX_TIMES = 4;
export const RETENTION_RANGE = [1, 3650] as const;
export const KEEP_MIN_RANGE = [1, 365] as const;
/** The alert MelorinBackupStale fires after this many hours without a successful backup (infra/alerts.yml). */
export const STALE_HOURS = 36;
export const DEFAULT_TIME = '02:00';

const DIGITS = '۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩';
const latinDigits = (s: string) => s.replace(/[۰-۹٠-٩]/g, (d) => String(DIGITS.indexOf(d) % 10));
const fa = (n: number) => n.toLocaleString('fa-IR');

/** What an admin edits. Numbers stay strings while typing; `times` are what was typed (normalised on save). */
export interface PolicyDraft {
  enabled: boolean;
  times: string[];
  retention_days: string;
  keep_min: string;
}

export const toDraft = (p: BackupPolicy): PolicyDraft => ({
  enabled: p.enabled,
  times: [...p.times],
  retention_days: String(p.retention_days),
  keep_min: String(p.keep_min),
});

/** `2:00` / `۰۲:۰۰` / `02:00` -> `02:00`; null when it is not a time of day. */
export function normaliseTime(raw: string): string | null {
  const m = /^(\d{1,2}):(\d{2})$/.exec(latinDigits(raw.trim()));
  if (!m) return null;
  const hour = Number(m[1]);
  const minute = Number(m[2]);
  if (hour > 23 || minute > 59) return null;
  return `${String(hour).padStart(2, '0')}:${m[2]}`;
}

const whole = (s: string): number | null => {
  const t = latinDigits(s.trim());
  return /^\d+$/.test(t) ? Number(t) : null;
};

/** First problem of the draft, in Persian, or '' when the server is expected to accept it. */
export function policyProblem(d: PolicyDraft): string {
  if (d.times.length === 0) return 'دست‌کم یک ساعت اجرا لازم است.';
  if (d.times.length > MAX_TIMES) return `در هر روز حداکثر ${fa(MAX_TIMES)} بار می‌شود بک‌آپ گرفت.`;
  const times = d.times.map(normaliseTime);
  if (times.some((t) => t === null)) return 'ساعت‌ها را به شکل ساعت:دقیقه (مثلاً 02:00) وارد کنید.';
  if (new Set(times).size !== times.length) return 'یک ساعت دو بار آمده است.';
  const retention = whole(d.retention_days);
  if (retention === null || retention < RETENTION_RANGE[0] || retention > RETENTION_RANGE[1])
    return `مدت نگهداری باید بین ${fa(RETENTION_RANGE[0])} تا ${fa(RETENTION_RANGE[1])} روز باشد.`;
  const keep = whole(d.keep_min);
  if (keep === null || keep < KEEP_MIN_RANGE[0] || keep > KEEP_MIN_RANGE[1])
    return `حداقل نسخهٔ نگهداری‌شده باید بین ${fa(KEEP_MIN_RANGE[0])} تا ${fa(KEEP_MIN_RANGE[1])} باشد.`;
  return '';
}

/** The body of PUT /admin/backups/policy. Call only when `policyProblem` is empty. */
export function toPolicyPayload(d: PolicyDraft): BackupPolicyIn {
  const times = [...new Set(d.times.map((t) => normaliseTime(t) ?? t))].sort();
  return { enabled: d.enabled, times, retention_days: whole(d.retention_days) ?? 0, keep_min: whole(d.keep_min) ?? 0 };
}

/** Mirrors `keeps_less` of the server: such a change can destroy copies (or stop making them), so it asks for the password. */
export const keepsLess = (saved: PolicyDraft, next: PolicyDraft): boolean =>
  (whole(next.retention_days) ?? 0) < (whole(saved.retention_days) ?? 0) ||
  (whole(next.keep_min) ?? 0) < (whole(saved.keep_min) ?? 0) ||
  (saved.enabled && !next.enabled);

const canon = (d: PolicyDraft) =>
  JSON.stringify([
    d.enabled,
    [...new Set(d.times.map((t) => normaliseTime(t) ?? t))].sort(),
    whole(d.retention_days) ?? d.retention_days.trim(),
    whole(d.keep_min) ?? d.keep_min.trim(),
  ]);
export const sameDraft = (a: PolicyDraft, b: PolicyDraft): boolean => canon(a) === canon(b);

/** `1.4 گیگابایت`, `312 مگابایت`: Persian digits, one decimal below 100. */
export function formatBytes(n: number): string {
  if (!Number.isFinite(n) || n < 0) return '-';
  const units = ['بایت', 'کیلوبایت', 'مگابایت', 'گیگابایت', 'ترابایت'];
  let value = n;
  let i = 0;
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024;
    i += 1;
  }
  const fraction = i === 0 || value >= 100 ? 0 : 1;
  return `${value.toLocaleString('fa-IR', { maximumFractionDigits: fraction })} ${units[i]}`;
}

/** `کمتر از یک ساعت پیش`, `۵ ساعت پیش`, `۳ روز پیش`. */
export function ageText(iso: string, now: number = Date.now()): string {
  const hours = Math.max(0, (now - new Date(iso).getTime()) / 3_600_000);
  if (hours < 1) return 'کمتر از یک ساعت پیش';
  if (hours < 48) return `${fa(Math.floor(hours))} ساعت پیش`;
  return `${fa(Math.floor(hours / 24))} روز پیش`;
}

export const ageHours = (iso: string, now: number = Date.now()): number =>
  Math.max(0, (now - new Date(iso).getTime()) / 3_600_000);

/** Why a backup was made, as the engine names it (apps/api/melorin/backup/manifest.py KINDS). */
export const KIND_LABEL: Record<string, string> = {
  scheduled: 'خودکار',
  manual: 'دستی',
  'pre-update': 'پیش از به‌روزرسانی',
  'pre-restore': 'پیش از بازگردانی',
};
export const kindLabel = (kind: string): string => KIND_LABEL[kind] ?? kind;

/** Status of one run of the backup service: badge class and label. `partial` = the local copy is complete, the off-site copy failed. */
export const RUN_STATUS: Record<string, [string, string]> = {
  queued: ['b-wn', 'در صف'],
  running: ['b-in', 'در حال اجرا'],
  succeeded: ['b-ok', 'موفق'],
  partial: ['b-wn', 'نسخهٔ محلی کامل، کپی بیرونی ناموفق'],
  failed: ['b-bd', 'ناموفق'],
};
export const runStatus = (status: string): [string, string] => RUN_STATUS[status] ?? ['b-mu', status];

/** True while a "back up now" request or a run is still going (the screen polls then). */
export const hasPendingRun = (runs: BackupRun[]): boolean =>
  runs.some((r) => r.status === 'queued' || r.status === 'running');

/** The newest backup whose file is still on the disk. */
export const newestPresent = (items: BackupItem[]): BackupItem | undefined => items.find((i) => i.present);

/** The command the owner runs on the server (restore is CLI-only: it replaces the database the API itself uses). */
export const restoreCommand = (name?: string): string => `melorin restore ${name ?? 'latest'}`;
export const RESTORE_STATUS_COMMAND = 'melorin restore --status';

/** Moving to another server: what the owner runs, and where the key that opens a backup lives (a default installation). */
export const KEY_COMMAND = 'melorin backup key';
export const KEY_PATH = '/opt/melorin/secrets/backup/age-identity.txt';
export const KEY_COPY_COMMAND = `scp root@SERVER:${KEY_PATH} .`;
export const EXPORT_COMMAND = 'melorin export';
export const MOVE_COMMAND = 'melorin move';
