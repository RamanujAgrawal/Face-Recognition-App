import { AlertCircle, CheckCircle2, Loader2, LogIn } from "lucide-react";
import { useAuth } from "../context/AuthContext";

export default function ProgressPanel({ jobState, onNewScan }) {
  const { signIn } = useAuth();
  if (!jobState) return null;

  const {
    status,
    stage,
    folderName,
    scannedCount,
    totalCount,
    matchedCount,
    skippedCount,
    message,
    errorCode,
    errorMessage,
  } = jobState;

  const pct =
    totalCount > 0 ? Math.min(100, Math.round((scannedCount / totalCount) * 100)) : 0;

  const isFailed = status === "failed";
  const isCompleted = status === "completed";
  const isAuthPrompt =
    errorCode === "DRIVE_AUTH_REQUIRED" || errorCode === "DRIVE_TOKEN_EXPIRED";

  return (
    <section
      className={`rounded-2xl border p-5 shadow-sm ${
        isFailed
          ? "border-rose-500/40 bg-rose-500/10"
          : isCompleted
          ? "border-emerald-500/30 bg-emerald-500/10"
          : "border-indigo-500/30 bg-white dark:bg-slate-900/80"
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          {isFailed ? (
            <AlertCircle className="h-5 w-5 shrink-0 text-rose-500" />
          ) : isCompleted ? (
            <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-500" />
          ) : (
            <Loader2 className="h-5 w-5 shrink-0 animate-spin text-indigo-500" />
          )}

          <div>
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
              {folderName ? `Folder: ${folderName}` : "Google Drive Scan"}
            </h2>
            <p className="text-xs text-slate-600 dark:text-slate-300">
              {isFailed ? errorMessage || message : message}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {skippedCount > 0 && (
            <span className="rounded-full bg-slate-200/80 px-2.5 py-0.5 text-[11px] font-medium text-slate-600 dark:bg-slate-800 dark:text-slate-400">
              {skippedCount} unreadable skipped
            </span>
          )}
          {totalCount > 0 && !isFailed && (
            <span className="rounded-full bg-indigo-500/15 px-2.5 py-0.5 font-mono text-xs font-semibold text-indigo-600 dark:text-indigo-300">
              {pct}%
            </span>
          )}
        </div>
      </div>

      {!isFailed && (
        <div className="mt-3.5 h-2 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
          {stage === "discovering" || status === "queued" ? (
            <div className="h-full w-1/3 animate-pulse rounded-full bg-indigo-500" />
          ) : (
            <div
              className={`h-full rounded-full transition-all duration-300 ${
                isCompleted ? "bg-emerald-500" : "bg-indigo-500"
              }`}
              style={{ width: `${pct}%` }}
            />
          )}
        </div>
      )}

      {isFailed && (
        <div className="mt-3 flex flex-wrap items-center gap-2">
          {isAuthPrompt && (
            <button
              type="button"
              onClick={signIn}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-indigo-500"
            >
              <LogIn className="h-3.5 w-3.5" />
              <span>Sign in with Google</span>
            </button>
          )}
          <button
            type="button"
            onClick={onNewScan}
            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            Back to Setup
          </button>
        </div>
      )}

      {isCompleted && matchedCount === 0 && (
        <p className="mt-2 text-xs text-slate-600 dark:text-slate-400">
          No photos met the similarity threshold. Try lowering the threshold closer to 0.35 or
          recording a multi-angle Live Face Video.
        </p>
      )}
    </section>
  );
}
