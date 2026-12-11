import io
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import database
from app.config import settings
from app.main import app
from app.models import ApiError
from app.services import cleanup_service, drive_service, image_service
from app.services.face_service import face_service
from app.utils.zip_streamer import build_zip_stream


@pytest.fixture(autouse=True)
def isolated_temp_and_db(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "temp_dir", tmp_path / "tmp_jobs")
    monkeypatch.setattr(settings, "db_path", tmp_path / "jobs.db")
    monkeypatch.setattr(settings, "google_drive_api_key", "test_api_key")
    database.init_db()
    yield


def test_parse_drive_folder_id_variants():
    assert (
        drive_service.parse_drive_folder_id(
            "https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOpQrStUvWxYz?usp=sharing"
        )
        == "1AbCdEfGhIjKlMnOpQrStUvWxYz"
    )
    assert (
        drive_service.parse_drive_folder_id(
            "https://drive.google.com/drive/u/0/folders/1AbCdEfGhIjKlMnOpQrStUvWxYz"
        )
        == "1AbCdEfGhIjKlMnOpQrStUvWxYz"
    )
    assert (
        drive_service.parse_drive_folder_id("https://drive.google.com/open?id=1AbCdEfGhIjKlMnOpQrStUvWxYz")
        == "1AbCdEfGhIjKlMnOpQrStUvWxYz"
    )
    assert drive_service.parse_drive_folder_id("1AbCdEfGhIjKlMnOpQrStUvWxYz") == "1AbCdEfGhIjKlMnOpQrStUvWxYz"

    with pytest.raises(ApiError) as exc:
        drive_service.parse_drive_folder_id("https://drive.google.com/file/d/1AbCdEfGhIjKlMnOp/view")
    assert exc.value.code == "NOT_A_FOLDER"


def test_get_drive_service_dual_auth(monkeypatch):
    with patch("app.services.drive_service.build") as mock_build:
        drive_service.get_drive_service("ya29.test_oauth_token")
        assert mock_build.call_args.kwargs["credentials"].token == "ya29.test_oauth_token"
        assert "developerKey" not in mock_build.call_args.kwargs

        drive_service.get_drive_service(None)
        assert mock_build.call_args.kwargs["developerKey"] == "test_api_key"

    monkeypatch.setattr(settings, "google_drive_api_key", "")
    with pytest.raises(ApiError) as exc:
        drive_service.get_drive_service(None)
    assert exc.value.code == "API_KEY_NOT_CONFIGURED"


def test_translate_http_error_auth_guidance():
    resp_403 = MagicMock(status=403)
    err_403 = drive_service.HttpError(resp_403, b'{"error": {"errors": [{"reason": "notFound"}]}}')

    guest_err = drive_service.translate_http_error(err_403, using_oauth=False)
    assert guest_err.code == "DRIVE_AUTH_REQUIRED"

    oauth_err = drive_service.translate_http_error(err_403, using_oauth=True)
    assert oauth_err.code == "DRIVE_FOLDER_INACCESSIBLE"

    resp_401 = MagicMock(status=401)
    err_401 = drive_service.HttpError(resp_401, b"{}")
    expired_err = drive_service.translate_http_error(err_401, using_oauth=True)
    assert expired_err.code == "DRIVE_TOKEN_EXPIRED"


def test_image_service_rgb_conversion_and_thumbnail(tmp_path):
    src = tmp_path / "sample.png"
    dest = tmp_path / "out.jpg"
    thumb = tmp_path / "thumb.jpg"

    rgba = Image.new("RGBA", (3000, 1500), (20, 120, 220, 128))
    rgba.save(src, format="PNG")

    bgr = image_service.load_for_inference(src, max_edge=640)
    assert bgr.shape == (320, 640, 3)

    w, h = image_service.save_matched_jpg(src, dest, thumb, quality=88, thumb_max_edge=360, max_edge=2048)
    assert (w, h) == (2048, 1024)
    assert dest.exists() and thumb.exists()

    with Image.open(dest) as out_img, Image.open(thumb) as th_img:
        assert out_img.format == "JPEG"
        assert out_img.mode == "RGB"
        assert out_img.size == (2048, 1024)
        assert th_img.size == (360, 180)


def test_zip_streamer_deduplication(tmp_path):
    f1 = tmp_path / "a.jpg"
    f2 = tmp_path / "b.jpg"
    Image.new("RGB", (64, 64), (255, 0, 0)).save(f1, format="JPEG")
    Image.new("RGB", (64, 64), (0, 255, 0)).save(f2, format="JPEG")

    zs, count = build_zip_stream(
        [
            {"file_path": str(f1), "output_filename": "IMG_001.jpg"},
            {"file_path": str(f2), "output_filename": "IMG_001.jpg"},
        ]
    )
    assert count == 2
    payload = b"".join(zs)

    with zipfile.ZipFile(io.BytesIO(payload)) as zf:
        assert sorted(zf.namelist()) == ["IMG_001 (2).jpg", "IMG_001.jpg"]


def test_download_lifecycle_one_by_one_vs_combined_zip():
    with patch.object(face_service, "load_model", return_value=None):
        client = TestClient(app)

    job_id = "job_cleanup_test"
    cleanup_service.ensure_job_dirs(job_id)
    matches_dir = cleanup_service.get_job_dir(job_id) / "matches"
    matches_dir.mkdir(parents=True, exist_ok=True)
    database.create_job(
        job_id=job_id,
        auth_mode="api_key",
        reference_mode="photos",
        folder_id="folder123456",
        folder_name="Event Photos",
        threshold=0.45,
    )

    p1 = matches_dir / "p1.jpg"
    t1 = matches_dir / "p1_thumb.jpg"
    p2 = matches_dir / "p2.jpg"
    t2 = matches_dir / "p2_thumb.jpg"
    for p in (p1, t1, p2, t2):
        Image.new("RGB", (100, 100), (10, 20, 30)).save(p, format="JPEG")

    database.insert_match(
        photo_id="p1",
        job_id=job_id,
        drive_file_id="d1",
        original_name="DSC_1.HEIC",
        output_filename="DSC_1.jpg",
        folder_path="/",
        similarity=0.61,
        faces_detected=1,
        width=100,
        height=100,
        file_path=str(p1),
        thumb_path=str(t1),
    )
    database.insert_match(
        photo_id="p2",
        job_id=job_id,
        drive_file_id="d2",
        original_name="DSC_2.PNG",
        output_filename="DSC_2.jpg",
        folder_path="/Sub",
        similarity=0.55,
        faces_detected=2,
        width=100,
        height=100,
        file_path=str(p2),
        thumb_path=str(t2),
    )

    # 1. Individual photo download preserves session files
    res_single = client.get(f"/api/jobs/{job_id}/photos/p1?download=1")
    assert res_single.status_code == 200
    assert cleanup_service.get_job_dir(job_id).exists()

    # 2. Partial ZIP selection preserves session files
    res_partial = client.post(f"/api/jobs/{job_id}/download-zip", json={"photo_ids": ["p1"]})
    assert res_partial.status_code == 200
    assert res_partial.headers.get("x-session-cleared") == "false"
    assert cleanup_service.get_job_dir(job_id).exists()

    # 3. Full combined ZIP purges /tmp/<job_id>/ upon stream completion
    res_full = client.post(f"/api/jobs/{job_id}/download-zip", json={})
    assert res_full.status_code == 200
    assert res_full.headers.get("x-session-cleared") == "true"
    assert not cleanup_service.get_job_dir(job_id).exists()

    # Subsequent download returns 410 SESSION_CLEARED
    res_after = client.get(f"/api/jobs/{job_id}/photos/p1")
    assert res_after.status_code == 410
    assert res_after.json()["code"] == "SESSION_CLEARED"


def test_create_job_passes_bearer_token_without_persisting_it():
    fake_vec = np.ones(512, dtype=np.float32)
    fake_vec /= np.linalg.norm(fake_vec)

    with (
        patch.object(face_service, "load_model", return_value=None),
        patch("app.api.routes.drive_service.verify_folder_access", return_value={"id": "folder12345678", "name": "Private Event"}),
        patch.object(face_service, "extract_target_embedding_from_images", return_value=fake_vec),
        patch("app.api.routes.job_runner.run_job") as mock_run_job,
    ):
        client = TestClient(app)
        img_bytes = io.BytesIO()
        Image.new("RGB", (64, 64), (100, 100, 100)).save(img_bytes, format="JPEG")
        img_bytes.seek(0)

        res = client.post(
            "/api/jobs",
            headers={"Authorization": "Bearer secret_oauth_token_123"},
            data={"drive_url": "https://drive.google.com/drive/folders/folder12345678", "threshold": "0.45"},
            files=[("reference_images", ("me.jpg", img_bytes, "image/jpeg"))],
        )

        assert res.status_code == 202
        body = res.json()
        assert body["auth_mode"] == "oauth"
        assert mock_run_job.call_args.args[4] == "secret_oauth_token_123"

        job_row = database.get_job(body["job_id"])
        assert job_row is not None
        assert "secret_oauth_token_123" not in str(job_row)


def test_face_service_multi_face_rejection_and_video_averaging(tmp_path):
    class FakeFace:
        def __init__(self, emb):
            self.embedding = emb

    fake_app = MagicMock()
    v1 = np.zeros(512, dtype=np.float32)
    v1[0] = 3.0
    v2 = np.zeros(512, dtype=np.float32)
    v2[1] = 4.0

    # 1. Photo rejection on 0 faces or >1 faces
    p1 = tmp_path / "solo.jpg"
    p2 = tmp_path / "group.jpg"
    Image.new("RGB", (100, 100), (120, 120, 120)).save(p1, format="JPEG")
    Image.new("RGB", (100, 100), (120, 120, 120)).save(p2, format="JPEG")

    face_service._app = fake_app
    try:
        fake_app.get.return_value = []
        with pytest.raises(ApiError) as no_face:
            face_service.extract_target_embedding_from_images([p1], ["solo.jpg"])
        assert no_face.value.code == "NO_FACE_IN_REFERENCE"

        fake_app.get.return_value = [FakeFace(v1), FakeFace(v2)]
        with pytest.raises(ApiError) as multi_face:
            face_service.extract_target_embedding_from_images([p2], ["group.jpg"])
        assert multi_face.value.code == "MULTIPLE_FACES_IN_REFERENCE"

        # 2. Video extraction across multiple angles (tolerates 1 blank frame, averages single-face frames)
        import cv2

        vid_path = tmp_path / "angles.avi"
        writer = cv2.VideoWriter(
            str(vid_path),
            cv2.VideoWriter_fourcc(*"MJPG"),
            10.0,
            (120, 120),
        )
        for _ in range(10):
            writer.write(np.zeros((120, 120, 3), dtype=np.uint8))
        writer.release()

        fake_app.get.side_effect = [
            [FakeFace(v1)],
            [],
            [FakeFace(v2)],
            [FakeFace(v1)],
            [FakeFace(v2)],
            [FakeFace(v1)],
            [FakeFace(v2)],
            [FakeFace(v1)],
        ]
        target_vec, used_frames = face_service.extract_target_embedding_from_video(vid_path)
        assert used_frames == 7
        assert np.isclose(np.linalg.norm(target_vec), 1.0, atol=1e-5)
    finally:
        face_service._app = None


def test_job_runner_streaming_pipeline_deletes_incoming_files(tmp_path):
    import asyncio
    from app.services.job_runner import job_runner

    job_id = "job_stream_test"
    database.create_job(
        job_id=job_id,
        auth_mode="api_key",
        reference_mode="photos",
        folder_id="rootfolder123",
        folder_name="Wedding",
        threshold=0.45,
    )

    target_vec = np.zeros(512, dtype=np.float32)
    target_vec[0] = 1.0

    entries = [
        drive_service.DriveImageEntry(
            file_id="f1",
            name="match.png",
            extension=".png",
            folder_path="/",
            size=5_000_000,
            thumbnail_link="https://lh3.googleusercontent.com/abc=s220",
        ),
        drive_service.DriveImageEntry(
            file_id="f2",
            name="other.jpg",
            extension=".jpg",
            folder_path="/",
            size=2_000_000,
            thumbnail_link="https://lh3.googleusercontent.com/def=s220",
        ),
    ]

    def fake_download(_client, entry, dest_path, _token):
        color = (255, 0, 0) if entry.file_id == "f1" else (0, 0, 255)
        Image.new("RGB", (120, 120), color).save(dest_path, format="JPEG")
        return True

    def fake_score(bgr, _target):
        # Match only red image (BGR blue channel == 0, red channel > 200)
        if int(bgr[0, 0, 2]) > 200:
            return 0.72, 1
        return 0.21, 1

    with (
        patch("app.services.drive_service.get_drive_service", return_value=MagicMock()),
        patch("app.services.drive_service.list_drive_images_recursive", return_value=entries),
        patch("app.services.drive_service.download_image_for_detection", side_effect=fake_download),
        patch.object(face_service, "score_image", side_effect=fake_score),
    ):
        asyncio.run(
            job_runner.run_job(
                job_id=job_id,
                folder_id="rootfolder123",
                threshold=0.45,
                target_embedding=target_vec,
                access_token=None,
            )
        )

    job = database.get_job(job_id)
    assert job["status"] == "completed"
    assert job["scanned_count"] == 2
    assert job["total_count"] == 2
    assert job["matched_count"] == 1

    # Incoming /current directory must be completely empty after processing
    assert list(cleanup_service.get_current_dir(job_id).iterdir()) == []
    # Metadata-only mode: no /matches directory is written during scanning
    assert not (cleanup_service.get_job_dir(job_id) / "matches").exists()

    matches = database.list_matches(job_id)
    assert len(matches) == 1
    assert matches[0]["output_filename"] == "match.jpg"
    assert matches[0]["file_path"] == ""
    assert matches[0]["thumbnail_link"] == "https://lh3.googleusercontent.com/abc=s220"


def test_thumbnail_link_detection_fallback_and_ondemand_zip_streaming(tmp_path):
    assert (
        drive_service.rewrite_thumbnail_url("https://lh3.googleusercontent.com/x=s220", 1280)
        == "https://lh3.googleusercontent.com/x=s1280"
    )
    assert (
        drive_service.rewrite_thumbnail_url("https://lh3.googleusercontent.com/x=s220", 2048)
        == "https://lh3.googleusercontent.com/x=s2048"
    )

    # 1. Oversized fallback file (> 25 MB) without thumbnailLink is skipped safely
    oversized = drive_service.DriveImageEntry(
        file_id="big_raw",
        name="photo.heic",
        extension=".heic",
        folder_path="/",
        size=30 * 1024 * 1024,
        thumbnail_link=None,
    )
    dest = tmp_path / "big.heic"
    with patch("app.services.drive_service.download_drive_file_to_path") as mock_get_media:
        ok = drive_service.download_image_for_detection(MagicMock(), oversized, dest, None)
        assert ok is False
        assert mock_get_media.call_count == 0

    # 2. On-demand streaming single photo & ZIP directly from Drive without disk matches
    with patch.object(face_service, "load_model", return_value=None):
        client = TestClient(app)

    job_id = "job_ondemand"
    database.create_job(
        job_id=job_id,
        auth_mode="oauth",
        reference_mode="photos",
        folder_id="fld1234567890",
        folder_name="Private RAWs",
        threshold=0.45,
    )
    cleanup_service.store_job_token(job_id, "tok_in_memory")
    database.insert_match(
        photo_id="m1",
        job_id=job_id,
        drive_file_id="drv_1",
        original_name="IMG_99.PNG",
        output_filename="IMG_99.jpg",
        folder_path="/",
        similarity=0.68,
        faces_detected=1,
        width=1280,
        height=960,
        thumbnail_link="https://lh3.googleusercontent.com/p99=s220",
    )

    buf = io.BytesIO()
    Image.new("RGB", (64, 64), (10, 80, 160)).save(buf, format="JPEG")
    jpg_bytes = buf.getvalue()

    def fake_stream_match(**kwargs):
        assert kwargs["access_token"] == "tok_in_memory"
        return iter([jpg_bytes]), "IMG_99.jpg", "image/jpeg"

    with patch("app.services.drive_service.stream_match_from_drive", side_effect=fake_stream_match):
        single_res = client.get(f"/api/jobs/{job_id}/photos/m1?download=1")
        assert single_res.status_code == 200
        assert single_res.content == jpg_bytes

        zip_res = client.post(f"/api/jobs/{job_id}/download-zip", json={})
        assert zip_res.status_code == 200
        assert zip_res.headers.get("x-session-cleared") == "true"
        with zipfile.ZipFile(io.BytesIO(zip_res.content)) as zf:
            assert zf.namelist() == ["IMG_99.jpg"]
            assert zf.read("IMG_99.jpg") == jpg_bytes

    # In-memory token was cleared after full ZIP completion
    assert cleanup_service.get_job_token(job_id) is None


def test_lightweight_health_and_cors_trailing_slash_stripping(monkeypatch):
    monkeypatch.setattr(
        settings,
        "cors_origins",
        "https://driveface-app.vercel.app/, http://localhost:5173/ ",
    )
    assert settings.cors_origins_list == [
        "https://driveface-app.vercel.app",
        "http://localhost:5173",
    ]

    with patch.object(face_service, "load_model", return_value=None) as mock_load:
        with TestClient(app) as client:
            res_health = client.get("/health")
            res_root = client.get("/")

    assert res_health.status_code == 200
    assert res_health.json() == {"status": "ok"}
    assert res_root.status_code == 200
    assert res_root.json() == {"status": "ok"}
    # Startup and health checks must NOT eagerly load InsightFace into RAM
    assert mock_load.call_count == 0


def test_lazy_model_load_uses_buffalo_sc_allowed_modules_and_gc():
    import asyncio
    import sys
    import types
    import onnxruntime as ort
    from app.services.face_service import get_face_app

    captured_kwargs = {}
    captured_ort_args = {}

    class FakeFaceAnalysis:
        def __init__(self, **kwargs):
            captured_kwargs.update(kwargs)
            # Simulate InsightFace creating an ONNX Runtime session during __init__
            try:
                ort.InferenceSession("dummy.onnx")
            except Exception:
                pass

        def prepare(self, **kwargs):
            captured_kwargs["prepare"] = kwargs

    class FakeBaseSession:
        def __init__(self, path_or_bytes, sess_options=None, providers=None, **kwargs):
            captured_ort_args["enable_cpu_mem_arena"] = sess_options.enable_cpu_mem_arena
            captured_ort_args["enable_mem_pattern"] = sess_options.enable_mem_pattern
            captured_ort_args["intra_op_num_threads"] = sess_options.intra_op_num_threads
            captured_ort_args["inter_op_num_threads"] = sess_options.inter_op_num_threads
            captured_ort_args["providers"] = providers

    fake_insightface = types.ModuleType("insightface")
    fake_app_mod = types.ModuleType("insightface.app")
    fake_app_mod.FaceAnalysis = FakeFaceAnalysis
    fake_insightface.app = fake_app_mod

    face_service._app = None
    face_service._async_lock = None
    try:
        with (
            patch.dict(sys.modules, {"insightface": fake_insightface, "insightface.app": fake_app_mod}),
            patch("app.services.face_service.ort.InferenceSession", FakeBaseSession),
            patch("app.services.face_service.gc.collect") as mock_gc,
        ):
            app_instance = get_face_app()
            assert app_instance is not None
            assert face_service.is_loaded is True
            assert captured_kwargs["name"] == "buffalo_sc"
            assert captured_kwargs["allowed_modules"] == ["detection", "recognition"]
            assert captured_kwargs["prepare"] == {"ctx_id": -1, "det_size": (640, 640)}
            assert captured_ort_args == {
                "enable_cpu_mem_arena": False,
                "enable_mem_pattern": False,
                "intra_op_num_threads": 1,
                "inter_op_num_threads": 1,
                "providers": ["CPUExecutionProvider"],
            }
            assert mock_gc.call_count == 1

            # Subsequent ensure_loaded() reuses cached singleton without reloading
            asyncio.run(face_service.ensure_loaded())
            assert mock_gc.call_count == 1
            assert settings.max_image_edge == 1024
            assert settings.match_max_edge == 2048
            assert settings.output_jpg_quality == 88
            assert settings.gc_interval_images == 25
    finally:
        face_service._app = None
        face_service._async_lock = None


def test_free_bytes_disk_check_and_stale_session_cleanup():
    import os
    import time
    from collections import namedtuple

    Usage = namedtuple("Usage", ["total", "used", "free"])

    # Even if total is small and used% > 90%, >= 35 MB free passes cleanly
    with patch("app.services.cleanup_service.shutil.disk_usage", return_value=Usage(500_000_000, 460_000_000, 40 * 1024 * 1024)):
        assert cleanup_service.has_disk_headroom() is True

    # Less than 35 MB free triggers False
    with patch("app.services.cleanup_service.shutil.disk_usage", return_value=Usage(500_000_000, 470_000_000, 30 * 1024 * 1024)):
        assert cleanup_service.has_disk_headroom() is False

    # Stale session cleanup removes orphaned, completed, and >15 min folders while sparing active job
    active_dir = cleanup_service.get_job_dir("active_job")
    orphan_dir = cleanup_service.get_job_dir("orphan_job")
    completed_dir = cleanup_service.get_job_dir("done_job")
    old_processing_dir = cleanup_service.get_job_dir("old_job")
    for d in (active_dir, orphan_dir, completed_dir, old_processing_dir):
        d.mkdir(parents=True, exist_ok=True)

    database.create_job(
        job_id="active_job",
        auth_mode="api_key",
        reference_mode="photos",
        folder_id="f1",
        folder_name="Active",
        threshold=0.45,
    )
    database.create_job(
        job_id="done_job",
        auth_mode="api_key",
        reference_mode="photos",
        folder_id="f2",
        folder_name="Done",
        threshold=0.45,
    )
    database.update_job("done_job", status="completed")

    database.create_job(
        job_id="old_job",
        auth_mode="api_key",
        reference_mode="photos",
        folder_id="f3",
        folder_name="Old",
        threshold=0.45,
    )
    past = time.time() - 1000
    os.utime(old_processing_dir, (past, past))

    removed = cleanup_service.cleanup_stale_sessions(active_job_id="active_job", max_age_seconds=900)
    assert removed == 3
    assert active_dir.exists()
    assert not orphan_dir.exists()
    assert not completed_dir.exists()
    assert not old_processing_dir.exists()
    assert database.get_job("done_job")["session_cleared"] == 1

