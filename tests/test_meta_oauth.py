"""Facebook OAuth regression tests; provider responses and persistence are mocked."""
from datetime import datetime, timezone
import sys
import urllib.parse
import unittest
from pathlib import Path
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
import app as app_module  # noqa: E402


class MetaOAuthTests(unittest.TestCase):
    admin = (7, "CEO", "ceo@example.test", "tenant_admin", "active", 11,
             "Acme", "Acme Business", "active")
    app_url = "https://gigantic-valid-flavoring.ngrok-free.dev"
    callback = f"{app_url}/api/integrations/meta/callback"

    def setUp(self):
        app_module.app.config.update(TESTING=True)
        self.client = app_module.app.test_client()
        self.session_patch = patch.object(
            app_module, "get_authenticated_user", return_value=self.admin
        )
        self.session_patch.start()
        self.addCleanup(self.session_patch.stop)

    def set_oauth_session(self, base_url=None):
        with self.client.session_transaction(base_url=base_url or self.app_url) as session:
            session["user_id"] = self.admin[0]
            session["session_version"] = 1
            session["csrf_token"] = "test-csrf"
            session["oauth_meta"] = {
                "state": "expected-state",
                "tenant_id": self.admin[5],
                "user_id": self.admin[0],
                "created": int(datetime.now(timezone.utc).timestamp()),
            }

    def test_meta_callback_saves_pages_and_returns_to_authenticated_app(self):
        self.set_oauth_session()
        captured = {}
        api_responses = [
            {"access_token": "short-user-token", "expires_in": 3600},
            {"access_token": "long-user-token", "expires_in": 5_184_000},
            {"data": [{"permission": "pages_show_list", "status": "granted"}]},
            {"data": [{"id": "page-42", "name": "Acme Page", "access_token": "page-token"}]},
        ]

        def save_connections(records):
            captured["records"] = records

        with patch.dict("os.environ", {
            "META_APP_ID": "app-id",
            "META_APP_SECRET": "app-secret",
            "META_REDIRECT_URI": self.callback,
            "META_GRAPH_VERSION": "v27.0",
        }), patch.object(app_module, "integration_api_json", side_effect=api_responses), \
                patch.object(app_module, "store_provider_connections", side_effect=save_connections):
            response = self.client.get(
                "/api/integrations/meta/callback?code=mock-code&state=expected-state",
                base_url="https://gigantic-valid-flavoring.ngrok-free.dev",
            )

        self.assertEqual(response.status_code, 302)
        location = urllib.parse.urlsplit(response.headers["Location"])
        self.assertEqual(location.path, "/app")
        query = urllib.parse.parse_qs(location.query)
        self.assertEqual(query["provider"], ["meta"])
        self.assertEqual(query["connection"], ["connected"])
        record = captured["records"][0]
        self.assertEqual(record[:4], (
            self.admin[5], "meta", "page-42", "Acme Page",
        ))
        self.assertEqual(record[5], {"page_id": "page-42"})
        self.assertEqual(record[6], self.admin[0])

        with self.client.session_transaction(base_url=self.app_url) as session:
            self.assertEqual(session["user_id"], self.admin[0])
            self.assertNotIn("oauth_meta", session)

    def test_no_pages_error_keeps_session_and_returns_error_to_app(self):
        self.set_oauth_session()
        api_responses = [
            {"access_token": "short-user-token", "expires_in": 3600},
            {"access_token": "long-user-token", "expires_in": 5_184_000},
            {"data": [{"permission": "pages_show_list", "status": "granted"}]},
            {"data": []},
        ]
        with patch.dict("os.environ", {
            "META_APP_ID": "app-id",
            "META_APP_SECRET": "app-secret",
            "META_REDIRECT_URI": self.callback,
            "META_GRAPH_VERSION": "v27.0",
        }), patch.object(app_module, "integration_api_json", side_effect=api_responses), \
                patch.object(app_module, "store_provider_connections") as store:
            response = self.client.get(
                "/api/integrations/meta/callback?code=mock-code&state=expected-state",
                base_url="https://gigantic-valid-flavoring.ngrok-free.dev",
            )

        location = urllib.parse.urlsplit(response.headers["Location"])
        self.assertEqual(location.path, "/app")
        query = urllib.parse.parse_qs(location.query)
        self.assertEqual(query["connection"], ["error"])
        self.assertEqual(query["reason"], ["no_pages"])
        store.assert_not_called()
        with self.client.session_transaction(base_url=self.app_url) as session:
            self.assertEqual(session["user_id"], self.admin[0])

    def test_cancelled_callback_still_validates_state_and_returns_to_app(self):
        self.set_oauth_session()
        with patch.object(app_module, "integration_api_json") as provider:
            response = self.client.get(
                "/api/integrations/meta/callback?error=access_denied&state=expected-state",
                base_url="https://gigantic-valid-flavoring.ngrok-free.dev",
            )

        location = urllib.parse.urlsplit(response.headers["Location"])
        self.assertEqual(location.path, "/app")
        query = urllib.parse.parse_qs(location.query)
        self.assertEqual(query["connection"], ["cancelled"])
        provider.assert_not_called()

    def test_wrong_origin_shows_error_without_starting_oauth_or_losing_local_session(self):
        with patch.dict("os.environ", {"META_REDIRECT_URI": self.callback}), \
                patch.object(app_module, "require_integration_admin", return_value=(self.admin, None)), \
                patch.object(app_module, "begin_provider_oauth") as begin:
            response = self.client.get(
                "/api/integrations/meta/connect",
                base_url="http://127.0.0.1:5000",
            )

        location = urllib.parse.urlsplit(response.headers["Location"])
        self.assertEqual(location.path, "/app")
        query = urllib.parse.parse_qs(location.query)
        self.assertEqual(query["reason"], ["origin_mismatch"])
        self.assertEqual(query["connection"], ["error"])
        begin.assert_not_called()

    def test_connect_requests_only_page_enumeration_scope_and_stores_oauth_state(self):
        with patch.dict("os.environ", {
            "META_APP_ID": "app-id",
            "META_APP_SECRET": "app-secret",
            "META_REDIRECT_URI": self.callback,
            "META_OAUTH_SCOPES": "pages_show_list,pages_read_engagement,pages_manage_posts",
        }), patch.object(app_module, "require_integration_admin", return_value=(self.admin, None)):
            response = self.client.get(
                "/api/integrations/meta/connect",
                base_url=self.app_url,
            )

        location = urllib.parse.urlsplit(response.headers["Location"])
        self.assertEqual(location.hostname, "www.facebook.com")
        params = urllib.parse.parse_qs(location.query)
        self.assertEqual(params["redirect_uri"], [self.callback])
        self.assertEqual(params["scope"], ["pages_show_list"])
        with self.client.session_transaction(base_url=self.app_url) as session:
            self.assertEqual(params["state"], [session["oauth_meta"]["state"]])
            self.assertEqual(session["oauth_meta"]["user_id"], self.admin[0])
            self.assertEqual(session["oauth_meta"]["tenant_id"], self.admin[5])


if __name__ == "__main__":
    unittest.main()
