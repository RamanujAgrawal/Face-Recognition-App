import { useEffect } from "react";
import { ChevronLeft, ChevronRight, Download, X } from "lucide-react";
import { resolveApiUrl } from "../api/client";

export default function LightboxModal({
  matches,
  activePhoto,
  onClose,
  onSelectPhoto,
  onDownloadSingle,
}) {
  const activeIndex = activePhoto
    ? matches.findIndex((m) => m.photo_id === activePhoto.photo_id)
    : -1;

  useEffect(() => {
    if (!activePhoto) return undefined;
    const onKeyDown = (e) => {
      if (e.key === "Escape") onClose();
      if (e.key === "ArrowLeft" && activeIndex > 0) {
        onSelectPhoto(matches[activeIndex - 1]);
      }
      if (e.key === "ArrowRight" && activeIndex < matches.length - 1) {
        onSelectPhoto(matches[activeIndex + 1]);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [activePhoto, activeIndex, matches, onClose, onSelectPhoto]);

  if (!activePhoto) return null;

  return (
    <div
      onClick={onClose}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/85 p-4 backdrop-blur-sm"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="relative flex max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl border border-slate-800 bg-slate-950 shadow-2xl"
      >
        <div className="flex items-center justify-between gap-3 border-b border-slate-800 px-4 py-3">
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold text-white">{activePhoto.filename}</p>
            <p className="truncate text-xs text-slate-400">
              Folder: {activePhoto.folder_path} • Similarity: {activePhoto.similarity.toFixed(3)} •{" "}
              {activePhoto.faces_detected} face{activePhoto.faces_detected === 1 ? "" : "s"} •{" "}
              {activePhoto.width}×{activePhoto.height}
            </p>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => onDownloadSingle(activePhoto)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-indigo-500"
            >
              <Download className="h-3.5 w-3.5" />
              <span>Download JPG</span>
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close preview"
              className="flex h-8 w-8 items-center justify-center rounded-lg text-slate-400 transition hover:bg-slate-800 hover:text-white"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="relative flex flex-1 items-center justify-center overflow-hidden bg-black p-2">
          {activeIndex > 0 && (
            <button
              type="button"
              onClick={() => onSelectPhoto(matches[activeIndex - 1])}
              aria-label="Previous photo"
              className="absolute left-3 z-10 flex h-10 w-10 items-center justify-center rounded-full bg-slate-900/80 text-white transition hover:bg-slate-800"
            >
              <ChevronLeft className="h-5 w-5" />
            </button>
          )}

          <img
            src={resolveApiUrl(activePhoto.image_url)}
            alt={activePhoto.filename}
            className="max-h-[76vh] w-auto max-w-full rounded-lg object-contain"
          />

          {activeIndex < matches.length - 1 && (
            <button
              type="button"
              onClick={() => onSelectPhoto(matches[activeIndex + 1])}
              aria-label="Next photo"
              className="absolute right-3 z-10 flex h-10 w-10 items-center justify-center rounded-full bg-slate-900/80 text-white transition hover:bg-slate-800"
            >
              <ChevronRight className="h-5 w-5" />
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
