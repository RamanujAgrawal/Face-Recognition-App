import { useState } from "react";
import {
  AlertTriangle,
  Camera,
  FolderSearch,
  Globe,
  Images,
  Loader2,
  Lock,
  LogIn,
  Play,
} from "lucide-react";
import { useAuth } from "../context/AuthContext";
import { validateDriveFolderInput } from "../utils/driveUrl";
import LiveFaceRecorder from "./LiveFaceRecorder";
import ReferenceDropzone from "./ReferenceDropzone";
import ThresholdSlider from "./ThresholdSlider";

export default function SetupForm({
  onSubmit,
  isSubmitting,
  isWakingServer,
  isScanning,
  submitError,
  onClearError,
}) {
  const { isSignedIn, signIn, authError } = useAuth();
  const [driveUrl, setDriveUrl] = useState("");
  const [refMode, setRefMode] = useState("photos"); // "photos" | "video"
  const [referenceImages, setReferenceImages] = useState([]);
  const [referenceVideo, setReferenceVideo] = useState(null);
  const [threshold, setThreshold] = useState(0.45);
  const [touchedUrl, setTouchedUrl] = useState(false);

  const urlCheck = validateDriveFolderInput(driveUrl);
  const disabled = isSubmitting || isScanning;

  const hasValidReference =
    refMode === "photos" ? referenceImages.length >= 1 : Boolean(referenceVideo);

  const canSubmit = urlCheck.valid && hasValidReference && !disabled;

  const handleSubmit = (e) => {
    e.preventDefault();
    setTouchedUrl(true);
    if (!canSubmit) return;

    onSubmit({
      driveUrl: driveUrl.trim(),
      threshold,
      referenceImages: refMode === "photos" ? referenceImages : [],
      referenceVideo: refMode === "video" ? referenceVideo : null,
    });
  };

  const switchToVideoMode = () => {
    setRefMode("video");
    setReferenceImages([]);
    onClearError?.();
  };

  const needsGoogleAuth =
    submitError?.code === "DRIVE_AUTH_REQUIRED" ||
    submitError?.code === "DRIVE_TOKEN_EXPIRED" ||
    submitError?.code === "API_KEY_NOT_CONFIGURED";

  const needsMultiFaceFallback = submitError?.code === "MULTIPLE_FACES_IN_REFERENCE";

  return (
    <form
      onSubmit={handleSubmit}
      className="space-y-6 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900/70 sm:p-6"
    >
      {/* Google Drive Folder URL */}
      <div className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <label
            htmlFor="drive-folder-url"
            className="flex items-center gap-2 text-sm font-semibold text-slate-800 dark:text-slate-200"
          >
            <FolderSearch className="h-4 w-4 text-indigo-500" />
            <span>Google Drive Folder Link</span>
          </label>

          {isSignedIn ? (
            <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-medium text-emerald-700 dark:text-emerald-300">
              <Lock className="h-3 w-3" />
              <span>Private &amp; Public Folders Enabled</span>
            </span>
          ) : (
            <span className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-600 dark:bg-slate-800 dark:text-slate-300">
              <Globe className="h-3 w-3" />
              <span>Guest Mode • Public Links</span>
            </span>
          )}
        </div>

        <input
          id="drive-folder-url"
          type="text"
          value={driveUrl}
          disabled={disabled}
          onBlur={() => setTouchedUrl(true)}
          onChange={(e) => {
            setDriveUrl(e.target.value);
            if (submitError) onClearError?.();
          }}
          placeholder="https://drive.google.com/drive/folders/..."
          className="w-full rounded-xl border border-slate-300 bg-white px-3.5 py-2.5 text-sm text-slate-900 placeholder-slate-400 shadow-sm outline-none transition focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 disabled:cursor-not-allowed disabled:opacity-60 dark:border-slate-700 dark:bg-slate-950 dark:text-white dark:placeholder-slate-500"
        />

        {touchedUrl && driveUrl.trim() && !urlCheck.valid ? (
          <p className="text-xs font-medium text-rose-600 dark:text-rose-400">{urlCheck.error}</p>
        ) : (
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Recursively scans nested subfolders and Shared Drives.{" "}
            {!isSignedIn && (
              <>
                For private folders,{" "}
                <button
                  type="button"
                  onClick={signIn}
                  className="font-semibold text-indigo-600 hover:underline dark:text-indigo-400"
                >
                  sign in with Google
                </button>
                .
              </>
            )}
          </p>
        )}
      </div>

      {/* Reference Target Section */}
      <div className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="text-sm font-semibold text-slate-800 dark:text-slate-200">
            Target Person Reference
          </span>

          <div className="inline-flex rounded-lg border border-slate-200 bg-slate-100 p-0.5 dark:border-slate-800 dark:bg-slate-950">
            <button
              type="button"
              disabled={disabled}
              onClick={() => {
                setRefMode("photos");
                onClearError?.();
              }}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-semibold transition ${
                refMode === "photos"
                  ? "bg-white text-slate-900 shadow-sm dark:bg-slate-800 dark:text-white"
                  : "text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white"
              }`}
            >
              <Images className="h-3.5 w-3.5" />
              <span>Upload Photos (1–5)</span>
            </button>
            <button
              type="button"
              disabled={disabled}
              onClick={() => {
                setRefMode("video");
                onClearError?.();
              }}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-semibold transition ${
                refMode === "video"
                  ? "bg-white text-slate-900 shadow-sm dark:bg-slate-800 dark:text-white"
                  : "text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white"
              }`}
            >
              <Camera className="h-3.5 w-3.5" />
              <span>Live Face Video</span>
            </button>
          </div>
        </div>

        {refMode === "photos" ? (
          <ReferenceDropzone
            files={referenceImages}
            onChange={(files) => {
              setReferenceImages(files);
              if (submitError) onClearError?.();
            }}
            disabled={disabled}
          />
        ) : (
          <LiveFaceRecorder
            videoFile={referenceVideo}
            onChange={(file) => {
              setReferenceVideo(file);
              if (submitError) onClearError?.();
            }}
            disabled={disabled}
          />
        )}
      </div>

      {/* Similarity Threshold */}
      <ThresholdSlider value={threshold} onChange={setThreshold} disabled={disabled} />

      {/* Auth / Submit Errors */}
      {(authError || submitError) && (
        <div className="space-y-2.5 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-700 dark:text-rose-300">
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <p className="text-xs leading-relaxed sm:text-sm">
              {submitError?.message || authError}
            </p>
          </div>

          <div className="flex flex-wrap gap-2 pl-6">
            {needsGoogleAuth && (
              <button
                type="button"
                onClick={signIn}
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-indigo-500"
              >
                <LogIn className="h-3.5 w-3.5" />
                <span>Sign in with Google</span>
              </button>
            )}

            {needsMultiFaceFallback && (
              <button
                type="button"
                onClick={switchToVideoMode}
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-indigo-500"
              >
                <Camera className="h-3.5 w-3.5" />
                <span>Record Live Face Video Instead</span>
              </button>
            )}
          </div>
        </div>
      )}

      {/* Submit CTA */}
      <div className="flex justify-end">
        <button
          type="submit"
          disabled={!canSubmit}
          className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-5 py-3 text-sm font-semibold text-white shadow-sm shadow-indigo-600/20 transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50 sm:w-auto"
        >
          {isSubmitting ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" />
              <span>
                {isWakingServer
                  ? "Waking up server (takes ~45s on first request)..."
                  : "Preparing Scan..."}
              </span>
            </>
          ) : (
            <>
              <Play className="h-4 w-4 fill-current" />
              <span>Scan Folder &amp; Extract Photos</span>
            </>
          )}
        </button>
      </div>
    </form>
  );
}
