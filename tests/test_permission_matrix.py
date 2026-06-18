import json
import tempfile
import unittest
from pathlib import Path

from bank_agent.permission_matrix import (
    load_permission_matrix,
    role_can_handle_task,
    task_required_role,
    view_permission_matrix,
)


def _document_task():
    return {
        "id": "agent-task-doc",
        "task_type": "document_request",
        "assignee_role": "客户经理",
    }


def _risk_review_task():
    return {
        "id": "agent-task-risk",
        "task_type": "manual_review",
        "assignee_role": "风险经理",
        "approval_role": "risk_reviewer",
    }


def _customer_review_task():
    return {
        "id": "agent-task-customer-review",
        "task_type": "manual_review",
        "assignee_role": "客户经理",
        "approval_role": "customer_manager",
    }


class PermissionMatrixTests(unittest.TestCase):
    def test_document_request_requires_customer_manager(self):
        task = _document_task()

        allowed = role_can_handle_task("customer_manager", "resubmit_documents", task)
        denied = role_can_handle_task("risk_reviewer", "resubmit_documents", task)

        self.assertEqual(task_required_role(task), "customer_manager")
        self.assertTrue(allowed["allowed"])
        self.assertFalse(denied["allowed"])
        self.assertEqual(denied["expected_role"], "customer_manager")
        self.assertEqual(denied["submitted_role"], "risk_reviewer")

    def test_manual_review_requires_current_approval_role(self):
        task = _risk_review_task()

        allowed = role_can_handle_task("risk_reviewer", "manual_review", task)
        denied = role_can_handle_task("customer_manager", "manual_review", task)

        self.assertEqual(task_required_role(task), "risk_reviewer")
        self.assertTrue(allowed["allowed"])
        self.assertFalse(denied["allowed"])
        self.assertEqual(denied["expected_role"], "risk_reviewer")

    def test_complete_task_obeys_task_owner_role(self):
        task = _risk_review_task()

        allowed = role_can_handle_task("risk_reviewer", "complete_task", task)
        denied = role_can_handle_task("customer_manager", "complete_task", task)

        self.assertTrue(allowed["allowed"])
        self.assertFalse(denied["allowed"])
        self.assertEqual(denied["reason_code"], "role_mismatch")

    def test_customer_manager_can_handle_customer_manager_review_task(self):
        permission = role_can_handle_task("customer_manager", "manual_review", _customer_review_task())

        self.assertTrue(permission["allowed"])
        self.assertEqual(permission["expected_role"], "customer_manager")

    def test_load_permission_matrix_rejects_unknown_action(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            config_file = Path(temp_dir) / "permission_matrix.json"
            config_file.write_text(
                json.dumps(
                    {
                        "roles": {
                            "customer_manager": {
                                "label": "客户经理",
                                "actions": ["unknown_action"],
                                "task_types": ["document_request"],
                                "approval_roles": ["customer_manager"],
                            }
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            with self.assertRaises(ValueError) as context:
                load_permission_matrix(config_file)

        self.assertIn("unknown action", str(context.exception))

    def test_view_permission_matrix_returns_frontend_payload(self):
        payload = view_permission_matrix()

        self.assertEqual(payload["version"], 1)
        self.assertIn("actions", payload)
        self.assertIn("task_types", payload)
        self.assertTrue(any(role["role"] == "risk_reviewer" for role in payload["roles"]))


if __name__ == "__main__":
    unittest.main()
