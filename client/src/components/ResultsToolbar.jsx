import { Archive, CheckSquare, Loader2, RotateCcw, Square } from "lucide-react";

export default function ResultsToolbar({
  totalMatches,
  selectedCount,
  isAllSelected,
  isDownloadingZip,
  sessionCleared,
  onToggleSelectAll,
  onDownloadZip,
  onNewScan,
}) {
  const isSubset = selectedCount > 0 && selectedCount < totalMatches;
  const zipLabel = isSubset
    ? `Download Selected (${selectedCount}) as ZIP`
    : "Download All as ZIP";

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900/70">
      <div className="flex flex-wrap items-center gap-3">
        <h3 className="text-sm font-bold text-slate-900 dark:text-white">
          Matched Photos ({totalMatches})
        </h3>

        {totalMatches > 0 && !sessionCleared && (
          <button
            type="button"
            onClick={onToggleSelectAll}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
          >
            {isAllSelected ? (
              <>
                <CheckSquare className="h-3.5 w-3.5 text-indigo-500" />
                <span>Deselect All</span>
              </>
            ) : (
              <>
                <Square className="h-3.5 w-3.5" />
                <span>Select All</span>
              </>
            )}
          </button>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2.5">
        {totalMatches > 0 && (
          <button
            type="button"
            disabled={isDownloadingZip || sessionCleared}
            onClick={onDownloadZip}
            className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isDownloadingZip ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                <span>Preparing ZIP...</span>
              </>
            ) : (
              <>
                <Archive className="h-4 w-4" />
                <span>{sessionCleared ? "ZIP Downloaded" : zipLabel}</span>
              </>
            )}
          </button>
        )}

        <button
          type="button"
          onClick={onNewScan}
          className="inline-flex items-center gap-1.5 rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 transition hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
        >
          <RotateCcw className="h-3.5 w-3.5" />
          <span>New Scan</span>
        </button>
      </div>
    </div>
  );
}
