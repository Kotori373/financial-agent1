import json
import os
import tempfile
import unittest
from pathlib import Path

from bank_agent.user_directory import can_user_view_application, get_user, list_branches, list_departments, list_roles, list_users


class UserDirectoryTests(unittest.TestCase):
    def test_list_users_exposes_test_reviewers_with_roles(self):
        users = list_users()

        self.assertEqual(users[0]["id"], "customer-manager-a")
        self.assertEqual(users[0]["role"], "customer_manager")
        self.assertEqual(users[0]["role_label"], "客户经理")
        self.assertTrue(any(user["role"] == "risk_reviewer" for user in users))

    def test_get_user_rejects_missing_or_unknown_user(self):
        with self.assertRaises(ValueError):
            get_user("")
        with self.assertRaises(ValueError):
            get_user("missing-user")

    def test_users_roles_and_departments_can_be_loaded_from_config_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            user_file = Path(temp_dir) / "users.json"
            user_file.write_text(
                json.dumps(
                    {
                        "roles": [
                            {"role": "customer_manager", "label": "客户经理", "data_scope": "own"},
                            {"role": "risk_reviewer", "label": "风险经理", "data_scope": "assigned"},
                        ],
                        "branches": [{"id": "branch-a", "name": "一分行"}],
                        "departments": [{"id": "dept-a", "name": "零售信贷部", "branch_id": "branch-a"}],
                        "users": [
                            {
                                "id": "cm-a",
                                "name": "客户经理甲",
                                "role": "customer_manager",
                                "department_id": "dept-a",
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            previous = os.environ.get("BANK_AGENT_USER_FILE")
            try:
                os.environ["BANK_AGENT_USER_FILE"] = str(user_file)

                user = get_user("cm-a")

                self.assertEqual(user["role_label"], "客户经理")
                self.assertEqual(user["department_name"], "零售信贷部")
                self.assertEqual(user["branch_name"], "一分行")
                self.assertEqual(user["data_scope"], "own")
                self.assertEqual(list_roles()[0]["role"], "customer_manager")
                self.assertEqual(list_departments()[0]["id"], "dept-a")
                self.assertEqual(list_branches()[0]["id"], "branch-a")
            finally:
                if previous is None:
                    os.environ.pop("BANK_AGENT_USER_FILE", None)
                else:
                    os.environ["BANK_AGENT_USER_FILE"] = previous

    def test_user_data_scope_controls_application_visibility(self):
        customer_manager = {
            "id": "cm-a",
            "role": "customer_manager",
            "role_label": "客户经理",
            "data_scope": "own",
            "branch_id": "branch-a",
        }
        risk_reviewer = {
            "id": "risk-a",
            "role": "risk_reviewer",
            "role_label": "风险经理",
            "data_scope": "assigned",
            "branch_id": "branch-a",
        }
        branch_manager = {
            "id": "branch-manager-a",
            "role": "branch_manager",
            "role_label": "分行主管",
            "data_scope": "branch",
            "branch_id": "branch-a",
        }
        owned_application = {
            "owner_user_id": "cm-a",
            "branch_id": "branch-a",
            "current_task": {},
            "current_task_id": "",
        }
        risk_application = {
            "owner_user_id": "cm-b",
            "branch_id": "branch-a",
            "current_task": {"approval_role": "risk_reviewer"},
            "current_task_id": "agent-task-risk",
        }
        other_branch_application = {
            "owner_user_id": "cm-c",
            "branch_id": "branch-b",
            "current_task": {},
            "current_task_id": "",
        }

        self.assertTrue(can_user_view_application(customer_manager, owned_application))
        self.assertFalse(can_user_view_application(customer_manager, risk_application))
        self.assertTrue(can_user_view_application(risk_reviewer, risk_application))
        self.assertFalse(can_user_view_application(risk_reviewer, owned_application))
        self.assertTrue(can_user_view_application(branch_manager, owned_application))
        self.assertFalse(can_user_view_application(branch_manager, other_branch_application))


if __name__ == "__main__":
    unittest.main()
