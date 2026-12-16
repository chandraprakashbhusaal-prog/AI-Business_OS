import sys
import unittest
from pathlib import Path
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
import app as app_module  # noqa: E402


class LeaveCursor:
    def __init__(self):
        self.queries = []

    def execute(self, query, params=None):
        self.queries.append((query, params))

    def fetchone(self):
        if "UPDATE leave_requests" in self.queries[-1][0]:
            return (42,)
        return None

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class LeaveConnection:
    def __init__(self, cursor):
        self._cursor = cursor

    def cursor(self):
        return self._cursor

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class LeaveWorkflowTests(unittest.TestCase):
    employee = (
        9, "Staff", "staff@example.test", "employee", "active", 11,
        "Acme", "Acme Business", "active",
    )

    def setUp(self):
        app_module.app.config.update(TESTING=True)
        self.client = app_module.app.test_client()
        self.cursor = LeaveCursor()
        self.db_patch = patch.object(
            app_module, "get_connection",
            lambda: LeaveConnection(self.cursor),
        )
        self.db_patch.start()
        self.addCleanup(self.db_patch.stop)
        self.auth_patch = patch.object(
            app_module, "require_active_workspace",
            return_value=(self.employee, None),
        )
        self.auth_patch.start()
        self.addCleanup(self.auth_patch.stop)
        with self.client.session_transaction() as session:
            session["csrf_token"] = "leave-test"

    def test_employee_can_cancel_pending_leave_request(self):
        response = self.client.post(
            "/api/leave/requests/42/cancel",
            headers={"X-CSRF-Token": "leave-test"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["status"], "cancelled")
        self.assertTrue(any(
            "SET status='cancelled'" in query
            for query, _params in self.cursor.queries
        ))


if __name__ == "__main__":
    unittest.main()
