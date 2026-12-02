export default function Loading() {
  return (
    <div
      className="resq-page-enter flex min-h-screen items-center justify-center bg-slate-50 px-4"
      role="status"
      aria-label="Loading page"
    >
      <div className="flex items-center gap-3 rounded-xl border border-slate-200 bg-white px-5 py-3 shadow-sm">
        <span className="h-4 w-4 animate-spin rounded-full border-2 border-sky-600 border-t-transparent" />
        <span className="text-sm font-medium text-slate-700">Loading ResQ…</span>
      </div>
    </div>
  );
}
