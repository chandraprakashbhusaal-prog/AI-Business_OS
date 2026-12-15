"""Focused contract tests for readiness without external services."""
from contextlib import contextmanager
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
import app as app_module  # noqa: E402


class FakeCursor:
    def execute(self, query):
        assert query == "SELECT 1"

    def fetchone(self):
        return (1,)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class FakeConnection:
    def cursor(self):
        return FakeCursor()

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class HealthCheckTests(unittest.TestCase):
    def setUp(self):
        app_module.app.config.update(TESTING=True)
        self.client = app_module.app.test_client()

    def test_health_reports_database_and_ai_transport(self):
        @contextmanager
        def reachable(*_args, **_kwargs):
            yield object()

        with patch.object(app_module, "get_connection", FakeConnection), \
                patch.object(app_module.socket, "create_connection", reachable):
            response = self.client.get("/healthz")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {
            "status": "ok", "database": "ok", "intent_model": "loaded",
            "ai_generation_transport": "reachable",
        })

    def test_health_degrades_when_database_fails_but_keeps_ai_status(self):
        def unavailable_database():
            raise OSError("database unavailable")

        def unavailable_socket(*_args, **_kwargs):
            raise OSError("offline")

        with patch.object(app_module, "get_connection", unavailable_database), \
                patch.object(app_module.socket, "create_connection", unavailable_socket):
            with self.assertLogs(app_module.app.logger, level="ERROR"):
                response = self.client.get("/healthz")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json(), {
            "status": "degraded", "database": "unavailable",
            "intent_model": "loaded", "ai_generation_transport": "unavailable",
        })

    def test_gmail_draft_post_route_is_registered_and_csrf_protected(self):
        rule = next(rule for rule in app_module.app.url_map.iter_rules()
                    if rule.rule == "/api/gmail/draft")
        self.assertIn("POST", rule.methods)
        response = self.client.post("/api/gmail/draft", json={"prompt": "draft"})
        self.assertEqual(response.status_code, 403)
        self.assertIn("could not be verified", response.get_json()["message"])

    def test_api_internal_error_has_safe_structured_response_and_request_id(self):
        with app_module.app.test_request_context("/api/example"):
            app_module.g.request_id = "request-test-123"
            with self.assertLogs(app_module.app.logger, level="ERROR"):
                response, status = app_module.handle_internal_error(RuntimeError("private SQL details"))
        self.assertEqual(status, 500)
        self.assertEqual(response.get_json()["error"]["code"], "INTERNAL_SERVER_ERROR")
        self.assertEqual(response.get_json()["error"]["request_id"], "request-test-123")
        self.assertNotIn("private SQL details", response.get_data(as_text=True))

    def test_public_landing_and_authenticated_dashboard_routes(self):
        landing = self.client.get("/")
        self.assertEqual(landing.status_code, 200)
        self.assertIn(b"AIBSM", landing.data)
        landing.close()
        dashboard = self.client.get("/app")
        self.assertEqual(dashboard.status_code, 302)
        self.assertTrue(dashboard.headers["Location"].endswith("/login"))
        dashboard.close()


if __name__ == "__main__":
    unittest.main()
