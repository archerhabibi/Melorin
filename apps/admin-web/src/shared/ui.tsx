import { useEffect, useState } from 'react';
import { Moon, Sun } from 'lucide-react';
import { getTheme, onTheme, toggleTheme } from './theme.ts';
import { backdropProps, useDialog } from './useDialog.ts';
import { HelpButton } from '../help/HelpButton.tsx';
import { useHelpScope } from '../help/helpStore.ts';
import type { HelpTarget } from '../help/helpStore.ts';
import type { Json, Rec } from './types.ts';

// Real enums from the Core API (order_state.py, ticket/payment/vpn/store models).
const S: Rec = {
  completed: ['b-ok', 'تکمیل‌شده'],
  paid: ['b-ok', 'پرداخت‌شده'],
  succeeded: ['b-ok', 'موفق'],
  active: ['b-ok', 'فعال'],
  healthy: ['b-ok', 'سالم'],
  applied: ['b-ok', 'اعمال‌شده'],
  answered: ['b-ok', 'پاسخ داده شد'],
  pending: ['b-wn', 'در انتظار'],
  payment_pending: ['b-wn', 'در انتظار پرداخت'],
  refund_pending: ['b-wn', 'در انتظار استرداد'],
  partially_refunded: ['b-wn', 'استرداد جزئی'],
  requested: ['b-wn', 'درخواست ثبت‌شده'],
  pending_admin: ['b-wn', 'در انتظار تأیید مدیر'],
  disabling: ['b-in', 'در حال غیرفعال‌سازی'],
  refunding: ['b-in', 'در حال استرداد'],
  restoring: ['b-in', 'در حال بازیابی'],
  restore_failed: ['b-bd', 'خطای بازیابی'],
  manual_review: ['b-wn', 'بررسی دستی'],
  review: ['b-wn', 'در بررسی'],
  receipt_submitted: ['b-wn', 'رسید ارسال شد'],
  awaiting_review: ['b-wn', 'در انتظار بررسی'],
  awaiting_details: ['b-in', 'منتظر دامنه و توکن'],
  open: ['b-wn', 'باز'],
  unknown: ['b-mu', 'نامشخص'],
  processing: ['b-in', 'در حال پردازش'],
  provisioning: ['b-in', 'در حال ساخت'],
  running: ['b-in', 'در حال اجرا'],
  failed: ['b-bd', 'ناموفق'],
  error: ['b-bd', 'خطا'],
  rejected: ['b-bd', 'رد‌شده'],
  payment_failed: ['b-bd', 'پرداخت ناموفق'],
  provisioning_failed: ['b-bd', 'ساخت ناموفق'],
  unhealthy: ['b-bd', 'ناسالم'],
  expired: ['b-bd', 'منقضی'],
  expiring: ['b-wn', 'در آستانه انقضا'],
  depleted: ['b-bd', 'ترافیک تمام‌شده'],
  suspended: ['b-bd', 'معلق'],
  refunded: ['b-mu', 'مسترد'],
  cancelled: ['b-mu', 'لغو شده'],
  disabled: ['b-mu', 'غیرفعال'],
  closed: ['b-mu', 'بسته'],
  archived: ['b-mu', 'آرشیو'],
  reversed: ['b-mu', 'برگشت‌خورده'],
  resolved: ['b-mu', 'حل‌شده'],
  ignored: ['b-mu', 'نادیده'],
};
export const Badge = ({ s }: { s?: Json }) => {
  const m = S[s];
  return <span className={`badge ${m ? m[0] : 'b-mu'}`}>{m ? m[1] : String(s ?? '-')}</span>;
};
export const isStatus = (v: Json) => typeof v === 'string' && v in S;
export const dt = (v: Json) =>
  v ? new Date(v).toLocaleString('fa-IR', { dateStyle: 'medium', timeStyle: 'short' }) : '-';
export const sid = (v: Json) => String(v || '').slice(0, 8) || '-';

export function ThemeButton({ className = '' }: { className?: string }) {
  const [t, setT] = useState(getTheme());
  useEffect(() => onTheme(setT), []); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <button aria-label="تغییر پوسته" title="تغییر پوسته" onClick={toggleTheme} className={`btn btn-g ${className}`}>
      {t === 'dark' ? <Sun size={17} /> : <Moon size={17} />}
    </button>
  );
}
export const tone = (s: Json) => (S[s]?.[0] || 'b-mu').slice(2);
export const label = (s: Json) => S[s]?.[1] || String(s);

// ---- Promise-based dialogs replacing window.confirm / window.prompt ----
// `help` is the Help Center target that explains the action behind the dialog («راهنمای این اقدام»; F1 / «?» open it too).
// Every dialog that can lose data, money or access declares it: tests/help-dialogs.test.js checks that it resolves.
let open_: Json;
export const confirmDialog = (
  message: Json,
  {
    title = 'تأیید عملیات',
    danger = false,
    ok = 'تأیید',
    help,
  }: { title?: string; danger?: boolean; ok?: string; help?: HelpTarget } = {},
) => new Promise<boolean>((res) => (open_ ? open_({ kind: 'c', title, message, danger, ok, help, res }) : res(false)));
// Single-button message (e.g. "why this cannot be deleted"); resolves when dismissed.
export const noticeDialog = (
  message: Json,
  { title = 'توجه', ok = 'متوجه شدم', help }: { title?: string; ok?: string; help?: HelpTarget } = {},
) => new Promise<void>((res) => (open_ ? open_({ kind: 'n', title, message, ok, help, res }) : res()));
export const promptDialog = (
  message: Json,
  { title = 'ثبت توضیحات', ok = 'ثبت', help }: { title?: string; ok?: string; help?: HelpTarget } = {},
) => new Promise<string | null>((res) => (open_ ? open_({ kind: 'p', title, message, ok, help, res }) : res(null)));
let seq_ = 0;
export function DialogHost() {
  const [d, setD] = useState<Json>(null);
  useEffect(() => {
    open_ = (x: Json) => setD({ ...x, id: ++seq_ });
    return () => {
      open_ = null;
    };
  }, []);
  if (!d) return null;
  return <DialogBody key={d.id} d={d} close={() => setD(null)} />;
}

function DialogBody({ d, close }: { d?: Json; close?: Json }) {
  const [v, setV] = useState('');
  const done = (r: Json) => {
    d.res(r);
    close();
  };
  const cancel = () => done(d.kind === 'p' ? null : d.kind === 'n' ? undefined : false);
  const ref = useDialog(cancel);
  useHelpScope(d.help);
  return (
    <div className="help-aware fixed inset-0 z-50 grid place-items-center bg-black/55 p-4" {...backdropProps(cancel)}>
      <div
        ref={ref}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-label={d.title}
        className="card rise w-full max-w-md p-6"
        dir="rtl"
      >
        <h3 className="text-lg font-extrabold">{d.title}</h3>
        <p className="mt-2 whitespace-pre-line text-sm leading-7 text-[var(--mu)]">{d.message}</p>
        {d.kind === 'p' && (
          <input
            data-autofocus
            className="inp mt-4"
            value={v}
            onChange={(e) => setV(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && done(v)}
            placeholder="دلیل یا توضیح (اختیاری)"
          />
        )}
        <div className="mt-6 flex justify-start gap-2">
          <button
            data-autofocus={d.kind !== 'p' ? '' : undefined}
            className={`btn ${d.danger ? '!bg-[var(--bd)] !text-white' : ''}`}
            onClick={() => done(d.kind === 'p' ? v : d.kind === 'n' ? undefined : true)}
          >
            {d.ok}
          </button>
          {d.kind !== 'n' && (
            <button className="btn btn-g" onClick={cancel}>
              انصراف
            </button>
          )}
          {d.help && <HelpButton target={d.help} label="راهنمای این اقدام" className="mr-auto" />}
        </div>
      </div>
    </div>
  );
}

export { PasswordInput } from '@melorin/web-kit/PasswordInput.jsx';
