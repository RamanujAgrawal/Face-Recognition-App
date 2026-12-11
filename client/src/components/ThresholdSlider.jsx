import { SlidersHorizontal } from "lucide-react";

export default function ThresholdSlider({ value, onChange, disabled = false }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-900/50">
      <div className="mb-2 flex items-center justify-between gap-2">
        <label
          htmlFor="similarity-threshold"
          className="flex items-center gap-2 text-sm font-semibold text-slate-800 dark:text-slate-200"
        >
          <SlidersHorizontal className="h-4 w-4 text-indigo-500" />
          <span>Match Similarity Threshold</span>
        </label>
        <span className="rounded-md bg-indigo-500/15 px-2.5 py-0.5 font-mono text-xs font-semibold text-indigo-600 dark:text-indigo-300">
          {value.toFixed(2)} cosine
        </span>
      </div>

      <input
        id="similarity-threshold"
        type="range"
        min="0.30"
        max="0.70"
        step="0.01"
        value={value}
        disabled={disabled}
        onChange={(e) => onChange(parseFloat(e.target.value))}
        className="h-2 w-full cursor-pointer appearance-none rounded-lg bg-slate-200 disabled:cursor-not-allowed disabled:opacity-60 dark:bg-slate-800"
      />

      <div className="mt-2 flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
        <span>0.30 • Loose (more results)</span>
        <span className="hidden sm:inline">Default: 0.45</span>
        <span>Strict (higher precision) • 0.70</span>
      </div>
    </div>
  );
}
