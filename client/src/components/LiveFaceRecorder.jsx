import { useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, Camera, CheckCircle2, RotateCcw, Video } from "lucide-react";

const RECORD_DURATION_MS = 5000;

const ANGLE_PROMPTS = [
  { maxRatio: 0.3, text: "Look straight at the camera" },
  { maxRatio: 0.55, text: "Turn slightly left" },
  { maxRatio: 0.8, text: "Turn slightly right" },
  { maxRatio: 1.01, text: "Tilt slightly up & down" },
];

function getSupportedMimeType() {
  if (typeof MediaRecorder === "undefined") return "";
  const candidates = [
    "video/webm;codecs=vp8",
    "video/webm;codecs=vp9",
    "video/webm",
    "video/mp4",
  ];
  return candidates.find((type) => MediaRecorder.isTypeSupported(type)) || "";
}

export default function LiveFaceRecorder({ videoFile, onChange, disabled = false }) {
  const videoPreviewRef = useRef(null);
  const streamRef = useRef(null);
  const recorderRef = useRef(null);
  const timerRef = useRef(null);

  const [cameraState, setCameraState] = useState(videoFile ? "recorded" : "idle");
  const [cameraError, setCameraError] = useState(null);
  const [progress, setProgress] = useState(0);
  const [recordedUrl, setRecordedUrl] = useState(null);

  const stopStream = useCallback(() => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((track) => track.stop());
      streamRef.current = null;
    }
    if (videoPreviewRef.current) {
      videoPreviewRef.current.srcObject = null;
    }
  }, []);

  useEffect(() => {
    return () => {
      stopStream();
      if (recordedUrl) URL.revokeObjectURL(recordedUrl);
    };
  }, [stopStream, recordedUrl]);

  useEffect(() => {
    if (cameraState === "ready" || cameraState === "recording") {
      if (videoPreviewRef.current && streamRef.current) {
        videoPreviewRef.current.srcObject = streamRef.current;
      }
    }
  }, [cameraState]);

  const requestCamera = async () => {
    setCameraError(null);
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setCameraError(
        "Live video recording is not supported in this browser. Switch to Photo Upload instead."
      );
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: {
          facingMode: "user",
          width: { ideal: 640 },
          height: { ideal: 480 },
        },
        audio: false,
      });
      streamRef.current = stream;
      setCameraState("ready");
    } catch (err) {
      if (err?.name === "NotAllowedError" || err?.name === "PermissionDeniedError") {
        setCameraError(
          "Camera permission was denied. Allow camera access in your browser address bar and try again."
        );
      } else if (err?.name === "NotFoundError") {
        setCameraError("No camera device was found on this system.");
      } else {
        setCameraError("Unable to access camera. Check permissions or use Photo Upload.");
      }
    }
  };

  const startRecording = () => {
    if (!streamRef.current || disabled) return;
    setCameraError(null);
    setProgress(0);

    const mimeType = getSupportedMimeType();
    const chunks = [];
    const options = mimeType
      ? { mimeType, videoBitsPerSecond: 1_000_000 }
      : { videoBitsPerSecond: 1_000_000 };

    const recorder = new MediaRecorder(streamRef.current, options);
    recorderRef.current = recorder;

    recorder.ondataavailable = (evt) => {
      if (evt.data && evt.data.size > 0) {
        chunks.push(evt.data);
      }
    };

    recorder.onstop = () => {
      const finalType = recorder.mimeType || mimeType || "video/webm";
      const ext = finalType.includes("mp4") ? "mp4" : "webm";
      const blob = new Blob(chunks, { type: finalType });
      const file = new File([blob], `face-angles.${ext}`, { type: finalType });

      if (recordedUrl) URL.revokeObjectURL(recordedUrl);
      const nextUrl = URL.createObjectURL(blob);
      setRecordedUrl(nextUrl);
      onChange(file);
      stopStream();
      setCameraState("recorded");
    };

    recorder.start(250);
    setCameraState("recording");

    const startedAt = Date.now();
    timerRef.current = setInterval(() => {
      const elapsed = Date.now() - startedAt;
      const ratio = Math.min(1, elapsed / RECORD_DURATION_MS);
      setProgress(ratio);
      if (elapsed >= RECORD_DURATION_MS) {
        clearInterval(timerRef.current);
        timerRef.current = null;
        if (recorder.state === "recording") {
          recorder.stop();
        }
      }
    }, 80);
  };

  const handleRetake = async () => {
    onChange(null);
    if (recordedUrl) {
      URL.revokeObjectURL(recordedUrl);
      setRecordedUrl(null);
    }
    setProgress(0);
    await requestCamera();
  };

  const currentPrompt =
    ANGLE_PROMPTS.find((item) => progress <= item.maxRatio)?.text || ANGLE_PROMPTS[0].text;
  const secondsLeft = Math.max(0, Math.ceil((RECORD_DURATION_MS * (1 - progress)) / 1000));

  return (
    <div className="space-y-3">
      <p className="text-xs text-slate-600 dark:text-slate-400">
        Record a 5-second live clip capturing front, left, right, and tilted angles of your face alone
        in frame.
      </p>

      {cameraError && (
        <div className="flex items-start gap-2.5 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-700 dark:text-rose-300">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{cameraError}</span>
        </div>
      )}

      {cameraState === "idle" && (
        <div className="flex flex-col items-center justify-center rounded-xl border-2 border-dashed border-slate-300 bg-slate-50/70 px-4 py-8 text-center dark:border-slate-700 dark:bg-slate-900/40">
          <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-indigo-500/15 text-indigo-500">
            <Camera className="h-6 w-6" />
          </div>
          <p className="text-sm font-semibold text-slate-800 dark:text-slate-200">
            Camera permission required for multi-angle face capture
          </p>
          <p className="mt-1 max-w-md text-xs text-slate-500 dark:text-slate-400">
            Video is used only to compute your face matching profile and is discarded immediately
            when scanning starts.
          </p>
          <button
            type="button"
            onClick={requestCamera}
            disabled={disabled}
            className="mt-4 inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-indigo-500 disabled:opacity-60"
          >
            <Video className="h-4 w-4" />
            <span>Allow Camera & Preview</span>
          </button>
        </div>
      )}

      {(cameraState === "ready" || cameraState === "recording") && (
        <div className="overflow-hidden rounded-xl border border-slate-300 bg-black dark:border-slate-700">
          <div className="relative mx-auto aspect-video max-h-[320px] w-full bg-slate-950">
            <video
              ref={videoPreviewRef}
              autoPlay
              playsInline
              muted
              className="h-full w-full -scale-x-100 object-cover"
            />
            <div className="pointer-events-none absolute inset-0 flex items-center justify-center">
              <div
                className={`h-44 w-36 rounded-full border-2 transition-colors sm:h-52 sm:w-40 ${
                  cameraState === "recording"
                    ? "border-emerald-400 shadow-[0_0_0_9999px_rgba(0,0,0,0.42)]"
                    : "border-white/70 shadow-[0_0_0_9999px_rgba(0,0,0,0.35)]"
                }`}
              />
            </div>

            {cameraState === "recording" && (
              <div className="absolute inset-x-3 top-3 flex items-center justify-between gap-2">
                <span className="inline-flex items-center gap-1.5 rounded-full bg-rose-600/90 px-2.5 py-1 text-xs font-semibold text-white">
                  <span className="h-2 w-2 animate-pulse rounded-full bg-white" />
                  REC • {secondsLeft}s
                </span>
                <span className="rounded-full bg-slate-950/80 px-3 py-1 text-xs font-semibold text-white backdrop-blur-sm">
                  {currentPrompt}
                </span>
              </div>
            )}
          </div>

          {cameraState === "recording" ? (
            <div className="h-1.5 w-full bg-slate-800">
              <div
                className="h-full bg-emerald-500 transition-all duration-75"
                style={{ width: `${Math.round(progress * 100)}%` }}
              />
            </div>
          ) : (
            <div className="flex items-center justify-between gap-3 bg-slate-900 px-4 py-3">
              <span className="text-xs text-slate-300">
                Center your face inside the oval, then click Record.
              </span>
              <button
                type="button"
                onClick={startRecording}
                disabled={disabled}
                className="inline-flex items-center gap-2 rounded-lg bg-rose-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-rose-500"
              >
                <span className="h-2.5 w-2.5 rounded-full bg-white" />
                <span>Start 5s Recording</span>
              </button>
            </div>
          )}
        </div>
      )}

      {cameraState === "recorded" && recordedUrl && (
        <div className="overflow-hidden rounded-xl border border-emerald-500/40 bg-slate-950">
          <video
            src={recordedUrl}
            controls
            playsInline
            className="mx-auto max-h-[280px] w-full bg-black object-contain"
          />
          <div className="flex flex-wrap items-center justify-between gap-2 bg-slate-900 px-4 py-2.5">
            <span className="inline-flex items-center gap-1.5 text-xs font-medium text-emerald-400">
              <CheckCircle2 className="h-4 w-4" />
              <span>Multi-angle face video ready ({(videoFile?.size / 1024).toFixed(0)} KB)</span>
            </span>
            {!disabled && (
              <button
                type="button"
                onClick={handleRetake}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:bg-slate-700"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                <span>Retake Video</span>
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
