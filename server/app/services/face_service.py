from __future__ import annotations

import asyncio
import gc
import logging
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Optional

import cv2
import numpy as np
import onnxruntime as ort

from app.config import settings
from app.models import ApiError
from app.services.image_service import load_for_inference

if TYPE_CHECKING:
    from insightface.app import FaceAnalysis

logger = logging.getLogger(__name__)


def _l2_normalize(vec: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(vec))
    if norm <= 1e-12:
        raise ValueError("Zero-norm embedding encountered.")
    return (vec / norm).astype(np.float32)


class FaceService:
    """Lazy-loaded singleton wrapper around InsightFace buffalo_sc (<320 MB peak RAM)."""

    def __init__(self) -> None:
        self._app: Optional[FaceAnalysis] = None
        self._thread_lock = threading.Lock()
        self._async_lock: Optional[asyncio.Lock] = None

    @property
    def is_loaded(self) -> bool:
        return self._app is not None

    async def ensure_loaded(self) -> None:
        if self._app is not None:
            return
        if self._async_lock is None:
            self._async_lock = asyncio.Lock()
        async with self._async_lock:
            if self._app is None:
                await asyncio.to_thread(self.load_model)

    def load_model(self) -> FaceAnalysis:
        if self._app is not None:
            return self._app

        with self._thread_lock:
            if self._app is not None:
                return self._app

            original_session = ort.InferenceSession

            class LowMemInferenceSession(original_session):  # type: ignore[misc, valid-type]
                def __init__(self, path_or_bytes, sess_options=None, providers=None, **kwargs):
                    opts = sess_options or ort.SessionOptions()
                    opts.enable_cpu_mem_arena = False
                    opts.enable_mem_pattern = False
                    opts.intra_op_num_threads = 1
                    opts.inter_op_num_threads = 1
                    super().__init__(
                        path_or_bytes,
                        sess_options=opts,
                        providers=["CPUExecutionProvider"],
                        **kwargs,
                    )

            ort.InferenceSession = LowMemInferenceSession  # type: ignore[assignment]
            try:
                from insightface.app import FaceAnalysis

                app = FaceAnalysis(
                    name=settings.insightface_model,
                    root=settings.insightface_home,
                    allowed_modules=["detection", "recognition"],
                )
                app.prepare(ctx_id=-1, det_size=(settings.det_size, settings.det_size))
                gc.collect()
                self._app = app
                logger.info(
                    "Lazy-loaded InsightFace model '%s' (det_size=%d, arena=False, mem_pattern=False, intra=1, inter=1).",
                    settings.insightface_model,
                    settings.det_size,
                )
                return app
            finally:
                ort.InferenceSession = original_session  # type: ignore[assignment]

    def _require_app(self) -> FaceAnalysis:
        return self.load_model()

    def extract_target_embedding_from_images(
        self,
        image_paths: list[Path],
        filenames: list[str],
    ) -> np.ndarray:
        app = self._require_app()
        embeddings: list[np.ndarray] = []

        for path, name in zip(image_paths, filenames):
            try:
                bgr = load_for_inference(path, max_edge=settings.max_image_edge)
            except Exception as exc:
                raise ApiError(
                    400,
                    "INVALID_REFERENCE_IMAGE",
                    f"Could not decode reference image '{name}'. Upload a valid JPG, PNG, WEBP, or HEIC file.",
                ) from exc

            faces = app.get(bgr)
            if len(faces) == 0:
                raise ApiError(
                    422,
                    "NO_FACE_IN_REFERENCE",
                    f"No face detected in '{name}'. Please upload a clear photo showing your face.",
                )
            if len(faces) > 1:
                raise ApiError(
                    422,
                    "MULTIPLE_FACES_IN_REFERENCE",
                    f"Multiple faces ({len(faces)}) detected in '{name}'. Upload solo photos only, or switch to Live Face Video to capture all angles.",
                )

            embeddings.append(_l2_normalize(faces[0].embedding))

        averaged = np.mean(np.stack(embeddings, axis=0), axis=0)
        return _l2_normalize(averaged)

    def extract_target_embedding_from_video(self, video_path: Path) -> tuple[np.ndarray, int]:
        app = self._require_app()
        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            raise ApiError(
                400,
                "INVALID_REFERENCE_VIDEO",
                "Could not read the recorded video. Please try recording again.",
            )

        embeddings: list[np.ndarray] = []
        try:
            raw_total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            sampled_frames: list[np.ndarray] = []
            max_samples = 8

            if 8 <= raw_total <= 2000:
                target_indices = set(
                    int(round(i * (raw_total - 1) / (max_samples - 1)))
                    for i in range(max_samples)
                )
                idx = 0
                while len(sampled_frames) < max_samples and idx <= raw_total:
                    ok, frame = cap.read()
                    if not ok:
                        break
                    if idx in target_indices:
                        sampled_frames.append(self._resize_frame(frame, max_edge=640))
                    idx += 1
            else:
                # Fallback for WebM streams without reliable CAP_PROP_FRAME_COUNT metadata
                all_read: list[np.ndarray] = []
                frame_idx = 0
                while frame_idx < 300:
                    ok, frame = cap.read()
                    if not ok:
                        break
                    if frame_idx % 4 == 0:
                        all_read.append(self._resize_frame(frame, max_edge=640))
                    frame_idx += 1

                if all_read:
                    if len(all_read) <= max_samples:
                        sampled_frames = all_read
                    else:
                        picks = [
                            int(round(i * (len(all_read) - 1) / (max_samples - 1)))
                            for i in range(max_samples)
                        ]
                        sampled_frames = [all_read[p] for p in picks]

            for frame in sampled_frames:
                faces = app.get(frame)
                if len(faces) > 1:
                    raise ApiError(
                        422,
                        "MULTIPLE_FACES_IN_VIDEO",
                        "Multiple people were detected in the video. Please record alone in frame.",
                    )
                if len(faces) == 1:
                    embeddings.append(_l2_normalize(faces[0].embedding))
        finally:
            cap.release()

        if len(embeddings) < 2:
            raise ApiError(
                422,
                "NO_FACE_IN_VIDEO",
                "Could not capture enough clear face frames from the video. Ensure good lighting, keep your face centered, and try again.",
            )

        averaged = np.mean(np.stack(embeddings, axis=0), axis=0)
        return _l2_normalize(averaged), len(embeddings)

    @staticmethod
    def _resize_frame(frame: np.ndarray, max_edge: int = 640) -> np.ndarray:
        h, w = frame.shape[:2]
        longest = max(h, w)
        if longest <= max_edge:
            return np.ascontiguousarray(frame)
        scale = max_edge / float(longest)
        new_w = max(1, int(round(w * scale)))
        new_h = max(1, int(round(h * scale)))
        return cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_AREA)

    def score_image(self, bgr_image: np.ndarray, target_embedding: np.ndarray) -> tuple[float, int]:
        app = self._require_app()
        faces = app.get(bgr_image)
        if not faces:
            return 0.0, 0

        best_sim = -1.0
        for face in faces:
            emb = _l2_normalize(face.embedding)
            sim = float(np.dot(emb, target_embedding))
            if sim > best_sim:
                best_sim = sim
        return max(0.0, best_sim), len(faces)


face_service = FaceService()


def get_face_app() -> FaceAnalysis:
    """Thread-safe lazy singleton accessor for InsightFace buffalo_sc."""
    return face_service.load_model()
