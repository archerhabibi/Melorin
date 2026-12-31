/** Shown to an additional reseller account where the server lets only the primary one change things. */
export default function PrimaryOnlyNotice() {
  return (
    <p role="note" className="mb-4 rounded-2xl bg-surface2 p-4 text-sm leading-7 text-muted">
      تغییر این بخش فقط با حساب اصلی نماینده انجام می‌شود.
    </p>
  );
}
