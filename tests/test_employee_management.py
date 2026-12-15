"""Employee login creation tests without a live PostgreSQL database."""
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
        self.last_query = ""
        self.existing_account = None

    def execute(self, query, params=None):
        self.last_query = query
        self.queries.append((query, params))

    def fetchone(self):
        if "SELECT id, tenant_id, role, account_status" in self.last_query:
            return self.existing_account
        if "INSERT INTO users" in self.last_query:
            return (42,)
        if "INSERT INTO employees" in self.last_query:
            return (84,)
        return None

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


class EmployeeManagementTests(unittest.TestCase):
    tenant_admin = (
        7, "CEO", "ceo@example.test", "tenant_admin", "active", 11,
        "Acme", "Acme Business", "active",
    )

    def setUp(self):
        app_module.app.config.update(TESTING=True)
        self.client = app_module.app.test_client()
        self.cursor = FakeCursor()
        self.db_patch = patch.object(
            app_module, "get_connection",
            lambda: FakeConnection(self.cursor),
        )
        self.db_patch.start()
        self.addCleanup(self.db_patch.stop)
        self.auth_patch = patch.object(
            app_module, "require_active_workspace",
            return_value=(self.tenant_admin, None),
        )
        self.auth_patch.start()
        self.addCleanup(self.auth_patch.stop)
        with self.client.session_transaction() as session:
            session["csrf_token"] = "employee-test"

    @staticmethod
    def employee_payload(**overrides):
        payload = {
            "full_name": "New Employee",
            "email": "new.employee@example.test",
            "position": "Manager",
            "department": "operations",
            "employment_type": "full_time",
            "create_login_account": True,
            "password": "TemporaryPassword123!",
            "confirm_password": "TemporaryPassword123!",
        }
        payload.update(overrides)
        return payload

    def post_employee(self, payload):
        return self.client.post(
            "/api/employees",
            json=payload,
            headers={"X-CSRF-Token": "employee-test"},
        )

    def test_create_employee_hashes_password_and_returns_email_login_id(self):
        response = self.post_employee(self.employee_payload())

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["login_id"], "new.employee@example.test")
        self.assertTrue(response.get_json()["account_created"])

        user_insert = next(
            params for query, params in self.cursor.queries
            if "INSERT INTO users" in query
        )
        self.assertNotEqual(user_insert[2], "TemporaryPassword123!")
        self.assertTrue(
            app_module.check_password_hash(user_insert[2], "TemporaryPassword123!")
        )
        self.assertNotIn("TemporaryPassword123!", repr(self.cursor.queries))
        employee_insert = next(
            params for query, params in self.cursor.queries
            if "INSERT INTO employees" in query
        )
        self.assertEqual(employee_insert[1], 42)
        insert_order = [
            index for index, (query, _params) in enumerate(self.cursor.queries)
            if "INSERT INTO users" in query or "INSERT INTO employees" in query
        ]
        self.assertEqual(len(insert_order), 2)
        self.assertLess(insert_order[0], insert_order[1])

    def test_password_mismatch_is_rejected_before_database_access(self):
        response = self.post_employee(self.employee_payload(
            confirm_password="DifferentPassword123!",
        ))

        self.assertEqual(response.status_code, 400)
        self.assertIn("do not match", response.get_json()["message"])
        self.assertEqual(self.cursor.queries, [])

    def test_short_initial_password_is_rejected_before_database_access(self):
        response = self.post_employee(self.employee_payload(
            password="short",
            confirm_password="short",
        ))

        self.assertEqual(response.status_code, 400)
        self.assertIn("at least 8 characters", response.get_json()["message"])
        self.assertEqual(self.cursor.queries, [])

    def test_existing_employee_login_must_be_linked_without_creating_a_new_one(self):
        self.cursor.existing_account = (42, 11, "employee", "active")

        response = self.post_employee(self.employee_payload())

        self.assertEqual(response.status_code, 201)
        self.assertFalse(any(
            "INSERT INTO users" in query
            for query, _params in self.cursor.queries
        ))

    def test_directory_only_employee_does_not_create_login_account(self):
        response = self.post_employee(self.employee_payload(
            create_login_account=False,
            password="",
            confirm_password="",
        ))

        self.assertEqual(response.status_code, 201)
        self.assertFalse(response.get_json()["account_created"])
        self.assertIsNone(response.get_json()["login_id"])
        self.assertFalse(any(
            "INSERT INTO users" in query
            for query, _params in self.cursor.queries
        ))

    def test_directory_only_record_can_link_an_existing_active_employee_login(self):
        self.cursor.existing_account = (42, 11, "employee", "active")
        response = self.post_employee(self.employee_payload(
            create_login_account=False,
            password="",
            confirm_password="",
        ))

        self.assertEqual(response.status_code, 201)
        employee_insert = next(
            params for query, params in self.cursor.queries
            if "INSERT INTO employees" in query
        )
        self.assertEqual(employee_insert[1], 42)


if __name__ == "__main__":
    unittest.main()
