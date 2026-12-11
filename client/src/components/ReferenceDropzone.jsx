import { useEffect, useMemo, useRef, useState } from "react";
import { FileImage, ImagePlus, Trash2, UploadCloud } from "lucide-react";

const ACCEPTED_TYPES = ".jpg,.jpeg,.png,.webp,.heic,image/jpeg,image/png,image/webp,image/heic,image/heif";
const MAX_FILES = 5;

function FilePreview({ file, onRemove, disabled }) {
  const [imgError, setImgError] = useState(false);
  const previewUrl = useMemo(() => URL.createObjectURL(file), [file]);

  useEffect(() => {
    return () => URL.revokeObjectURL(previewUrl);
  }, [previewUrl]);

  return (
    <div className="group relative aspect-square overflow-hidden rounded-xl border border-slate-200 bg-slate-100 dark:border-slate-700 dark:bg-slate-800">
      {!imgError ? (
        <img
          src={previewUrl}
          alt={file.name}
          onError={() => setImgError(true)}
          className="h-full w-full object-cover"
        />
      ) : (
        <div className="flex h-full w-full flex-col items-center justify-center p-2 text-center text-slate-500 dark:text-slate-400">
          <FileImage className="mb-1 h-6 w-6" />
          <span className="w-full truncate text-[10px] font-medium">{file.name}</span>
        </div>
      )}

      <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/75 to-transparent px-2 py-1">
        <p className="truncate text-[11px] font-medium text-white">{file.name}</p>
      </div>

      {!disabled && (
        <button
          type="button"
          onClick={onRemove}
          aria-label={`Remove ${file.name}`}
          className="absolute right-1.5 top-1.5 flex h-6 w-6 items-center justify-center rounded-full bg-slate-950/75 text-white opacity-90 transition hover:bg-rose-600"
        >
          <Trash2 className="h-3.5 w-3.5" />
        </button>
      )}
    </div>
  );
}

export default function ReferenceDropzone({ files, onChange, disabled = false }) {
  const inputRef = useRef(null);
  const [isDragging, setIsDragging] = useState(false);

  const addFiles = (incomingList) => {
    if (disabled) return;
    const incoming = Array.from(incomingList || []);
    const combined = [...files];
    for (const f of incoming) {
      if (combined.length >= MAX_FILES) break;
      const duplicate = combined.some(
        (existing) => existing.name === f.name && existing.size === f.size
      );
      if (!duplicate) {
        combined.push(f);
      }
    }
    onChange(combined);
  };

  const handleDrop = (e) => {
    e.preventDefault();
    setIsDragging(false);
    addFiles(e.dataTransfer.files);
  };

  const removeAt = (idx) => {
    onChange(files.filter((_, i) => i !== idx));
  };

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium text-slate-600 dark:text-slate-400">
          Upload 1 to 5 solo photos of the target person (clear front-facing angles work best)
        </span>
        <span className="rounded-full bg-slate-200 px-2.5 py-0.5 text-xs font-semibold text-slate-700 dark:bg-slate-800 dark:text-slate-300">
          {files.length} / {MAX_FILES}
        </span>
      </div>

      <div
        onDragOver={(e) => {
          e.preventDefault();
          if (!disabled) setIsDragging(true);
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={handleDrop}
        onClick={() => !disabled && files.length < MAX_FILES && inputRef.current?.click()}
        className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-4 py-6 text-center transition ${
          isDragging
            ? "border-indigo-500 bg-indigo-500/10"
            : "border-slate-300 bg-slate-50/70 hover:border-indigo-400 hover:bg-slate-100/80 dark:border-slate-700 dark:bg-slate-900/40 dark:hover:border-indigo-500/60 dark:hover:bg-slate-900"
        } ${disabled || files.length >= MAX_FILES ? "cursor-not-allowed opacity-60" : ""}`}
      >
        <input
          ref={inputRef}
          type="file"
          multiple
          accept={ACCEPTED_TYPES}
          disabled={disabled || files.length >= MAX_FILES}
          onChange={(e) => {
            addFiles(e.target.files);
            e.target.value = "";
          }}
          className="hidden"
        />
        <div className="mb-2 flex h-10 w-10 items-center justify-center rounded-full bg-indigo-500/15 text-indigo-500">
          {files.length > 0 ? <ImagePlus className="h-5 w-5" /> : <UploadCloud className="h-5 w-5" />}
        </div>
        <p className="text-sm font-medium text-slate-800 dark:text-slate-200">
          {files.length >= MAX_FILES
            ? "Maximum 5 reference photos selected"
            : "Drag & drop reference photos here, or click to browse"}
        </p>
        <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
          Supports JPG, PNG, WEBP, and HEIC • Solo face per photo
        </p>
      </div>

      {files.length > 0 && (
        <div className="grid grid-cols-3 gap-2.5 sm:grid-cols-5">
          {files.map((file, idx) => (
            <FilePreview
              key={`${file.name}-${file.size}-${idx}`}
              file={file}
              disabled={disabled}
              onRemove={() => removeAt(idx)}
            />
          ))}
        </div>
      )}
    </div>
  );
}
