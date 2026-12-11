import { Check, Download, Expand, Folder } from "lucide-react";
import { resolveApiUrl } from "../api/client";

export default function PhotoCard({
  photo,
  selected,
  sessionCleared,
  onToggleSelect,
  onOpenLightbox,
  onDownloadSingle,
}) {
  const confidencePct = Math.round(photo.similarity * 100);

  return (
    <article
      className={`group relative flex flex-col overflow-hidden rounded-2xl border bg-white shadow-sm transition dark:bg-slate-900 ${
        selected
          ? "border-indigo-500 ring-2 ring-indigo-500/30"
          : "border-slate-200 hover:border-slate-300 dark:border-slate-800 dark:hover:border-slate-700"
      }`}
    >
      <div
        onClick={() => !sessionCleared && onOpenLightbox(photo)}
        className={`relative aspect-[4/3] w-full overflow-hidden bg-slate-100 dark:bg-slate-950 ${
          sessionCleared ? "cursor-default" : "cursor-pointer"
        }`}
      >
        <img
          src={resolveApiUrl(photo.thumb_url)}
          alt={photo.filename}
          loading="lazy"
          className="h-full w-full object-cover transition duration-300 group-hover:scale-[1.03]"
        />

        {/* Selection Checkbox */}
        {!sessionCleared && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onToggleSelect(photo.photo_id);
            }}
            aria-label={selected ? "Deselect photo" : "Select photo"}
            className={`absolute left-2.5 top-2.5 flex h-6 w-6 items-center justify-center rounded-md border transition ${
              selected
                ? "border-indigo-500 bg-indigo-600 text-white"
                : "border-white/70 bg-slate-950/50 text-transparent hover:border-white"
            }`}
          >
            <Check className="h-3.5 w-3.5" />
          </button>
        )}

        {/* Similarity Badge */}
        <span className="absolute right-2.5 top-2.5 rounded-full bg-slate-950/75 px-2.5 py-0.5 font-mono text-[11px] font-semibold text-emerald-300 backdrop-blur-sm">
          {photo.similarity.toFixed(2)} ({confidencePct}%)
        </span>

        {!sessionCleared && (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-black/0 opacity-0 transition group-hover:bg-black/25 group-hover:opacity-100">
            <span className="flex h-9 w-9 items-center justify-center rounded-full bg-slate-950/80 text-white">
              <Expand className="h-4 w-4" />
            </span>
          </div>
        )}
      </div>

      <div className="flex items-center justify-between gap-2 px-3 py-2.5">
        <div className="min-w-0">
          <p className="truncate text-xs font-semibold text-slate-800 dark:text-slate-100">
            {photo.filename}
          </p>
          <p className="mt-0.5 flex items-center gap-1 truncate text-[11px] text-slate-500 dark:text-slate-400">
            <Folder className="h-3 w-3 shrink-0" />
            <span className="truncate">{photo.folder_path}</span>
          </p>
        </div>

        <button
          type="button"
          disabled={sessionCleared}
          onClick={() => onDownloadSingle(photo)}
          title={sessionCleared ? "Session files cleared after ZIP download" : "Download JPG"}
          className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-slate-50 text-slate-700 transition hover:bg-indigo-600 hover:text-white disabled:cursor-not-allowed disabled:opacity-40 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:border-indigo-500 dark:hover:bg-indigo-600"
        >
          <Download className="h-3.5 w-3.5" />
        </button>
      </div>
    </article>
  );
}
