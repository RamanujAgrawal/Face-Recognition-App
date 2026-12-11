export const API_BASE = (import.meta.env.VITE_API_URL || "http://localhost:8000").replace(/\/+$/, "");
export const REQUEST_TIMEOUT_MS = 90000;
export const COLD_START_HINT_DELAY_MS = 4000;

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

async function fetchWithTimeout(url, options = {}, timeoutMs = REQUEST_TIMEOUT_MS) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...options, signal: controller.signal });
  } catch (err) {
    if (err?.name === "AbortError") {
      throw new ApiClientError(
        "Request timed out after 90 seconds while waiting for the server.",
        "REQUEST_TIMEOUT",
        504
      );
    }
    throw new ApiClientError(
      "Could not reach the backend server. Please verify it is running and try again.",
      "NETWORK_ERROR",
      0
    );
  } finally {
    clearTimeout(timer);
  }
}

export function resolveApiUrl(path) {
  if (!path) return "";
  if (path.startsWith("http://") || path.startsWith("https://")) return path;
  return `${API_BASE}${path.startsWith("/") ? "" : "/"}${path}`;
}

export async function wakeUpServer({ onSlowWakeup, timeoutMs = REQUEST_TIMEOUT_MS } = {}) {
  const startedAt = Date.now();
  const slowTimer = setTimeout(() => {
    onSlowWakeup?.();
  }, COLD_START_HINT_DELAY_MS);

  try {
    while (true) {
      const elapsed = Date.now() - startedAt;
      const remaining = Math.max(5000, timeoutMs - elapsed);
      try {
        const res = await fetchWithTimeout(`${API_BASE}/health`, { method: "GET" }, remaining);
        if (res.ok) {
          return await res.json();
        }
        // Retry briefly on cold-start 502/503/504 responses from proxy while container boots
        if (res.status < 500 || Date.now() - startedAt >= timeoutMs - 3000) {
          throw await parseErrorResponse(res);
        }
      } catch (err) {
        if (Date.now() - startedAt >= timeoutMs - 3000) {
          throw err;
        }
      }
      await new Promise((resolve) => setTimeout(resolve, 2500));
    }
  } finally {
    clearTimeout(slowTimer);
  }
}

export async function createScanJob({
  driveUrl,
  threshold,
  referenceImages = [],
  referenceVideo = null,
  accessToken = null,
  onSlowRequest = null,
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

  const slowTimer = onSlowRequest
    ? setTimeout(() => {
        onSlowRequest();
      }, COLD_START_HINT_DELAY_MS)
    : null;

  try {
    const res = await fetchWithTimeout(
      `${API_BASE}/api/jobs`,
      {
        method: "POST",
        headers,
        body: formData,
      },
      REQUEST_TIMEOUT_MS
    );

    if (!res.ok) {
      throw await parseErrorResponse(res);
    }
    return res.json();
  } finally {
    if (slowTimer) clearTimeout(slowTimer);
  }
}

export async function getJobStatus(jobId) {
  const res = await fetchWithTimeout(`${API_BASE}/api/jobs/${jobId}`, {}, REQUEST_TIMEOUT_MS);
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

export async function downloadSinglePhoto(jobId, photoId, filename, accessToken = null) {
  const headers = accessToken ? { Authorization: `Bearer ${accessToken}` } : {};
  const res = await fetchWithTimeout(
    `${API_BASE}/api/jobs/${jobId}/photos/${photoId}?download=1`,
    { headers },
    REQUEST_TIMEOUT_MS
  );
  if (!res.ok) {
    throw await parseErrorResponse(res);
  }
  const blob = await res.blob();
  triggerBlobDownload(blob, filename || `${photoId}.jpg`);
}

export async function downloadZipArchive(jobId, photoIds = null, accessToken = null) {
  const headers = { "Content-Type": "application/json" };
  if (accessToken) {
    headers.Authorization = `Bearer ${accessToken}`;
  }
  const res = await fetchWithTimeout(
    `${API_BASE}/api/jobs/${jobId}/download-zip`,
    {
      method: "POST",
      headers,
      body: JSON.stringify({ photo_ids: photoIds && photoIds.length ? photoIds : null }),
    },
    REQUEST_TIMEOUT_MS
  );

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
    await fetchWithTimeout(`${API_BASE}/api/jobs/${jobId}`, { method: "DELETE" }, 15000);
  } catch {
    // Best-effort cleanup
  }
}
