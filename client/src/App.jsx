import { useCallback, useEffect, useRef, useState } from "react";
import { CheckCircle2, Info, Loader2, RefreshCw } from "lucide-react";
import {
  createScanJob,
  deleteJobSession,
  downloadSinglePhoto,
  downloadZipArchive,
  subscribeJobEvents,
  wakeUpServer,
} from "./api/client";
import Header from "./components/Header";
import LightboxModal from "./components/LightboxModal";
import PhotoGallery from "./components/PhotoGallery";
import ProgressPanel from "./components/ProgressPanel";
import ResultsToolbar from "./components/ResultsToolbar";
import SetupForm from "./components/SetupForm";
import { useAuth } from "./context/AuthContext";

export default function App() {
  const { getValidToken, clearAuth } = useAuth();
  const [theme, setTheme] = useState(() =>
    document.documentElement.classList.contains("dark") ? "dark" : "light"
  );

  const [serverStatus, setServerStatus] = useState("checking"); // "checking" | "waking" | "ready" | "unreachable"
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isWakingOnSubmit, setIsWakingOnSubmit] = useState(false);
  const [submitError, setSubmitError] = useState(null);
  const [jobState, setJobState] = useState(null);
  const [matches, setMatches] = useState([]);
  const [selectedIds, setSelectedIds] = useState(new Set());
  const [lightboxPhoto, setLightboxPhoto] = useState(null);
  const [isDownloadingZip, setIsDownloadingZip] = useState(false);
  const [actionToast, setActionToast] = useState(null);

  const unsubscribeRef = useRef(null);

  const toggleTheme = () => {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    localStorage.setItem("theme", next);
    document.documentElement.classList.toggle("dark", next === "dark");
  };

  const runWakeupPing = useCallback(async () => {
    setServerStatus("checking");
    try {
      await wakeUpServer({
        onSlowWakeup: () => setServerStatus("waking"),
      });
      setServerStatus("ready");
    } catch {
      setServerStatus("unreachable");
    }
  }, []);

  useEffect(() => {
    runWakeupPing();
    return () => {
      unsubscribeRef.current?.();
    };
  }, [runWakeupPing]);

  const startStream = useCallback(
    (jobId) => {
      unsubscribeRef.current?.();
      unsubscribeRef.current = subscribeJobEvents(jobId, {
        onProgress: (data) => {
          setJobState((prev) => ({
            ...prev,
            status: data.status || prev?.status || "processing",
            stage: data.stage || prev?.stage || "scanning",
            discoveredFiles: data.discovered_files ?? prev?.discoveredFiles ?? 0,
            scannedCount: data.scanned_count ?? prev?.scannedCount ?? 0,
            totalCount: data.total_count ?? prev?.totalCount ?? 0,
            matchedCount: data.matched_count ?? prev?.matchedCount ?? 0,
            skippedCount: data.skipped_count ?? prev?.skippedCount ?? 0,
            message: data.message || prev?.message || "",
          }));
        },
        onMatch: (match) => {
          setMatches((prev) => {
            if (prev.some((item) => item.photo_id === match.photo_id)) return prev;
            return [...prev, match];
          });
        },
        onCompleted: (data) => {
          setJobState((prev) => ({
            ...prev,
            status: "completed",
            stage: "completed",
            scannedCount: data.scanned_count ?? prev?.scannedCount ?? 0,
            totalCount: data.total_count ?? prev?.totalCount ?? 0,
            matchedCount: data.matched_count ?? prev?.matchedCount ?? 0,
            skippedCount: data.skipped_count ?? prev?.skippedCount ?? 0,
            message: data.message || "Scan completed.",
          }));
        },
        onSnapshot: (snapshot) => {
          setJobState((prev) => ({
            ...prev,
            status: snapshot.status,
            stage: snapshot.stage,
            folderName: snapshot.folder_name,
            scannedCount: snapshot.scanned_count,
            totalCount: snapshot.total_count,
            matchedCount: snapshot.matched_count,
            skippedCount: snapshot.skipped_count,
            sessionCleared: snapshot.session_cleared,
            message: snapshot.message,
            errorCode: snapshot.error_code,
            errorMessage: snapshot.error_message,
          }));
          if (snapshot.matches?.length) {
            setMatches(snapshot.matches);
          }
        },
        onError: (err) => {
          if (err?.code === "DRIVE_TOKEN_EXPIRED") {
            clearAuth();
          }
          setJobState((prev) => ({
            ...prev,
            status: "failed",
            stage: "error",
            errorCode: err?.code || "INTERNAL_ERROR",
            errorMessage: err?.detail || "Scan failed.",
            message: err?.detail || "Scan failed.",
          }));
        },
      });
    },
    [clearAuth]
  );

  const handleStartScan = async ({ driveUrl, threshold, referenceImages, referenceVideo }) => {
    setSubmitError(null);
    setActionToast(null);
    setIsSubmitting(true);
    setIsWakingOnSubmit(serverStatus === "waking");

    try {
      const token = getValidToken();
      const created = await createScanJob({
        driveUrl,
        threshold,
        referenceImages,
        referenceVideo,
        accessToken: token,
        onSlowRequest: () => {
          setIsWakingOnSubmit(true);
          setServerStatus("waking");
        },
      });
      setServerStatus("ready");

      setMatches([]);
      setSelectedIds(new Set());
      setLightboxPhoto(null);
      setJobState({
        jobId: created.job_id,
        status: created.status,
        stage: "queued",
        folderName: created.folder_name,
        authMode: created.auth_mode,
        discoveredFiles: 0,
        scannedCount: 0,
        totalCount: 0,
        matchedCount: 0,
        skippedCount: 0,
        sessionCleared: false,
        message: "Queued for scanning...",
      });
      startStream(created.job_id);
    } catch (err) {
      if (err?.code === "DRIVE_TOKEN_EXPIRED") {
        clearAuth();
      }
      setSubmitError({
        code: err?.code || "REQUEST_FAILED",
        message: err?.message || "Failed to start scan.",
      });
    } finally {
      setIsSubmitting(false);
      setIsWakingOnSubmit(false);
    }
  };

  const handleNewScan = async () => {
    unsubscribeRef.current?.();
    if (jobState?.jobId) {
      await deleteJobSession(jobState.jobId);
    }
    setJobState(null);
    setMatches([]);
    setSelectedIds(new Set());
    setLightboxPhoto(null);
    setSubmitError(null);
    setActionToast(null);
  };

  const handleToggleSelect = (photoId) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(photoId)) {
        next.delete(photoId);
      } else {
        next.add(photoId);
      }
      return next;
    });
  };

  const isAllSelected = matches.length > 0 && selectedIds.size === matches.length;

  const handleToggleSelectAll = () => {
    if (isAllSelected) {
      setSelectedIds(new Set());
    } else {
      setSelectedIds(new Set(matches.map((m) => m.photo_id)));
    }
  };

  const handleDownloadSingle = async (photo) => {
    if (!jobState?.jobId) return;
    try {
      await downloadSinglePhoto(jobState.jobId, photo.photo_id, photo.filename, getValidToken());
    } catch (err) {
      if (err?.code === "SESSION_CLEARED") {
        setJobState((prev) => ({ ...prev, sessionCleared: true }));
      }
      setActionToast({ type: "info", text: err?.message || "Unable to download photo." });
    }
  };

  const handleDownloadZip = async () => {
    if (!jobState?.jobId) return;
    setIsDownloadingZip(true);
    setActionToast(null);
    try {
      const selectedArray = selectedIds.size > 0 ? Array.from(selectedIds) : null;
      const { sessionCleared } = await downloadZipArchive(
        jobState.jobId,
        selectedArray,
        getValidToken()
      );
      if (sessionCleared) {
        setJobState((prev) => ({ ...prev, sessionCleared: true }));
        setLightboxPhoto(null);
        setActionToast({
          type: "success",
          text: "Combined ZIP downloaded — temporary session files have been cleared from the server.",
        });
      }
    } catch (err) {
      setActionToast({ type: "info", text: err?.message || "Failed to generate ZIP archive." });
    } finally {
      setIsDownloadingZip(false);
    }
  };

  const isScanning =
    jobState?.status === "queued" || jobState?.status === "processing";

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 transition-colors dark:bg-slate-950 dark:text-slate-100">
      <Header theme={theme} onToggleTheme={toggleTheme} />

      <main className="mx-auto max-w-7xl space-y-6 px-4 py-6 sm:px-6 sm:py-8">
        {serverStatus === "waking" && (
          <div className="flex items-center gap-2.5 rounded-xl border border-indigo-500/30 bg-indigo-500/10 px-4 py-2.5 text-xs font-medium text-indigo-700 dark:text-indigo-300">
            <Loader2 className="h-4 w-4 shrink-0 animate-spin" />
            <span>Waking up server (takes ~45s on first request)...</span>
          </div>
        )}

        {serverStatus === "unreachable" && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-xs font-medium text-amber-800 dark:text-amber-300">
            <span>Server did not respond yet. It may still be starting up.</span>
            <button
              type="button"
              onClick={runWakeupPing}
              className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3 py-1 text-xs font-semibold text-white transition hover:bg-amber-500"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              <span>Retry Connection</span>
            </button>
          </div>
        )}

        {!jobState && (
          <SetupForm
            onSubmit={handleStartScan}
            isSubmitting={isSubmitting}
            isWakingServer={isWakingOnSubmit || serverStatus === "waking"}
            isScanning={isScanning}
            submitError={submitError}
            onClearError={() => setSubmitError(null)}
          />
        )}

        {jobState && (
          <>
            <ProgressPanel jobState={jobState} onNewScan={handleNewScan} />

            {actionToast && (
              <div
                className={`flex items-center gap-2.5 rounded-xl border px-4 py-3 text-xs font-medium sm:text-sm ${
                  actionToast.type === "success"
                    ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
                    : "border-amber-500/30 bg-amber-500/10 text-amber-700 dark:text-amber-300"
                }`}
              >
                {actionToast.type === "success" ? (
                  <CheckCircle2 className="h-4 w-4 shrink-0" />
                ) : (
                  <Info className="h-4 w-4 shrink-0" />
                )}
                <span>{actionToast.text}</span>
              </div>
            )}

            {(matches.length > 0 || jobState.status === "completed") && (
              <ResultsToolbar
                totalMatches={matches.length}
                selectedCount={selectedIds.size}
                isAllSelected={isAllSelected}
                isDownloadingZip={isDownloadingZip}
                sessionCleared={Boolean(jobState.sessionCleared)}
                onToggleSelectAll={handleToggleSelectAll}
                onDownloadZip={handleDownloadZip}
                onNewScan={handleNewScan}
              />
            )}

            <PhotoGallery
              matches={matches}
              selectedIds={selectedIds}
              sessionCleared={Boolean(jobState.sessionCleared)}
              onToggleSelect={handleToggleSelect}
              onOpenLightbox={setLightboxPhoto}
              onDownloadSingle={handleDownloadSingle}
            />
          </>
        )}
      </main>

      <LightboxModal
        matches={matches}
        activePhoto={lightboxPhoto}
        onClose={() => setLightboxPhoto(null)}
        onSelectPhoto={setLightboxPhoto}
        onDownloadSingle={handleDownloadSingle}
      />
    </div>
  );
}
