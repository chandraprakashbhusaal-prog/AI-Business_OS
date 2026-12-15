"""Mocked Gmail workflow tests; these do not contact Google or send real mail."""
from email import policy
from email.parser import BytesParser
from pathlib import Path
import base64
import json
import sys
import unittest
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
import app as app_module  # noqa: E402
import local_ai_engine  # noqa: E402


class FakeCursor:
    def __init__(self, status="DRAFT"):
        self.status = status
        self.rowcount = 1
        self.queries = []
        self.fetchone_results = []
        self.fetchall_results = []

    def execute(self, query, params=None):
        self.queries.append((query, params))
        self.rowcount = 1

    def fetchone(self):
        if self.fetchone_results:
            return self.fetchone_results.pop(0)
        return (self.status, [])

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


class GmailWorkflowTests(unittest.TestCase):
    ceo = (7, "CEO", "ceo@example.test", "tenant_admin", "active", 11,
           "Acme", "Acme Business", "active")

    def setUp(self):
        app_module.app.config.update(TESTING=True)
        self.client = app_module.app.test_client()
        self.cursor = FakeCursor()
        self.db_patch = patch.object(app_module, "get_connection", lambda: FakeConnection(self.cursor))
        self.db_patch.start()
        self.addCleanup(self.db_patch.stop)
        self.active_patch = patch.object(app_module, "require_active_workspace", return_value=(self.ceo, None))
        self.active_patch.start()
        self.addCleanup(self.active_patch.stop)
        self.permission_patch = patch.object(app_module, "user_can_compose_company_email", return_value=True)
        self.permission_patch.start()
        self.addCleanup(self.permission_patch.stop)
        self.identity_patch = patch.object(app_module, "email_sender_identity", return_value=("Acme Business", "Acme Business"))
        self.identity_patch.start()
        self.addCleanup(self.identity_patch.stop)
        with self.client.session_transaction() as session:
            session["csrf_token"] = "test-csrf"

    def send(self, body="Hello there"):
        return self.client.post("/api/gmail/send", json={
            "email_id": 22, "to": "customer@example.test", "subject": "Schedule update", "body": body
        }, headers={"X-CSRF-Token": "test-csrf"})

    def test_confirmed_provider_result_marks_email_sent_and_adds_company_signature(self):
        captured = {}

        def provider(_token, path, payload=None):
            self.assertEqual(path, "messages/send")
            raw = payload["raw"]
            parsed = BytesParser(policy=policy.default).parsebytes(
                base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
            )
            captured["body"] = parsed.get_body(preferencelist=("plain",)).get_content()
            captured["to"] = parsed["To"]
            return {"id": "provider-message-abc", "threadId": "thread-abc"}

        with patch.object(app_module, "gmail_credentials_for_user", return_value=("company@gmail.com", "mock-token")), \
                patch.object(app_module, "gmail_api_request", side_effect=provider):
            response = self.send()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["status"], "SENT")
        self.assertEqual(captured["to"], "customer@example.test")
        self.assertIn("Hello there", captured["body"])
        self.assertIn("Best regards,", captured["body"])
        self.assertTrue(captured["body"].rstrip().endswith("Acme Business"))
        self.assertTrue(any("status='SENT'" in query for query, _ in self.cursor.queries))
        self.assertTrue(any("gmail_message_records" in query for query, _ in self.cursor.queries))

    def test_missing_gmail_connection_is_recorded_as_failed_not_sent(self):
        with patch.object(app_module, "gmail_credentials_for_user",
                          side_effect=app_module.GmailDeliveryError("GMAIL_NOT_CONNECTED", "Gmail is not connected.")), \
                patch.object(app_module, "gmail_api_request") as provider:
            response = self.send()

        self.assertEqual(response.status_code, 502)
        self.assertFalse(response.get_json()["success"])
        self.assertEqual(response.get_json()["status"], "FAILED")
        self.assertTrue(any("status=%s" in query and "gmail_email_history" in query for query, _ in self.cursor.queries))
        provider.assert_not_called()

    def test_already_sent_draft_is_rejected_without_provider_call(self):
        self.cursor.status = "SENT"
        with patch.object(app_module, "gmail_api_request") as provider:
            response = self.send()
        self.assertEqual(response.status_code, 409)
        provider.assert_not_called()

    def test_invalid_recipient_is_rejected_before_provider_call(self):
        with patch.object(app_module, "gmail_api_request") as provider:
            response = self.client.post("/api/gmail/send", json={
                "email_id": 22, "to": "not-an-email", "subject": "Hi", "body": "Hello"
            }, headers={"X-CSRF-Token": "test-csrf"})
        self.assertEqual(response.status_code, 400)
        provider.assert_not_called()

    def test_employee_recipient_picker_returns_valid_addresses_for_active_tenant_employees(self):
        self.cursor.fetchall_results = [
            (31, "Riya Rai", "riya@example.test", "Engineering", "Manager"),
            (32, "Invalid Address", "not-an-email", "Sales", "Sales"),
        ]
        response = self.client.get("/api/gmail/employee-recipients")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["employees"], [{
            "id": 31,
            "name": "Riya Rai",
            "email": "riya@example.test",
            "department": "Engineering",
            "position": "Manager",
        }])
        self.assertIn("tenant_id=%s", self.cursor.queries[0][0])
        self.assertIn("status='active'", self.cursor.queries[0][0])

    def test_employee_recipient_picker_rejects_non_admin_users(self):
        employee = (8, "Riya Rai", "riya@example.test", "employee", "active", 11,
                    "Acme", "Acme Business", "active")
        with patch.object(app_module, "require_active_workspace", return_value=(employee, None)):
            response = self.client.get("/api/gmail/employee-recipients")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.cursor.queries, [])

    def test_bcc_send_resolves_tenant_employees_and_hides_addresses_in_to_header(self):
        self.cursor.fetchone_results = [("DRAFT", [31, 32])]
        self.cursor.fetchall_results = [
            (31, "Riya Rai", "riya@example.test"),
            (32, "Sam Lee", "sam@example.test"),
        ]
        captured = {}

        def provider(_token, path, payload=None):
            self.assertEqual(path, "messages/send")
            raw = payload["raw"]
            parsed = BytesParser(policy=policy.default).parsebytes(
                base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4))
            )
            captured["to"] = parsed["To"]
            captured["bcc"] = parsed["Bcc"]
            return {"id": "provider-bcc-message"}

        with patch.object(app_module, "gmail_credentials_for_user", return_value=("company@gmail.com", "mock-token")), \
                patch.object(app_module, "gmail_api_request", side_effect=provider):
            response = self.client.post("/api/gmail/send", json={
                "email_id": 22, "to": "", "subject": "Team meeting", "body": "Meeting details"
            }, headers={"X-CSRF-Token": "test-csrf"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["recipient_count"], 2)
        self.assertEqual(captured["to"], "undisclosed-recipients:;")
        self.assertIn("riya@example.test", captured["bcc"])
        self.assertIn("sam@example.test", captured["bcc"])
        self.assertNotIn("riya@example.test", captured["to"])
        send_update = next(
            params for query, params in self.cursor.queries
            if "bcc_recipient_emails=%s::jsonb" in query
        )
        self.assertEqual(json.loads(send_update[5]), ["riya@example.test", "sam@example.test"])

    def test_bcc_send_rejects_employee_ids_outside_the_active_tenant(self):
        self.cursor.fetchone_results = [("DRAFT", [31])]
        self.cursor.fetchall_results = []
        with patch.object(app_module, "gmail_api_request") as provider:
            response = self.client.post("/api/gmail/send", json={
                "email_id": 22, "to": "", "subject": "Team meeting", "body": "Meeting details"
            }, headers={"X-CSRF-Token": "test-csrf"})
        self.assertEqual(response.status_code, 400)
        provider.assert_not_called()

    def test_email_intent_routes_common_natural_language_to_saved_draft_tool(self):
        self.assertEqual(app_module.route_workflow_intent("Send an email to my customer", "UNKNOWN"),
                         ("SEND_EMAIL", "rule"))

    def test_sender_signature_depends_on_company_role(self):
        employee = (8, "Riya Rai", "riya@example.test", "employee", "active", 11,
                    "Acme", "Acme Business", "active")
        with patch.object(app_module, "email_sender_identity", return_value=(
                "Riya Rai · Marketing · Acme Business", "Riya Rai\nMarketing\nAcme Business")):
            signed = app_module.with_business_email_signature("Hello", employee)
        self.assertTrue(signed.endswith("Riya Rai\nMarketing\nAcme Business"))
        self.assertIn("Best regards,", signed)

    def test_sender_identity_uses_company_for_admin_and_database_title_for_employee(self):
        self.identity_patch.stop()
        self.assertEqual(app_module.email_sender_identity(self.ceo), ("Acme Business", "Acme Business"))
        employee = (8, "Riya Rai", "riya@example.test", "employee", "active", 11,
                    "Acme", "Acme Business", "active")
        self.cursor.fetchone_results = [("Manager",)]
        identity, signature = app_module.email_sender_identity(employee)
        self.assertEqual(identity, "Riya Rai · Manager · Acme Business")
        self.assertEqual(signature, "Riya Rai\nManager\nAcme Business")

    def test_gmail_status_reports_connected_disconnected_expired_and_missing_permission(self):
        states = [
            (("connected@example.test", "mock-token"), "connected", None),
            (app_module.GmailDeliveryError("GMAIL_NOT_CONNECTED", "Gmail is not connected."), "not_connected", None),
            (app_module.GmailDeliveryError("GMAIL_REAUTH_REQUIRED", "Authorization expired."), "authorization_expired", None),
            (app_module.GmailDeliveryError("GMAIL_SCOPE_MISSING", "Missing gmail.send permission."), "missing_permission", "gmail.send"),
        ]
        for result, expected_state, expected_message in states:
            with self.subTest(state=expected_state), patch.object(
                app_module, "gmail_credentials_for_user", side_effect=result if isinstance(result, Exception) else None,
                return_value=None if isinstance(result, Exception) else result,
            ):
                response = self.client.get("/api/gmail/status")
            self.assertEqual(response.status_code, 200)
            payload = response.get_json()
            self.assertEqual(payload["status"], expected_state)
            if expected_state == "connected":
                self.assertEqual(payload["sender_email"], "connected@example.test")
            if expected_message:
                self.assertIn(expected_message, payload["message"])

    def test_google_scope_normalization_supports_oauth_uris_and_legacy_metadata(self):
        self.assertEqual(
            app_module._normalized_gmail_scopes({
                "scopes": "openid https://www.googleapis.com/auth/gmail.send https://www.googleapis.com/auth/gmail.readonly"
            }),
            {"openid", "gmail.send", "gmail.readonly"},
        )
        self.assertEqual(app_module._normalized_gmail_scopes({"scopes": ["gmail.send"]}), {"gmail.send"})

    def test_generated_draft_is_structured_and_uses_server_resolved_sender(self):
        generated = {
            "subject": "Congratulations — You Have Been Selected",
            "recipient_email": "model@example.test",
            "recipient_name": "",
            "body": "We are pleased to inform you that you have been selected.",
            "sender_name": "Model Chosen Sender",
            "sender_email": "model@example.test",
            "company_name": "Model Chosen Company",
            "email_type": "hiring_offer",
            "status": "DRAFT",
        }
        self.cursor.fetchone_results = [(102,)]
        with patch.object(app_module, "email_sender_details", return_value={
            "sender_name": "Acme Business",
            "sender_email": "company@example.test",
            "sender_role": "company administrator and employer",
            "sender_job_title": "",
            "company_name": "Acme Business",
        }), patch.object(app_module, "email_sender_identity", return_value=("Acme Business", "Acme Business")), \
                patch.object(app_module, "generate_email_draft", return_value=generated) as generate:
            response = self.client.post("/api/gmail/draft", json={
                "prompt": "Tell the candidate they are hired.",
                "to": "candidate@example.test",
                "sender_name": "Untrusted Sender",
                "company_name": "Untrusted Company",
            }, headers={"X-CSRF-Token": "test-csrf"})

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["email_type"], "hiring_offer")
        self.assertEqual(payload["sender_name"], "Acme Business")
        self.assertEqual(payload["sender_email"], "company@example.test")
        self.assertEqual(payload["company_name"], "Acme Business")
        self.assertEqual(payload["recipient_email"], "candidate@example.test")
        self.assertIn("Best regards,\nAcme Business", payload["body"])
        self.assertEqual(generate.call_args.kwargs["sender_name"], "Acme Business")
        self.assertEqual(generate.call_args.kwargs["company_name"], "Acme Business")
        insert = next((query, params) for query, params in self.cursor.queries if "INSERT INTO gmail_email_history" in query)
        self.assertIn("sender_email", insert[0])
        self.assertEqual(insert[1][3], "company@example.test")

    def test_generated_employee_group_draft_uses_team_context_and_persists_employee_ids(self):
        self.cursor.fetchall_results = [
            (31, "Riya Rai", "riya@example.test"),
            (32, "Sam Lee", "sam@example.test"),
        ]
        self.cursor.fetchone_results = [(104,)]
        generated = {
            "subject": "Team meeting details",
            "recipient_email": "model@example.test",
            "recipient_name": "Invented Recipient",
            "body": "Please join the meeting.",
            "email_type": "meeting_request",
            "status": "DRAFT",
        }
        with patch.object(app_module, "email_sender_details", return_value={
            "sender_name": "Acme Business",
            "sender_email": "company@example.test",
            "sender_role": "company administrator and employer",
            "sender_job_title": "",
            "company_name": "Acme Business",
        }), patch.object(app_module, "email_sender_identity", return_value=("Acme Business", "Acme Business")), \
                patch.object(app_module, "generate_email_draft", return_value=generated) as generate:
            response = self.client.post("/api/gmail/draft", json={
                "prompt": "Share the time and agenda for the business meeting.",
                "employee_ids": [31, 32],
            }, headers={"X-CSRF-Token": "test-csrf"})

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["recipient_count"], 2)
        self.assertEqual(payload["employee_ids"], [31, 32])
        self.assertEqual(payload["recipient_email"], "")
        self.assertEqual(payload["recipient_name"], "Team")
        self.assertEqual(generate.call_args.kwargs["recipient_name"], "Team")
        self.assertEqual(generate.call_args.kwargs["recipient_email"], "")
        insert = next(params for query, params in self.cursor.queries if "INSERT INTO gmail_email_history" in query)
        self.assertEqual(json.loads(insert[-1]), [31, 32])

    def test_saved_draft_reload_returns_persisted_server_sender_email(self):
        self.cursor.fetchone_results = [(103,)]
        with patch.object(app_module, "email_sender_identity", return_value=("Acme Business", "Acme Business")), \
                patch.object(app_module, "email_sender_details", return_value={
                    "sender_email": "company@example.test"
                }):
            saved = self.client.post("/api/gmail/drafts", json={
                "to": "customer@example.test", "subject": "Edited subject", "body": "Edited body"
            }, headers={"X-CSRF-Token": "test-csrf"})
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.get_json()["email_id"], 103)
        self.assertIn("company@example.test", self.cursor.queries[-1][1])

        self.cursor.fetchone_results = [(
            103, "customer@example.test", "Edited subject", "Edited body", "DRAFT", "company@example.test", []
        )]
        reloaded = self.client.get("/api/gmail/drafts/103")
        self.assertEqual(reloaded.status_code, 200)
        self.assertEqual(reloaded.get_json()["draft"]["body"], "Edited body")
        self.assertEqual(reloaded.get_json()["draft"]["sender_email"], "company@example.test")


class LocalEmailGenerationTests(unittest.TestCase):
    def test_qwen_email_contract_covers_hiring_applicant_and_customer_perspectives(self):
        cases = [
            ("Tell a candidate they are hired based on their skills.", "hiring_offer"),
            ("Write an email to an employer applying for a job.", "job_application"),
            ("Write a follow-up email to a customer.", "customer_follow_up"),
        ]
        for command, expected_type in cases:
            with self.subTest(email_type=expected_type), patch.object(
                local_ai_engine,
                "_qwen_request",
                return_value=json.dumps({
                    "subject": "A suitable subject",
                    "recipient_name": "invented",
                    "email_type": expected_type,
                    "body": "Dear [Recipient Name],\n\nA professional message.\n\nBest regards,\n[Your Name]",
                }),
            ) as qwen:
                result = local_ai_engine.generate_email_draft(
                    command,
                    sender_name="Actual Sender",
                    sender_email="sender@example.test",
                    sender_role="company administrator and employer",
                    company_name="Actual Company",
                    recipient_email="recipient@example.test",
                )
            self.assertEqual(result["email_type"], expected_type)
            self.assertEqual(result["recipient_name"], "")
            self.assertEqual(result["sender_name"], "Actual Sender")
            self.assertEqual(result["sender_email"], "sender@example.test")
            self.assertNotIn("[", result["body"])
            self.assertNotIn("Best regards", result["body"])
            self.assertIn("authenticated sender profile", qwen.call_args.args[0][0]["content"].lower())

    def test_legacy_subject_line_response_remains_supported(self):
        with patch.object(
            local_ai_engine, "_qwen_request",
            return_value="Subject: Customer update\n\nWe will share the report soon.",
        ):
            result = local_ai_engine.generate_email_draft("Follow up with a customer.")
        self.assertEqual(result["subject"], "Customer update")
        self.assertEqual(result["body"], "We will share the report soon.")


if __name__ == "__main__":
    unittest.main()
