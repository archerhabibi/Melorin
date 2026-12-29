// Manual credit/debit of a Main Store wallet: one form with a before/after preview.
import { useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { errText, Field, NumInput, Segmented } from '../../shared/kit.tsx';
import { confirmDialog } from '../../shared/ui.tsx';
import { money } from '../../shared/dataKit.tsx';
import type { useCall } from '../../api/api.ts';

const newKey = () => globalThis.crypto?.randomUUID?.() || `admin-${Date.now()}-${Math.random().toString(36).slice(2)}`;

export default function WalletAdjust({
  path,
  call,
  balance,
  currency,
  notify,
  onBalance,
  reload,
}: {
  path: string;
  call: ReturnType<typeof useCall>;
  balance: number;
  currency: string;
  notify: (message: string) => void;
  onBalance: (balance: number, currency: string) => void;
  reload: () => Promise<void>;
}) {
  const [direction, setDirection] = useState('credit');
  const [amount, setAmount] = useState('');
  const [reason, setReason] = useState('');
  const [reference, setReference] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  // One key per intent: sending the same values again after a lost response cannot post twice.
  const attempt = useRef({ intent: '', key: '' });

  const debit = direction === 'debit';
  const value = Number(amount || 0);
  const after = balance + (debit ? -value : value);
  const amountError = !Number.isSafeInteger(value)
    ? 'مبلغ بیش از اندازه بزرگ است.'
    : after < 0
      ? 'مبلغ کسر از موجودی بیشتر است.'
      : '';
  const valid = value > 0 && !amountError && reason.trim().length >= 3;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!valid || busy) return;
    const body = {
      amount: debit ? -value : value,
      reason: reason.trim(),
      reference: reference.trim() || null,
    };
    const ok = await confirmDialog(
      `${money(value, currency)} ${debit ? 'از کیف پول کسر' : 'به کیف پول اضافه'} شود؟\nموجودی: ${money(balance, currency)} ← ${money(after, currency)}\nدلیل: ${body.reason}`,
      {
        title: 'تأیید عملیات مالی',
        danger: debit,
        ok: debit ? 'کسر موجودی' : 'شارژ کیف پول',
        help: { slug: 'users', anchor: 'user-drawer' },
      },
    );
    if (!ok) return;
    const intent = JSON.stringify(body);
    if (attempt.current.intent !== intent) attempt.current = { intent, key: newKey() };
    setBusy(true);
    setError('');
    const unknown = 'نتیجهٔ عملیات نامشخص است. موجودی را بررسی کنید؛ ارسال دوباره با همین مقادیر دو بار ثبت نمی‌شود.';
    try {
      const r = await call(path, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...body, idempotency_key: attempt.current.key }),
      });
      if (!r.ok) {
        setError(r.status >= 500 ? unknown : await errText(r, 'تغییر موجودی ناموفق بود.'));
        await reload();
        return;
      }
      const result = await r.json();
      attempt.current = { intent: '', key: '' };
      onBalance(result.balance, result.currency);
      setAmount('');
      setReason('');
      setReference('');
      notify(
        result.created === false
          ? 'این عملیات قبلاً ثبت شده بود.'
          : debit
            ? 'موجودی کیف پول با موفقیت کسر شد.'
            : 'کیف پول با موفقیت شارژ شد.',
      );
    } catch {
      setError(unknown);
      await reload();
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="space-y-3" onSubmit={submit} noValidate>
      <Segmented
        label="نوع تغییر موجودی"
        value={direction}
        onChange={setDirection}
        options={[
          ['credit', 'شارژ'],
          ['debit', 'کسر'],
        ]}
      />
      <Field label="مبلغ" error={amountError}>
        <NumInput value={amount} onChange={setAmount} disabled={busy} />
      </Field>
      <Field label="دلیل" hint="دست‌کم ۳ نویسه؛ در گزارش عملیات ثبت می‌شود.">
        <input
          className="inp"
          value={reason}
          maxLength={500}
          disabled={busy}
          onChange={(e) => setReason(e.target.value)}
        />
      </Field>
      <Field label="شمارهٔ پیگیری (اختیاری)">
        <input
          className="inp"
          dir="ltr"
          value={reference}
          maxLength={200}
          disabled={busy}
          onChange={(e) => setReference(e.target.value)}
        />
      </Field>
      {value > 0 && !amountError ? (
        <p className="text-xs text-[var(--mu)]">
          موجودی پس از ثبت: <strong className="num">{money(after, currency)}</strong>
        </p>
      ) : null}
      {error ? (
        <p role="alert" className="rounded-xl bg-[var(--bdb)] p-3 text-xs leading-6 text-[var(--bd)]">
          {error}
        </p>
      ) : null}
      <button type="submit" className="btn btn-p" disabled={!valid || busy}>
        {busy ? 'در حال ثبت…' : debit ? 'کسر موجودی' : 'شارژ کیف پول'}
      </button>
    </form>
  );
}
