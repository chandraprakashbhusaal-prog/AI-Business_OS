"""Focused accounting route tests without a live PostgreSQL database."""
from decimal import Decimal
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
import app as app_module  # noqa: E402


class FakeCursor:
    def __init__(self, account_ids=None, report_rows=None):
        self.account_ids = account_ids if account_ids is not None else [(1,), (2,)]
        self.report_rows = report_rows or []
        self.queries = []
        self.last_query = ""
        self.inserted_lines = []

    def execute(self, query, params=None):
        self.last_query = query
        self.queries.append((query, params))

    def executemany(self, query, parameters):
        self.queries.append((query, parameters))
        if "accounting_journal_lines" in query:
            self.inserted_lines.extend(parameters)

    def fetchone(self):
        if ("INSERT INTO accounting_journal_entries" in self.last_query
                or "INSERT INTO accounting_transactions" in self.last_query):
            return (91,)
        return None

    def fetchall(self):
        if "SELECT id FROM accounting_accounts" in self.last_query:
            return self.account_ids
        if "SELECT id, account_code, account_name, account_type" in self.last_query:
            return [
                (1, "1000", "Cash", "asset"),
                (2, "4000", "Sales Revenue", "revenue"),
                (3, "1010", "Bank", "asset"),
                (4, "6000", "Operating Expense", "expense"),
                (5, "1500", "Equipment", "asset"),
                (6, "2000", "Accounts Payable", "liability"),
                (7, "3000", "Owner Equity", "equity"),
            ]
        if "SELECT a.account_code" in self.last_query:
            return self.report_rows
        return []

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


class AccountingTests(unittest.TestCase):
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
            session["csrf_token"] = "accounting-test"

    def post_entry(self, lines):
        return self.client.post(
            "/api/accounting/journal-entries",
            json={
                "entry_date": "2026-03-10",
                "description": "Opening transaction",
                "lines": lines,
            },
            headers={"X-CSRF-Token": "accounting-test"},
        )

    def test_journal_rejects_unbalanced_amounts_before_database_write(self):
        response = self.post_entry([
            {"account_id": 1, "debit": "100.00", "credit": "0"},
            {"account_id": 2, "debit": "0", "credit": "90.00"},
        ])

        self.assertEqual(response.status_code, 400)
        self.assertIn("must be equal", response.get_json()["message"])
        self.assertEqual(self.cursor.queries, [])

    def test_journal_rejects_accounts_from_another_tenant(self):
        self.cursor.account_ids = [(1,)]
        response = self.post_entry([
            {"account_id": 1, "debit": "100.00", "credit": "0"},
            {"account_id": 999, "debit": "0", "credit": "100.00"},
        ])

        self.assertEqual(response.status_code, 400)
        self.assertIn("unavailable", response.get_json()["message"])
        self.assertFalse(any(
            "INSERT INTO accounting_journal_entries" in query
            for query, _params in self.cursor.queries
        ))

    def test_balanced_journal_entry_persists_both_lines_and_audit_event(self):
        response = self.post_entry([
            {"account_id": 1, "debit": "125.00", "credit": "0"},
            {"account_id": 2, "debit": "0", "credit": "125.00"},
        ])

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["journal_entry_id"], 91)
        self.assertEqual(len(self.cursor.inserted_lines), 2)
        self.assertTrue(any(
            "accounting.journal_entry_created" in query
            for query, _params in self.cursor.queries
        ))

    def test_profit_and_loss_sums_revenue_and_expenses_and_exports_csv_pdf(self):
        self.cursor.report_rows = [
            ("4000", "=FORMULA()", "revenue", Decimal("1000.00")),
            ("6000", "Rent", "expense", Decimal("250.00")),
        ]
        url = "/api/accounting/reports/profit-and-loss?from=2026-01-01&to=2026-12-31"

        response = self.client.get(url)
        report = response.get_json()["report"]
        self.assertEqual(report["total_revenue"], "1000.00")
        self.assertEqual(report["total_expenses"], "250.00")
        self.assertEqual(report["net_profit"], "750.00")

        csv_response = self.client.get(url.replace("profit-and-loss?", "profit-and-loss.csv?"))
        self.assertEqual(csv_response.mimetype, "text/csv")
        self.assertIn("'=FORMULA()", csv_response.get_data(as_text=True))

        pdf_response = self.client.get(url.replace("profit-and-loss?", "profit-and-loss.pdf?"))
        self.assertEqual(pdf_response.mimetype, "application/pdf")
        self.assertTrue(pdf_response.data.startswith(b"%PDF-"))

    def test_accounting_route_rejects_employee_and_bad_report_dates(self):
        employee = (9, "Staff", "staff@example.test", "employee", "active", 11,
                    "Acme", "Acme Business", "active")
        with patch.object(app_module, "require_active_workspace", return_value=(employee, None)):
            response = self.client.get("/api/accounting/accounts")
        self.assertEqual(response.status_code, 403)

        response = self.client.get(
            "/api/accounting/reports/profit-and-loss?from=2026-12-31&to=2026-01-01"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("must not be after", response.get_json()["message"])


    def test_simple_transaction_classifier_is_deterministic(self):
        response = self.client.post(
            "/api/accounting/transactions/classify",
            json={
                "direction": "money_out",
                "description": "Paid office rent",
                "category": "",
            },
            headers={"X-CSRF-Token": "accounting-test"},
        )

        self.assertEqual(response.status_code, 200)
        suggestion = response.get_json()["suggestion"]
        self.assertEqual(suggestion["account_code"], "6000")
        self.assertIn("expense", suggestion["explanation"].lower())

    def test_simple_money_in_transaction_creates_balanced_records(self):
        response = self.client.post(
            "/api/accounting/transactions",
            json={
                "direction": "money_in",
                "description": "Customer paid invoice",
                "amount": "15000.00",
                "entry_date": "2026-03-10",
                "payment_method": "bank",
                "counterparty": "Customer One",
                "category_code": "4000",
                "notes": "Invoice payment",
            },
            headers={"X-CSRF-Token": "accounting-test"},
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["transaction_id"], 91)
        self.assertTrue(any(
            "INSERT INTO accounting_transactions" in query
            for query, _params in self.cursor.queries
        ))
        self.assertEqual(len(self.cursor.inserted_lines), 2)


if __name__ == "__main__":
    unittest.main()
