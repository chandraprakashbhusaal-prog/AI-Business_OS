"""Tests for private media editor APIs; external processing and PostgreSQL are mocked."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
import json
import struct
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
import zlib
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
import app as app_module  # noqa: E402


class FakeCursor:
    def __init__(self):
        self.queries = []
        self.executemany_queries = []
        self.fetchone_results = []
        self.fetchall_results = []
        self.rowcount = 1

    def execute(self, query, params=None):
        self.queries.append((query, params))

    def executemany(self, query, params):
        self.executemany_queries.append((query, params))

    def fetchone(self):
        return self.fetchone_results.pop(0) if self.fetchone_results else None

    def fetchall(self):
        return self.fetchall_results

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor

    def cursor(self):
        return self._cursor

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class FakeHttpResponse:
    def __init__(self, content, content_type="image/png"):
        self.content = content
        self.headers = {"Content-Type": content_type}

    def read(self, _limit):
        return self.content

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class FakeHttpOpener:
    def __init__(self, response):
        self.response = response
        self.request = None

    def open(self, request, timeout):
        self.request = request
        self.timeout = timeout
        return self.response


def transparent_png():
    def chunk(name, data):
        return (
            struct.pack(">I", len(data)) + name + data
            + struct.pack(">I", zlib.crc32(name + data) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00\x00"))
        + chunk(b"IEND", b"")
    )


class MediaEditorTests(unittest.TestCase):
    user = (7, "CEO", "ceo@example.test", "tenant_admin", "active", 11,
            "Acme", "Acme Business", "active")

    def setUp(self):
        app_module.app.config.update(TESTING=True)
        self.client = app_module.app.test_client()
        self.cursor = FakeCursor()
        self.db_patch = patch.object(
            app_module, "get_connection", lambda: FakeConnection(self.cursor)
        )
        self.db_patch.start()
        self.addCleanup(self.db_patch.stop)
        self.user_patch = patch.object(
            app_module, "require_active_workspace", return_value=(self.user, None)
        )
        self.user_patch.start()
        self.addCleanup(self.user_patch.stop)
        with self.client.session_transaction() as session:
            session["csrf_token"] = "test-csrf"

    def post(self, url, data):
        return self.client.post(
            url, json=data, headers={"X-CSRF-Token": "test-csrf"}
        )

    def test_editor_project_stores_tenant_owned_image_and_json_state(self):
        asset_id = uuid.uuid4()
        self.cursor.fetchall_results = [(asset_id, "image/png")]
        response = self.post("/api/media/editor-projects", {
            "title": "Product promotion",
            "media_type": "image",
            "source_media_id": str(asset_id),
            "edit_state": {"brightness": 112, "overlay_text": "New product"},
        })

        self.assertEqual(response.status_code, 201)
        self.assertTrue(response.get_json()["project_id"])
        asset_query = self.cursor.queries[0]
        self.assertIn("tenant_id=%s", asset_query[0])
        self.assertEqual(asset_query[1][0], self.user[5])
        insert = self.cursor.queries[1]
        self.assertIn("INSERT INTO media_editor_projects", insert[0])
        self.assertIn('"overlay_text": "New product"', insert[1][-1])

    def test_editor_project_rejects_an_asset_from_another_tenant(self):
        asset_id = uuid.uuid4()
        self.cursor.fetchall_results = []
        response = self.post("/api/media/editor-projects", {
            "title": "Private image",
            "media_type": "image",
            "source_media_id": str(asset_id),
            "edit_state": {},
        })
        self.assertEqual(response.status_code, 404)
        self.assertEqual(len(self.cursor.queries), 1)

    def test_editor_state_size_is_bounded_before_database_access(self):
        response = self.post("/api/media/editor-projects", {
            "title": "Large state",
            "media_type": "image",
            "source_media_id": str(uuid.uuid4()),
            "edit_state": {"notes": "x" * 21000},
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.cursor.queries, [])

    def test_editor_state_accepts_text_and_background_controls(self):
        asset_id = uuid.uuid4()
        self.cursor.fetchall_results = [(asset_id, "image/png")]
        response = self.post("/api/media/editor-projects", {
            "title": "Product promotion",
            "media_type": "image",
            "source_media_id": str(asset_id),
            "edit_state": {
                "overlay_text": "New product",
                "overlay_color": "#102030",
                "overlay_x": 35,
                "overlay_y": 60,
                "background_color": "#ffffff",
            },
        })
        self.assertEqual(response.status_code, 201)
        self.assertIn('"overlay_x": 35', self.cursor.queries[-1][1][-1])

    def test_editor_state_rejects_invalid_overlay_color_before_database_access(self):
        response = self.post("/api/media/editor-projects", {
            "title": "Invalid color",
            "media_type": "image",
            "source_media_id": str(uuid.uuid4()),
            "edit_state": {"overlay_color": "red"},
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.cursor.queries, [])

    def test_background_removal_saves_a_tenant_scoped_png_copy(self):
        asset_id = uuid.uuid4()
        self.cursor.fetchone_results = [("source.png", "product.png", "image/png")]
        output = transparent_png()
        with tempfile.TemporaryDirectory() as temporary_directory:
            media_dir = Path(temporary_directory)
            (media_dir / "source.png").write_bytes(b"\x89PNG\r\n\x1a\nsource")
            opener = FakeHttpOpener(FakeHttpResponse(output))
            with patch.object(app_module, "UPLOAD_DIR", media_dir), patch.object(
                app_module.urllib.request, "build_opener",
                return_value=opener,
            ):
                response = self.post(f"/api/media/{asset_id}/remove-background", {})

            self.assertEqual(response.status_code, 201, response.get_json())
            media = response.get_json()["media"]
            output_path = media_dir / f"{uuid.UUID(media['id']).hex}.png"
            self.assertEqual(output_path.read_bytes(), output)
            self.assertEqual(media["mime_type"], "image/png")
            query, params = self.cursor.queries[0]
            self.assertIn("tenant_id=%s", query)
            self.assertEqual(params, (asset_id, self.user[5]))
            insert = self.cursor.queries[1]
            self.assertIn("INSERT INTO media_assets", insert[0])
            self.assertEqual(insert[1][1:3], (self.user[5], self.user[0]))
            request = opener.request
            self.assertIn(b'name="file"', request.data)
            self.assertIn(b'name="model"', request.data)
            self.assertIn(b"\r\nu2net\r\n", request.data)
            self.assertEqual(opener.timeout, 300)

    def test_background_removal_rejects_invalid_service_output(self):
        asset_id = uuid.uuid4()
        self.cursor.fetchone_results = [("source.png", "product.png", "image/png")]
        with tempfile.TemporaryDirectory() as temporary_directory:
            media_dir = Path(temporary_directory)
            (media_dir / "source.png").write_bytes(b"\x89PNG\r\n\x1a\nsource")
            opener = FakeHttpOpener(FakeHttpResponse(b"not an image"))
            with patch.object(app_module, "UPLOAD_DIR", media_dir), patch.object(
                app_module.urllib.request, "build_opener",
                return_value=opener,
            ):
                response = self.post(f"/api/media/{asset_id}/remove-background", {})
        self.assertEqual(response.status_code, 502)
        self.assertFalse(response.get_json()["success"])
        self.assertEqual(len(self.cursor.queries), 1)

    def test_platform_drafts_share_private_media_and_keep_approval_flow(self):
        asset_id = uuid.uuid4()
        created_at = datetime.now(timezone.utc)
        self.cursor.fetchall_results = [(asset_id,)]
        self.cursor.fetchone_results = [
            (41, "draft", created_at),
            (42, "draft", created_at),
        ]
        response = self.post("/api/content/drafts", {
            "title": "Product post",
            "content_type": "social media post",
            "platforms": ["facebook", "instagram"],
            "content": "Introducing our new product.",
            "media_ids": [str(asset_id)],
        })

        self.assertEqual(response.status_code, 201, response.get_json())
        self.assertEqual(
            [draft["id"] for draft in response.get_json()["drafts"]],
            [41, 42],
        )
        self.assertEqual(len(self.cursor.executemany_queries), 2)
        self.assertEqual(
            self.cursor.executemany_queries[0][1],
            [(41, asset_id, self.user[5])],
        )
        self.assertIn("content_draft_media", self.cursor.executemany_queries[1][0])

    def test_platform_drafts_reject_media_from_another_tenant(self):
        self.cursor.fetchall_results = []
        response = self.post("/api/content/drafts", {
            "platforms": ["facebook"],
            "content": "A caption",
            "media_ids": [str(uuid.uuid4())],
        })
        self.assertEqual(response.status_code, 404)
        self.assertEqual(len(self.cursor.queries), 1)
        self.assertEqual(self.cursor.executemany_queries, [])

    def test_submit_content_is_scheduled_without_ceo_approval(self):
        draft_id = 91
        future = datetime.now(timezone.utc).replace(microsecond=0)
        future = future + timedelta(hours=2)
        self.cursor.fetchone_results = [
            (draft_id, "Product launch", "Introducing the product.", "facebook",
             ["facebook"], future, "social media post"),
            (77,),
        ]
        response = self.client.post(
            f"/api/content/drafts/{draft_id}/submit",
            headers={"X-CSRF-Token": "test-csrf"},
        )
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["status"], "scheduled")
        self.assertEqual(payload["publishing_jobs"][0]["status"], "QUEUED")
        self.assertFalse(any("approval_requests" in query for query, _params in self.cursor.queries))

    def test_immediate_submit_records_disconnected_platform_failure(self):
        draft_id = 92
        self.cursor.fetchone_results = [
            (draft_id, "Product launch", "Introducing the product.", "facebook",
             ["facebook"], None, "social media post"),
            (78,),
        ]
        response = self.client.post(
            f"/api/content/drafts/{draft_id}/submit",
            headers={"X-CSRF-Token": "test-csrf"},
        )
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["status"], "failed")
        self.assertEqual(payload["publishing_jobs"][0]["status"], "FAILED")
        self.assertIn("not connected", payload["publishing_jobs"][0]["error"].lower())

    def test_editor_project_reloads_and_updates_tenant_scoped_saved_state(self):
        project_id = uuid.uuid4()
        source_id = uuid.uuid4()
        saved_state = {"brightness": 125, "rotation": 90}
        self.cursor.fetchone_results = [(
            project_id, self.user[0], "Product", "image", source_id, None,
            saved_state, datetime.now(timezone.utc),
        )]
        response = self.client.get(f"/api/media/editor-projects/{project_id}")
        self.assertEqual(response.status_code, 200)
        project = response.get_json()["project"]
        self.assertEqual(project["edit_state"], saved_state)
        self.assertEqual(project["source_media_id"], str(source_id))
        self.assertIn("tenant_id=%s", self.cursor.queries[-1][0])
        self.assertEqual(self.cursor.queries[-1][1], (project_id, self.user[5]))

        self.cursor.fetchone_results = [(
            self.user[0], "Product", "image", source_id, None, saved_state,
        )]
        response = self.client.patch(
            f"/api/media/editor-projects/{project_id}",
            json={"title": "Product v2", "edit_state": {"brightness": 90}},
            headers={"X-CSRF-Token": "test-csrf"},
        )
        self.assertEqual(response.status_code, 200)
        update_query, update_params = self.cursor.queries[-1]
        self.assertIn("UPDATE media_editor_projects", update_query)
        self.assertIn("tenant_id=%s", update_query)
        self.assertEqual(update_params[0], "Product v2")
        self.assertEqual(update_params[1], source_id)
        self.assertEqual(update_params[3], '{"brightness": 90}')

    def test_editor_project_can_switch_to_a_tenant_owned_processed_source(self):
        project_id = uuid.uuid4()
        original_id = uuid.uuid4()
        processed_id = uuid.uuid4()
        self.cursor.fetchone_results = [
            (self.user[0], "Product", "image", original_id, None, {}),
            (processed_id, "image/png"),
        ]
        response = self.client.patch(
            f"/api/media/editor-projects/{project_id}",
            json={
                "title": "Product",
                "source_media_id": str(processed_id),
                "output_media_id": None,
                "edit_state": {"overlay_text": "New product"},
            },
            headers={"X-CSRF-Token": "test-csrf"},
        )
        self.assertEqual(response.status_code, 200)
        source_query, source_params = self.cursor.queries[-2]
        self.assertIn("tenant_id=%s", source_query)
        self.assertEqual(source_params, (processed_id, self.user[5]))
        update_query, update_params = self.cursor.queries[-1]
        self.assertIn("source_media_id=%s", update_query)
        self.assertEqual(update_params[1], processed_id)

    def test_editor_project_rejects_processed_source_from_another_tenant(self):
        project_id = uuid.uuid4()
        original_id = uuid.uuid4()
        other_tenant_id = uuid.uuid4()
        self.cursor.fetchone_results = [
            (self.user[0], "Product", "image", original_id, None, {}),
            None,
        ]
        response = self.client.patch(
            f"/api/media/editor-projects/{project_id}",
            json={"source_media_id": str(other_tenant_id)},
            headers={"X-CSRF-Token": "test-csrf"},
        )
        self.assertEqual(response.status_code, 404)
        self.assertEqual(len(self.cursor.queries), 2)

    def test_editor_project_rejects_invalid_edit_state_before_database_access(self):
        response = self.post("/api/media/editor-projects", {
            "title": "Invalid state",
            "media_type": "image",
            "source_media_id": str(uuid.uuid4()),
            "edit_state": ["not", "an", "object"],
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.cursor.queries, [])

    def test_video_trim_rejects_invalid_range_without_processing(self):
        with patch.object(app_module, "subprocess") as subprocess:
            response = self.post(f"/api/media/{uuid.uuid4()}/trim", {
                "start_seconds": 9,
                "end_seconds": 4,
            })
        self.assertEqual(response.status_code, 400)
        subprocess.run.assert_not_called()
        self.assertEqual(self.cursor.queries, [])

    def test_video_trim_reports_missing_ffmpeg_without_claiming_success(self):
        asset_id = uuid.uuid4()
        self.cursor.fetchone_results = [("source.mp4", "meeting.mp4", "video/mp4")]
        with tempfile.TemporaryDirectory() as temporary_directory:
            Path(temporary_directory, "source.mp4").write_bytes(b"test video")
            with patch.object(app_module, "UPLOAD_DIR", Path(temporary_directory)), \
                    patch.object(app_module.shutil, "which", return_value=None), \
                    patch.object(app_module.subprocess, "run") as process:
                response = self.post(f"/api/media/{asset_id}/trim", {
                    "start_seconds": 0,
                    "end_seconds": 1,
                })
        self.assertEqual(response.status_code, 503)
        self.assertFalse(response.get_json()["success"])
        process.assert_not_called()

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is not installed")
    def test_video_trim_exports_a_real_mp4_copy(self):
        asset_id = uuid.uuid4()
        with tempfile.TemporaryDirectory() as temporary_directory:
            media_dir = Path(temporary_directory)
            source_path = media_dir / "source.mp4"
            subprocess.run([
                shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
                "-f", "lavfi", "-i", "color=c=blue:s=64x64:r=10", "-t", "2",
                "-an", "-pix_fmt", "yuv420p", str(source_path),
            ], check=True, timeout=30)
            self.cursor.fetchone_results = [("source.mp4", "meeting.mp4", "video/mp4")]
            with patch.object(app_module, "UPLOAD_DIR", media_dir):
                response = self.post(f"/api/media/{asset_id}/trim", {
                    "start_seconds": 0.5,
                    "end_seconds": 1.5,
                })

            self.assertEqual(response.status_code, 201, response.get_json())
            output_id = uuid.UUID(response.get_json()["media"]["id"])
            output_path = media_dir / f"{output_id.hex}.mp4"
            self.assertTrue(output_path.is_file())
            probe = subprocess.run([
                shutil.which("ffprobe"), "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", str(output_path),
            ], capture_output=True, text=True, check=True, timeout=20)
            self.assertAlmostEqual(float(probe.stdout.strip()), 1.0, delta=0.15)


if __name__ == "__main__":
    unittest.main()


class EditorStateValidationTests(unittest.TestCase):
    def test_accepts_filter_preset_and_shapes(self):
        state = {
            "brightness": 110,
            "contrast": 100,
            "saturation": 120,
            "rotation": 0,
            "flip_x": False,
            "crop_x": 0,
            "crop_y": 0,
            "crop_width": 100,
            "crop_height": 100,
            "overlay_text": "",
            "overlay_color": "#ffffff",
            "overlay_x": 50,
            "overlay_y": 92,
            "background_color": "",
            "filter_preset": "sepia",
            "shapes": [{
                "type": "rectangle",
                "color": "#ff0000",
                "x": 10,
                "y": 10,
                "width": 20,
                "height": 20,
            }],
        }
        encoded = app_module.validate_editor_state(state)
        self.assertEqual(json.loads(encoded), state)

    def test_rejects_unknown_shape_property_and_invalid_filter(self):
        base = {
            "filter_preset": "sepia",
            "shapes": [{"type": "rectangle", "color": "#ff0000",
                        "x": 10, "y": 10, "width": 20, "height": 20,
                        "extra": True}],
        }
        with self.assertRaises(ValueError):
            app_module.validate_editor_state(base)
        with self.assertRaises(ValueError):
            app_module.validate_editor_state({"filter_preset": "not_a_filter"})
