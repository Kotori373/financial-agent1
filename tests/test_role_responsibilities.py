import unittest

from bank_agent.approval_flow import build_approval_flow
from bank_agent.approval_policy import load_approval_policy
from bank_agent.role_responsibilities import build_role_responsibilities, explain_task_dispatch


class RoleResponsibilitiesTests(unittest.TestCase):
    def test_build_role_responsibilities_uses_approval_policy_thresholds(self):
        policy = load_approval_policy()
        responsibilities = build_role_responsibilities(policy)

        by_role = {item["role"]: item for item in responsibilities}

        self.assertIn("补材料", "；".join(by_role["customer_manager"]["dispatch_triggers"]))
        self.assertIn(str(policy["approval_flow"]["risk_reviewer_score_min"]), "；".join(by_role["risk_reviewer"]["dispatch_triggers"]))
        self.assertIn(str(policy["approval_flow"]["branch_manager_loan_amount_min"]), "；".join(by_role["branch_manager"]["dispatch_triggers"]))
        self.assertIn(str(policy["approval_flow"]["compliance_score_min"]), "；".join(by_role["compliance_reviewer"]["dispatch_triggers"]))

    def test_explain_document_request_dispatch(self):
        task = {
            "task_type": "document_request",
            "assignee_role": "客户经理",
            "requested_documents": [{"code": "income_proof", "label": "收入证明"}],
        }

        explanation = explain_task_dispatch(task, load_approval_policy())

        self.assertEqual(explanation["role"], "customer_manager")
        self.assertIn("客户经理", explanation["summary"])
        self.assertIn("收入证明", explanation["summary"])

    def test_explain_risk_reviewer_dispatch(self):
        policy = load_approval_policy()
        flow = build_approval_flow(
            loan_amount=900000,
            risk_result={"risk_level": "高风险", "risk_score": 70, "triggered_rules": ["风险总分较高"]},
            credit_summary={},
            policy_config=policy,
        )
        task = {
            "task_type": "manual_review",
            "assignee_role": "风险经理",
            "approval_role": "risk_reviewer",
            "approval_flow": flow,
            "review_reasons": ["风险总分较高"],
        }

        explanation = explain_task_dispatch(task, policy)

        self.assertEqual(explanation["role"], "risk_reviewer")
        self.assertIn("风险总分 70", explanation["summary"])
        self.assertIn(str(policy["approval_flow"]["risk_reviewer_score_min"]), explanation["summary"])


if __name__ == "__main__":
    unittest.main()
