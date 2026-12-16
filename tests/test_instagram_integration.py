"""Tests for Instagram Login connection validation, refresh, and Reels publishing."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from cryptography.fernet import Fernet

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
import app as app_module  # noqa: E402
import social_publishing  # noqa: E402
from social_publishing import (  # noqa: E402
    IntegrationError,
    ensure_instagram_connection_valid,
    publish_to_instagram,
)


class FakeCursor:
    def __init__(self, row=None, rows=None):
        self.row = row
        self.rows = rows or []
        self.queries = []

    def execute(self, query, params=None):
        self.queries.append((query, params))

    def fetchone(self):
        return self.row

    def fetchall(self):
        return self.rows

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class InstagramIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.key = Fernet.generate_key()
        self.fernet = Fernet(self.key)
        self.now = datetime.now(timezone.utc)

    def _connection_row(self, scopes, expires_in_days=30, age_days=2, token="old-token"):
        credentials = {"access_token": token, "token_type": "bearer"}
        ciphertext = self.fernet.encrypt(json.dumps(credentials).encode()).decode()
        return (
            "ig-123",
            ciphertext,
            {"username": "acme", "scopes": scopes, "account_type": "BUSINESS"},
            self.now + timedelta(days=expires_in_days),
            self.now - timedelta(days=age_days),
            "@acme",
        )

    def test_missing_publish_scope_is_rejected(self):
        cursor = FakeCursor(row=self._connection_row(["instagram_business_basic"]))
        with self.assertRaises(IntegrationError) as context:
            ensure_instagram_connection_valid(
                cursor, 11, self.fernet, lambda *args, **kwargs: {},
                require_publish_scope=True,
            )
        self.assertEqual(context.exception.code, "MISSING_SCOPE")

    def test_expiring_token_is_refreshed_and_persisted(self):
        cursor = FakeCursor(row=self._connection_row(
            ["instagram_business_basic", "instagram_business_content_publish"],
            expires_in_days=1,
            age_days=3,
        ))
        with patch.object(
            social_publishing, "refresh_instagram_long_lived_token",
            return_value=("fresh-token", 604800),
        ) as refresh:
            ig_id, token, meta = ensure_instagram_connection_valid(
                cursor, 11, self.fernet, lambda *args, **kwargs: {},
                require_publish_scope=True,
            )
        self.assertEqual((ig_id, token), ("ig-123", "fresh-token"))
        self.assertEqual(meta["username"], "acme")
        refresh.assert_called_once()
        self.assertTrue(any("UPDATE provider_connections" in query
                           for query, _ in cursor.queries))

    def test_expired_token_is_not_served(self):
        cursor = FakeCursor(row=self._connection_row(
            ["instagram_business_basic", "instagram_business_content_publish"],
            expires_in_days=-1,
            age_days=0,
        ))
        with self.assertRaises(IntegrationError) as context:
            ensure_instagram_connection_valid(
                cursor, 11, self.fernet, lambda *args, **kwargs: {},
                require_publish_scope=True,
            )
        self.assertEqual(context.exception.code, "TOKEN_EXPIRED")

    def test_reels_video_is_queued_polled_and_published(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            upload_dir = Path(temporary_directory)
            video_path = upload_dir / "reel.mp4"
            video_path.write_bytes(b"fake-video-bytes")
            asset_id = "3f1f0f0e-0000-0000-0000-000000000001"
            cursor = FakeCursor(rows=[(
                asset_id, "reel.mp4", "reel.mp4", "video/mp4", len(b"fake-video-bytes")
            )])
            responses = [
                {"id": "container-1"},
                {"status_code": "FINISHED"},
                {"id": "media-published-1"},
            ]
            with patch.object(
                social_publishing, "ensure_instagram_connection_valid",
                return_value=("ig-123", "token", {}),
            ), patch.object(
                social_publishing, "build_signed_public_media_url",
                return_value="https://cdn.example.test/reel.mp4",
            ), patch.object(
                app_module, "integration_api_json", side_effect=responses
            ) as api:
                post_id = publish_to_instagram(
                    cursor=cursor,
                    tenant_id=11,
                    user_id=20,
                    caption="Launch reel",
                    media_ids=[asset_id],
                    fernet=self.fernet,
                    secret_key="test-secret",
                    upload_dir=upload_dir,
                    api_json_fn=app_module.integration_api_json,
                )
            self.assertEqual(post_id, "media-published-1")
            self.assertEqual(api.call_count, 3)
            self.assertIn("REELS", api.call_args_list[0].kwargs["form"]["media_type"])
            self.assertIn("status_code", api.call_args_list[1].kwargs["params"]["fields"])
            self.assertIn("media_publish", api.call_args_list[2].args[0])

    def test_mixed_video_and_image_is_rejected(self):
        cursor = FakeCursor(rows=[
            ("img-1", "a.jpg", "a.jpg", "image/jpeg", 100),
            ("vid-1", "b.mp4", "b.mp4", "video/mp4", 100),
        ])
        with patch.object(
            social_publishing, "ensure_instagram_connection_valid",
            return_value=("ig-123", "token", {}),
        ), self.assertRaises(IntegrationError) as context:
            publish_to_instagram(
                cursor=cursor,
                tenant_id=11,
                user_id=20,
                caption="Mixed",
                media_ids=["img-1", "vid-1"],
                fernet=self.fernet,
                secret_key="test-secret",
                upload_dir=Path(tempfile.gettempdir()),
                api_json_fn=lambda *args, **kwargs: {},
            )
        self.assertEqual(context.exception.code, "UNSUPPORTED_MEDIA")


if __name__ == "__main__":
    unittest.main()