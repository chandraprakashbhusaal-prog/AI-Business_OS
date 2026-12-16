"""Tests for employee content permissions, approval routing, and per-platform results."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
import app as app_module  # noqa: E402


class FakeCursor:
    def __init__(self):
        self.queries = []
        self.fetchone_queue = []
        self.fetchall_queue = []
        self.fetchone_default = None
        self.fetchall_default = []

    def execute(self, query, params=None):
        self.queries.append((query, params))

    def fetchone(self):
        if self.fetchone_queue:
            return self.fetchone_queue.pop(0)
        query = self.queries[-1][0] if self.queries else ""
        if "RETURNING id" in query and "INSERT INTO content_publishing_jobs" in query:
            return (100,)
        if "INSERT INTO content_approval_requests" in query and "RETURNING id" in query:
            return (55,)
        if "UPDATE content_drafts" in query and "RETURNING id" in query:
            return (10,)
        if "UPDATE content_approval_requests" in query and "RETURNING id" in query:
            return (1,)
        return self.fetchone_default

    def fetchall(self):
        if self.fetchall_queue:
            return self.fetchall_queue.pop(0)
        return self.fetchall_default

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


class EmployeeContentPermissionTests(unittest.TestCase):
    admin_user = (7, "CEO", "ceo@example.test", "tenant_admin", "active", 11,
                 "Acme", "Acme Business", "active")
    employee_user = (20, "Employee", "employee@example.test", "employee", "active", 11,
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
        self.auth_patch = patch.object(
            app_module, "require_active_workspace",
            return_value=(self.employee_user, None),
        )
        self.auth_patch.start()
        self.addCleanup(self.auth_patch.stop)
        with self.client.session_transaction() as session:
            session["csrf_token"] = "permission-test"

    def patch_admin(self):
        self._admin_patch = patch.object(
            app_module, "require_active_workspace",
            return_value=(self.admin_user, None),
        )
        self._admin_patch.start()
        self.addCleanup(self._admin_patch.stop)

    def test_employee_can_update_own_content_permissions_and_assign_platforms(self):
        self.patch_admin()
        self.cursor.fetchone_default = (
            99, "active", 20, True, True, True, True, False, ["instagram"]
        )
        response = self.client.patch(
            "/api/employees/99/permissions/content",
            json={
                "can_publish": False,
                "require_approval": True,
                "assigned_social_accounts": ["instagram"],
            },
            headers={"X-CSRF-Token": "permission-test"},
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        body = response.get_json()
        self.assertFalse(body["can_publish"])
        self.assertTrue(body["require_approval"])
        self.assertEqual(body["assigned_social_accounts"], ["instagram"])
        self.assertTrue(any("employee_content_permissions" in query for query, _ in self.cursor.queries))

    def test_submit_for_approval_queues_jobs_and_does_not_publish(self):
        self.cursor.fetchone_queue = [
            (10, "Launch", "Hello", "facebook", ["facebook"], None, "social media post"),
        ]
        self.cursor.fetchone_default = (99, "active", True, True, True, True, False, [])
        self.cursor.fetchall_default = []
        response = self.client.post(
            "/api/content/drafts/10/submit",
            headers={"X-CSRF-Token": "permission-test"},
        )
        self.assertEqual(response.status_code, 202, response.get_json())
        body = response.get_json()
        self.assertEqual(body["status"], "pending_approval")
        self.assertEqual(len(body["publishing_jobs"]), 1)
        self.assertTrue(any("INSERT INTO content_approval_requests" in query
                           for query, _ in self.cursor.queries))
        self.assertFalse(any("publish_to_instagram" in query or "publish_to_facebook" in query
                           for query, _ in self.cursor.queries))

    def test_decision_approval_returns_per_platform_results(self):
        self.patch_admin()
        self.cursor.fetchone_queue = [
            (10,),
            (10, ["facebook", "instagram"], None, 20, "Launch", "Hello"),
            (1,),
        ]
        self.cursor.fetchall_default = []
        jobs = [
            {"platform": "facebook", "job_id": 100, "status": "PUBLISHED",
             "provider_post_id": "fb_1", "error": None, "error_code": None},
            {"platform": "instagram", "job_id": 101, "status": "FAILED",
             "provider_post_id": None, "error": "media rejected", "error_code": "unsupported_media"},
        ]
        with patch.object(app_module, "publish_draft_platforms", return_value=(jobs, "partially_published")):
            response = self.client.post(
                "/api/content/drafts/10/decision",
                json={"decision": "approved"},
                headers={"X-CSRF-Token": "permission-test"},
            )
        self.assertEqual(response.status_code, 200, response.get_json())
        body = response.get_json()
        self.assertEqual(body["status"], "partially_published")
        self.assertEqual(len(body["publishing_jobs"]), 2)
        self.assertTrue(any(
            "UPDATE content_drafts SET status=%s" in query
            and params and params[0] == "partially_published"
            for query, params in self.cursor.queries
        ))

    def test_publish_draft_platforms_reports_partial_publish(self):
        calls = []

        def fake_publish(cursor, platform, message, media_ids, tenant_id, user_id, fernet):
            calls.append(platform)
            if platform == "facebook":
                return "fb_1", None, None
            return None, "UNSUPPORTED_MEDIA", "Instagram rejected the reel."

        with patch.object(app_module, "publish_platform_media", side_effect=fake_publish), \
             patch.object(app_module, "integration_fernet", return_value=object()):
            jobs, final_status = app_module.publish_draft_platforms(
                cursor=self.cursor,
                tenant_id=11,
                actor_user_id=20,
                draft_id=10,
                title="Launch",
                content="Hello",
                media_ids=[],
                platforms=["facebook", "instagram"],
                scheduled_at=None,
            )
        self.assertEqual(calls, ["facebook", "instagram"])
        self.assertEqual(final_status, "partially_published")
        statuses = {job["platform"]: job["status"] for job in jobs}
        self.assertEqual(statuses, {"facebook": "PUBLISHED", "instagram": "FAILED"})
        self.assertEqual(jobs[1]["error_code"], "unsupported_media")


if __name__ == "__main__":
    unittest.main()