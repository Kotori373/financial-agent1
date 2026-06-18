import tempfile
import unittest
from pathlib import Path

from bank_agent.agent import run_loan_review
from bank_agent.audit_store import append_audit_event
from bank_agent.dashboard import build_agent_dashboard
from bank_agent.report_store import save_report
from bank_agent.review_store import save_manual_review
from bank_agent.task_store import create_agent_task_from_report, update_agent_task
from tests.test_agent import GOOD_CREDIT_SUMMARY
from tests.test_agent_tasks import COMPLETE_DOCUMENTS, _structured_review_opinion


STABLE_STATEMENT = """date,description,amount,type
2026-01-05,Salary,30000,income
2026-01-10,Living expense,-5000,expense
2026-02-05,Salary,30000,income
2026-02-10,Living expense,-5000,expense
2026-03-05,Salary,30000,income
2026-03-10,Living expense,-5000,expense
"""


def _payload(customer_name, submitted_documents, credit_summary=None):
    return {
        "customer": {"name": customer_name},
        "loan_type": "personal",
        "loan": {
            "amount": 100000,
            "annual_rate_percent": 4.8,
            "term_months": 36,
            "monthly_income": 30000,
            "existing_monthly_debt": 0,
        },
        "submitted_documents": submitted_documents,
        "credit_summary": credit_summary or GOOD_CREDIT_SUMMARY,
        "statement_csv": STABLE_STATEMENT,
    }


class DashboardTests(unittest.TestCase):
    def test_dashboard_summarizes_tasks_reports_and_reviews(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            report_dir = root / "reports"
            task_file = root / "agent_tasks.json"
            review_file = root / "manual_reviews.json"
            audit_file = root / "audit_events.json"

            waiting_result = run_loan_review(_payload("张三", ["id_card", "bank_statement", "loan_purpose"]))
            waiting_record = save_report("loan_review", _payload("张三", ["id_card", "bank_statement", "loan_purpose"]), waiting_result, report_dir=report_dir)
            waiting_task = create_agent_task_from_report(waiting_record, task_file=task_file)
            update_agent_task(waiting_task["id"], "done", task_file=task_file)

            bad_credit = dict(GOOD_CREDIT_SUMMARY)
            bad_credit["score"] = 580
            review_payload = _payload("赵六", COMPLETE_DOCUMENTS, bad_credit)
            review_result = run_loan_review(review_payload)
            review_record = save_report("loan_review", review_payload, review_result, report_dir=report_dir)
            review_task = create_agent_task_from_report(review_record, task_file=task_file)
            save_manual_review(
                review_task,
                decision="rejected",
                reviewer="客户经理A",
                comment="征信评分低于准入要求。",
                structured_opinion=_structured_review_opinion(
                    income_authenticity="passed",
                    credit_consistency="failed",
                    document_completeness="complete",
                    loan_purpose_reasonableness="concern",
                ),
                review_file=review_file,
            )

            auto_result = run_loan_review(_payload("王五", COMPLETE_DOCUMENTS))
            save_report("loan_review", _payload("王五", COMPLETE_DOCUMENTS), auto_result, report_dir=report_dir)

            dashboard = build_agent_dashboard(
                task_file=task_file,
                report_dir=report_dir,
                review_file=review_file,
                audit_file=audit_file,
            )

            self.assertEqual(dashboard["task_counts"]["total"], 2)
            self.assertEqual(dashboard["task_counts"]["open"], 1)
            self.assertEqual(dashboard["task_counts"]["done_today"], 1)
            self.assertEqual(dashboard["task_counts"]["manual_review_open"], 1)
            self.assertEqual(dashboard["task_counts"]["document_request_open"], 0)
            self.assertEqual(dashboard["risk_distribution"]["低风险"], 1)
            self.assertEqual(dashboard["risk_distribution"]["中风险"], 1)
            self.assertEqual(dashboard["risk_distribution"]["高风险"], 1)
            self.assertEqual(dashboard["recent_reviews"][0]["decision"], "rejected")
            self.assertEqual(len(dashboard["recent_actions"]), 2)
            self.assertTrue(any(item["task_id"] == review_task["id"] for item in dashboard["recent_actions"]))

    def test_dashboard_includes_recent_audit_rejections(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            audit_file = root / "audit_events.json"
            append_audit_event(
                event_type="approval_role_mismatch",
                title="审批角色不匹配",
                detail="当前节点要求 风险经理(risk_reviewer)，提交岗位为 客户经理(customer_manager)",
                report_id="loan-review-role-check",
                task_id="agent-task-role-check",
                actor="客户经理A",
                audit_file=audit_file,
            )

            dashboard = build_agent_dashboard(
                task_file=root / "agent_tasks.json",
                report_dir=root / "reports",
                review_file=root / "manual_reviews.json",
                audit_file=audit_file,
            )

            self.assertEqual(dashboard["recent_actions"][0]["event_type"], "approval_role_mismatch")
            self.assertEqual(dashboard["recent_actions"][0]["title"], "审批角色不匹配")
            self.assertEqual(dashboard["recent_actions"][0]["task_id"], "agent-task-role-check")

    def test_dashboard_can_scope_tasks_by_reviewer_role(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            report_dir = root / "reports"
            task_file = root / "agent_tasks.json"

            waiting_result = run_loan_review(_payload("张三", ["id_card", "bank_statement", "loan_purpose"]))
            waiting_record = save_report("loan_review", _payload("张三", ["id_card", "bank_statement", "loan_purpose"]), waiting_result, report_dir=report_dir)
            create_agent_task_from_report(waiting_record, task_file=task_file)

            bad_credit = dict(GOOD_CREDIT_SUMMARY)
            bad_credit["score"] = 580
            review_payload = _payload("赵六", COMPLETE_DOCUMENTS, bad_credit)
            review_result = run_loan_review(review_payload)
            review_record = save_report("loan_review", review_payload, review_result, report_dir=report_dir)
            risk_task = create_agent_task_from_report(review_record, task_file=task_file)

            dashboard = build_agent_dashboard(
                task_file=task_file,
                report_dir=report_dir,
                review_file=root / "manual_reviews.json",
                audit_file=root / "audit_events.json",
                reviewer_role="risk_reviewer",
            )

            self.assertEqual(dashboard["reviewer_role"], "risk_reviewer")
            self.assertEqual(dashboard["task_counts"]["open"], 1)
            self.assertEqual(dashboard["task_counts"]["manual_review_open"], 1)
            self.assertEqual([item["task_id"] for item in dashboard["recent_actions"]], [risk_task["id"]])

    def test_dashboard_counts_overdue_tasks(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            report_dir = root / "reports"
            task_file = root / "agent_tasks.json"
            audit_file = root / "audit_events.json"

            waiting_result = run_loan_review(_payload("张三", ["id_card", "bank_statement", "loan_purpose"]))
            waiting_record = save_report(
                "loan_review",
                _payload("张三", ["id_card", "bank_statement", "loan_purpose"]),
                waiting_result,
                report_dir=report_dir,
            )
            waiting_record["created_at"] = "2026-06-15T12:00:00"
            task = create_agent_task_from_report(waiting_record, task_file=task_file)

            dashboard = build_agent_dashboard(
                task_file=task_file,
                report_dir=report_dir,
                review_file=root / "manual_reviews.json",
                audit_file=audit_file,
                now="2026-06-18T12:00:01",
            )

            self.assertEqual(dashboard["task_counts"]["open"], 0)
            self.assertEqual(dashboard["task_counts"]["overdue"], 1)
            self.assertEqual(dashboard["task_counts"]["pending"], 1)
            self.assertEqual(dashboard["task_counts"]["document_request_pending"], 1)
            self.assertEqual(dashboard["recent_actions"][0]["task_id"], task["id"])
            self.assertEqual(dashboard["recent_actions"][0]["status"], "overdue")


if __name__ == "__main__":
    unittest.main()
