import unittest

from bank_agent.approval_flow import build_approval_flow, current_approval_step, mark_step_decision, next_pending_step
from bank_agent.approval_policy import load_approval_policy


class ApprovalFlowTests(unittest.TestCase):
    def test_build_approval_flow_routes_by_risk_amount_and_compliance(self):
        flow = build_approval_flow(
            loan_amount=900000,
            risk_result={
                "risk_level": "高风险",
                "risk_score": 85,
                "triggered_rules": ["征信评分过低", "司法执行记录"],
            },
            credit_summary={"has_enforcement_record": True},
        )

        self.assertEqual(
            [step["role"] for step in flow["steps"]],
            ["risk_reviewer", "branch_manager", "compliance_reviewer"],
        )
        self.assertEqual(flow["current_step_id"], "risk_reviewer_review")
        self.assertEqual(current_approval_step(flow)["role_label"], "风险经理")

    def test_mark_step_decision_advances_to_next_pending_step(self):
        flow = build_approval_flow(
            loan_amount=900000,
            risk_result={"risk_level": "高风险", "risk_score": 70, "triggered_rules": ["风险总分较高"]},
            credit_summary={},
        )

        updated = mark_step_decision(
            flow,
            step_id="risk_reviewer_review",
            decision="approved",
            reviewer="风险经理A",
            comment="风险可控，同意提交分行主管审批",
            reviewed_at="2026-06-16T10:00:00",
        )

        self.assertEqual(updated["status"], "pending")
        self.assertEqual(updated["current_step_id"], "branch_manager_review")
        self.assertEqual(updated["steps"][0]["status"], "approved")
        self.assertEqual(next_pending_step(updated)["role"], "branch_manager")

        final = mark_step_decision(
            updated,
            step_id="branch_manager_review",
            decision="approved",
            reviewer="分行主管A",
            comment="同意审批",
            reviewed_at="2026-06-16T10:05:00",
        )

        self.assertEqual(final["status"], "approved")
        self.assertIsNone(next_pending_step(final))

    def test_build_approval_flow_uses_policy_thresholds(self):
        policy = load_approval_policy()
        policy["approval_flow"]["risk_reviewer_score_min"] = 90
        policy["approval_flow"]["branch_manager_loan_amount_min"] = 300000

        flow = build_approval_flow(
            loan_amount=350000,
            risk_result={"risk_level": "中风险", "risk_score": 70, "triggered_rules": ["风险总分较高"]},
            credit_summary={},
            policy_config=policy,
        )

        self.assertEqual([step["role"] for step in flow["steps"]], ["customer_manager", "branch_manager"])


if __name__ == "__main__":
    unittest.main()
