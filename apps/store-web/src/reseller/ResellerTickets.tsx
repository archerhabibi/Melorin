// The reseller's desk for his own customers' tickets. Scope and rights are the server's (/reseller/tickets); this only shows them.
import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowRight, LifeBuoy, Send } from 'lucide-react';
import { Empty, Loading, StatusBadge, fa, fd } from '../ui.tsx';
import { J, card, inp } from '../dashboard/DashboardAccounts.tsx';
import {
  AttachButton,
  PRIO_LABEL,
  PickedImage,
  TicketImage,
  msgOf,
  uploadTicketImage,
} from '../dashboard/DashboardTickets.tsx';
import type { Json } from '../types';

const PAGE = 20;
const REFRESH_MS = 12000;
const FILTERS = [
  ['', 'همه'],
  ['open', 'منتظر پاسخ'],
  ['answered', 'پاسخ داده‌شده'],
  ['closed', 'بسته'],
];
const customerName = (c: Json) => c?.name || c?.email || c?.telegram_id || 'مشتری';
const priorityNote = (t: Json) =>
  t.priority && t.priority !== 'normal' ? ` · اولویت ${(PRIO_LABEL as Record<string, string>)[t.priority]}` : '';
const authorOf = (m: Json) => {
  if (m.sender === 'platform') return 'پشتیبانی پلتفرم';
  if (m.sender === 'reseller') return `نماینده · ${m.sender_name || ''}`;
  return m.sender_name || 'مشتری';
};

/** A failed load is not an empty list: say so and offer to try again. */
function Failed({ onRetry }: { onRetry: () => void }) {
  return (
    <div role="alert" className="rounded-2xl border border-danger/40 p-6 text-center text-sm">
      <p>دریافت تیکت‌ها ناموفق بود.</p>
      <button type="button" className="btn-ghost mt-2" onClick={onRetry}>
        تلاش دوباره
      </button>
    </div>
  );
}

function Thread({
  coreFetch,
  base,
  id,
  notify,
  onBack,
}: {
  coreFetch: Json;
  base: string;
  id: string;
  notify: Json;
  onBack: () => void;
}) {
  const url = `${base}/tickets/${id}`;
  const [ticket, setTicket] = useState<Json>(null);
  const [failed, setFailed] = useState(false);
  const [reply, setReply] = useState('');
  const [pic, setPic] = useState<Json>(null); // { file, id }: the id is kept, so a failed send never uploads twice
  const [busy, setBusy] = useState(false);
  const [closing, setClosing] = useState(false);

  const load = useCallback(async () => {
    try {
      const r = await coreFetch(url);
      if (!r.ok) throw new Error(String(r.status));
      setTicket(await r.json());
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, [coreFetch, url]);

  useEffect(() => {
    load();
    const timer = setInterval(() => !document.hidden && load(), REFRESH_MS);
    return () => clearInterval(timer);
  }, [load]);

  async function send(e: Json) {
    e.preventDefault();
    if (busy || (!reply.trim() && !pic)) return;
    setBusy(true);
    try {
      let attachment = pic?.id;
      if (pic && !attachment) {
        attachment = await uploadTicketImage(coreFetch, `${base}/tickets/attachments`, pic.file);
        setPic({ ...pic, id: attachment });
      }
      const r = await coreFetch(`${url}/messages`, {
        method: 'POST',
        headers: J,
        body: JSON.stringify({ body: reply.trim(), attachment_id: attachment || null }),
      });
      if (!r.ok) throw new Error(await msgOf(r, 'ارسال پاسخ ناموفق بود'));
      setReply('');
      setPic(null);
    } catch (err: Json) {
      notify(err?.message || 'ارسال پاسخ ناموفق بود');
    } finally {
      await load(); // also after a refusal: the ticket may have been closed meanwhile
      setBusy(false);
    }
  }

  async function close() {
    setBusy(true);
    try {
      const r = await coreFetch(`${url}/close`, { method: 'POST' });
      if (!r.ok) notify(await msgOf(r, 'بستن تیکت ناموفق بود'));
    } catch {
      notify('بستن تیکت ناموفق بود');
    } finally {
      setClosing(false);
      await load();
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <button type="button" className="btn-ghost inline-flex items-center gap-1.5" onClick={onBack}>
        <ArrowRight size={15} /> همهٔ تیکت‌ها
      </button>
      {failed && <Failed onRetry={load} />}
      {!ticket ? (
        !failed && <Loading rows={2} />
      ) : (
        <div className={`${card} space-y-4 p-4`}>
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div className="min-w-0">
              <h2 className="font-bold">
                <bdi>{ticket.subject}</bdi>
              </h2>
              <p className="text-xs text-muted">
                #{ticket.number} · <bdi>{customerName(ticket.customer)}</bdi>
                {ticket.customer?.email && ticket.customer.name ? <bdi> · {ticket.customer.email}</bdi> : null}
                {priorityNote(ticket)}
              </p>
            </div>
            <StatusBadge status={ticket.status} />
          </div>
          <ul className="space-y-3">
            {ticket.messages.map((m: Json) => (
              <li
                key={m.id}
                className={`w-fit max-w-[85%] space-y-1 rounded-2xl p-3 ${m.sender === 'customer' ? 'bg-surface2' : 'ms-auto border border-line'}`}
              >
                <div className="text-xs font-bold text-muted">
                  <bdi>{authorOf(m)}</bdi> · {fd(m.created_at)}
                </div>
                {m.body && <p className="whitespace-pre-wrap break-words text-sm">{m.body}</p>}
                {m.attachment_id && <TicketImage coreFetch={coreFetch} path={`${url}/messages/${m.id}/attachment`} />}
              </li>
            ))}
          </ul>
          {ticket.status === 'closed' ? (
            <p className="text-center text-sm text-muted">این تیکت بسته شده است.</p>
          ) : (
            <form onSubmit={send} className="space-y-2">
              <textarea
                className={`${inp} min-h-24 w-full`}
                aria-label="متن پاسخ"
                placeholder="پاسخ شما به مشتری"
                maxLength={10000}
                value={reply}
                onChange={(e) => setReply(e.target.value)}
              />
              <PickedImage file={pic?.file} onClear={() => setPic(null)} disabled={busy} />
              <div className="flex flex-wrap items-center gap-2">
                <AttachButton onPick={(file: File) => setPic({ file })} notify={notify} disabled={busy} />
                <button
                  type="submit"
                  className="btn-primary inline-flex items-center gap-1.5"
                  disabled={busy || (!reply.trim() && !pic)}
                >
                  <Send size={15} /> ارسال پاسخ
                </button>
                {closing ? (
                  <span className="ms-auto flex items-center gap-2 text-xs">
                    تیکت بسته‌شده دیگر باز نمی‌شود.
                    <button type="button" className="btn-ghost text-danger" disabled={busy} onClick={close}>
                      بله، بسته شود
                    </button>
                    <button type="button" className="btn-ghost" disabled={busy} onClick={() => setClosing(false)}>
                      انصراف
                    </button>
                  </span>
                ) : (
                  <button type="button" className="btn-ghost ms-auto" disabled={busy} onClick={() => setClosing(true)}>
                    بستن تیکت
                  </button>
                )}
              </div>
            </form>
          )}
        </div>
      )}
    </div>
  );
}

export default function ResellerTickets({ coreFetch, base, notify }: { coreFetch: Json; base: string; notify: Json }) {
  const [status, setStatus] = useState('');
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<Json>(null);
  const [failed, setFailed] = useState(false);
  const [open, setOpen] = useState('');
  const latest = useRef(0); // a slow answer for an older filter or page must not replace the newer one

  const load = useCallback(async () => {
    const mine = ++latest.current;
    const query = `limit=${PAGE}&offset=${offset}${status ? `&status=${status}` : ''}`;
    try {
      const r = await coreFetch(`${base}/tickets?${query}`);
      if (!r.ok) throw new Error(String(r.status));
      const data = await r.json();
      if (mine !== latest.current) return;
      if (!data.items.length && offset > 0) {
        // the page emptied while its tickets were handled: an empty page is not "no tickets"
        setPage(null);
        setOffset(0);
        return;
      }
      setPage(data);
      setFailed(false);
    } catch {
      if (mine === latest.current) setFailed(true);
    }
  }, [coreFetch, base, status, offset]);

  useEffect(() => {
    if (!open) load();
  }, [load, open]);

  if (open) return <Thread coreFetch={coreFetch} base={base} id={open} notify={notify} onBack={() => setOpen('')} />;

  const choose = (value: string) => {
    setPage(null);
    setOffset(0);
    setStatus(value);
  };
  const turn = (step: number) => {
    setPage(null);
    setOffset(Math.max(0, offset + step));
  };
  return (
    <div className="space-y-4">
      <div role="group" aria-label="وضعیت تیکت" className="flex flex-wrap gap-2">
        {FILTERS.map(([value, label]) => (
          <button
            key={value}
            type="button"
            aria-pressed={status === value}
            className={status === value ? 'btn-primary' : 'btn-ghost'}
            onClick={() => choose(value)}
          >
            {label}
          </button>
        ))}
      </div>
      {failed && <Failed onRetry={load} />}
      {!page ? (
        !failed && <Loading rows={3} />
      ) : !page.items.length ? (
        <Empty icon={LifeBuoy} text="تیکتی از مشتریان شما نیست." />
      ) : (
        <ul className="space-y-2">
          {page.items.map((t: Json) => (
            <li key={t.id}>
              <button
                type="button"
                className={`${card} block w-full space-y-1 p-4 text-start`}
                onClick={() => setOpen(t.id)}
              >
                <span className="flex flex-wrap items-center justify-between gap-2">
                  <b>
                    <bdi>{t.subject}</bdi>
                  </b>
                  <StatusBadge status={t.status} />
                </span>
                <span className="block text-xs text-muted">
                  #{t.number} · <bdi>{customerName(t.customer)}</bdi> · {fa(t.message_count)} پیام · {fd(t.updated_at)}
                  {priorityNote(t)}
                </span>
                {t.last_message && (
                  <span className="block truncate text-sm text-muted">
                    {t.last_from_staff ? 'پاسخ: ' : ''}
                    <bdi>{t.last_message}</bdi>
                  </span>
                )}
              </button>
            </li>
          ))}
        </ul>
      )}
      {page && page.total > PAGE && (
        <div className="flex items-center justify-between text-sm">
          <button type="button" className="btn-ghost" disabled={offset === 0} onClick={() => turn(-PAGE)}>
            قبلی
          </button>
          <span className="text-muted">
            صفحهٔ {fa(offset / PAGE + 1)} از {fa(Math.ceil(page.total / PAGE))}
          </span>
          <button type="button" className="btn-ghost" disabled={offset + PAGE >= page.total} onClick={() => turn(PAGE)}>
            بعدی
          </button>
        </div>
      )}
    </div>
  );
}
