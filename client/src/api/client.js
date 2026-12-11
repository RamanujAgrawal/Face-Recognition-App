export const API_BASE = (import.meta.env.VITE_API_URL || "http://localhost:8000").replace(/\/+$/, "");

export class ApiClientError extends Error {
  constructor(message, code = "REQUEST_FAILED", status = 500) {
    super(message);
    this.name = "ApiClientError";
    this.code = code;
    this.status = status;
  }
}

async function parseErrorResponse(res) {
  let detail = `Request failed (${res.status})`;
  let code = "REQUEST_FAILED";
  try {
    const data = await res.json();
    if (data?.detail) detail = data.detail;
    if (data?.code) code = data.code;
  } catch {
    // Keep HTTP fallback message
  }
  return new ApiClientError(detail, code, res.status);
}

export function resolveApiUrl(path) {
  if (!path) return "";
  if (path.startsWith("http://") || path.startsWith("https://")) return path;
  return `${API_BASE}${path.startsWith("/") ? "" : "/"}${path}`;
}

export async function createScanJob({
  driveUrl,
  threshold,
  referenceImages = [],
  referenceVideo = null,
  accessToken = null,
}) {
  const formData = new FormData();
  formData.append("drive_url", driveUrl.trim());
  formData.append("threshold", String(threshold));

  if (referenceVideo) {
    formData.append("reference_video", referenceVideo, referenceVideo.name || "face-scan.webm");
  } else {
    referenceImages.forEach((file) => {
      formData.append("reference_images", file, file.name);
    });
  }

  const headers = {};
  if (accessToken) {
    headers.Authorization = `Bearer ${accessToken}`;
  }

  const res = await fetch(`${API_BASE}/api/jobs`, {
    method: "POST",
    headers,
    body: formData,
  });

  if (!res.ok) {
    throw await parseErrorResponse(res);
  }
  return res.json();
}

export async function getJobStatus(jobId) {
  const res = await fetch(`${API_BASE}/api/jobs/${jobId}`);
  if (!res.ok) {
    throw await parseErrorResponse(res);
  }
  return res.json();
}

export function subscribeJobEvents(jobId, handlers) {
  let closed = false;
  let pollTimer = null;
  const eventSource = new EventSource(`${API_BASE}/api/jobs/${jobId}/events`);

  const stopAll = () => {
    if (closed) return;
    closed = true;
    eventSource.close();
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  };

  const startPollingFallback = () => {
    if (closed || pollTimer) return;
    pollTimer = setInterval(async () => {
      if (closed) return;
      try {
        const snapshot = await getJobStatus(jobId);
        handlers.onSnapshot?.(snapshot);
        if (snapshot.status === "completed") {
          handlers.onCompleted?.(snapshot);
          stopAll();
        } else if (snapshot.status === "failed") {
          handlers.onError?.({
            code: snapshot.error_code || "INTERNAL_ERROR",
            detail: snapshot.error_message || snapshot.message,
          });
          stopAll();
        }
      } catch (err) {
        if (err?.status === 404) {
          stopAll();
        }
      }
    }, 2000);
  };

  eventSource.addEventListener("progress", (evt) => {
    try {
      handlers.onProgress?.(JSON.parse(evt.data));
    } catch {
      // Ignore malformed frame
    }
  });

  eventSource.addEventListener("match", (evt) => {
    try {
      handlers.onMatch?.(JSON.parse(evt.data));
    } catch {
      // Ignore malformed frame
    }
  });

  eventSource.addEventListener("completed", (evt) => {
    try {
      handlers.onCompleted?.(JSON.parse(evt.data));
    } finally {
      stopAll();
    }
  });

  eventSource.addEventListener("error", (evt) => {
    if (evt?.data) {
      try {
        const parsed = JSON.parse(evt.data);
        handlers.onError?.(parsed);
        stopAll();
        return;
      } catch {
        // Transport-level SSE disconnect; fall back to polling
      }
    }
    if (!closed) {
      eventSource.close();
      startPollingFallback();
    }
  });

  return stopAll;
}

function triggerBlobDownload(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export async function downloadSinglePhoto(jobId, photoId, filename) {
  const res = await fetch(`${API_BASE}/api/jobs/${jobId}/photos/${photoId}?download=1`);
  if (!res.ok) {
    throw await parseErrorResponse(res);
  }
  const blob = await res.blob();
  triggerBlobDownload(blob, filename || `${photoId}.jpg`);
}

export async function downloadZipArchive(jobId, photoIds = null) {
  const res = await fetch(`${API_BASE}/api/jobs/${jobId}/download-zip`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ photo_ids: photoIds && photoIds.length ? photoIds : null }),
  });

  if (!res.ok) {
    throw await parseErrorResponse(res);
  }

  const sessionCleared = res.headers.get("X-Session-Cleared") === "true";
  const blob = await res.blob();
  triggerBlobDownload(blob, `matched_photos_${jobId.slice(0, 8)}.zip`);
  return { sessionCleared };
}

export async function deleteJobSession(jobId) {
  try {
    await fetch(`${API_BASE}/api/jobs/${jobId}`, { method: "DELETE" });
  } catch {
    // Best-effort cleanup
  }
}
