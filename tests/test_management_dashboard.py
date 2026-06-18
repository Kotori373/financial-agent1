import json
import tempfile
import unittest
from pathlib import Path

from bank_agent.agent import run_loan_review
from bank_agent.management_dashboard import build_management_dashboard
from bank_agent.report_store import save_report
from bank_agent.task_store import create_agent_task_from_report
from tests.test_agent import (
    GOOD_CREDIT_SUMMARY,
    LOW_RISK_STATEMENT,
    SPARSE_LOW_RISK_STATEMENT,
)
from tests.test_agent_tasks import COMPLETE_DOCUMENTS


def _payload(customer_name, submitted_documents, statement_csv=LOW_RISK_STATEMENT, credit_summary=None):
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
        "statement_csv": statement_csv,
    }


def _save_report_at(report_dir: Path, payload: dict, created_at: str) -> dict:
    result = run_loan_review(payload)
    record = save_report("loan_review", payload, result, report_dir=report_dir)
    record["created_at"] = created_at
    path = report_dir / ("%s.json" % record["id"])
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    return record


class ManagementDashboardTests(unittest.TestCase):
    def test_management_dashboard_handles_empty_data(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)

            dashboard = build_management_dashboard(
                report_dir=root / "reports",
                task_file=root / "agent_tasks.json",
                application_file=root / "applications.json",
                audit_file=root / "audit_events.json",
                review_file=root / "manual_reviews.json",
                now="2026-06-18T12:00:00",
            )

            self.assertEqual(dashboard["metrics"]["today_new_applications"], 0)
            self.assertEqual(dashboard["metrics"]["waiting_documents"], 0)
            self.assertEqual(dashboard["metrics"]["manual_review_required"], 0)
            self.assertEqual(dashboard["metrics"]["overdue_tasks"], 0)
            self.assertEqual(dashboard["metrics"]["high_risk_applications"], 0)
            self.assertEqual(dashboard["metrics"]["low_confidence_manual_reviews"], 0)
            self.assertEqual(dashboard["metrics"]["avg_processing_hours"], 0)
            self.assertEqual(len(dashboard["application_trend_7d"]), 7)
            self.assertEqual(sum(item["count"] for item in dashboard["application_trend_7d"]), 0)
            self.assertEqual(dashboard["sla_overdue_ranking"], [])
            self.assertEqual(dashboard["low_confidence_items"], [])

    def test_management_dashboard_summarizes_operating_metrics(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            report_dir = root / "reports"
            task_file = root / "agent_tasks.json"
            application_file = root / "applications.json"
            audit_file = root / "audit_events.json"
            review_file = root / "manual_reviews.json"

            auto_payload = _payload("auto-customer", COMPLETE_DOCUMENTS)
            auto_record = _save_report_at(report_dir, auto_payload, "2026-06-18T09:00:00")

            waiting_payload = _payload(
                "waiting-customer",
                ["id_card", "bank_statement", "loan_purpose"],
            )
            waiting_record = _save_report_at(report_dir, waiting_payload, "2026-06-16T09:00:00")
            waiting_task = create_agent_task_from_report(waiting_record, task_file=task_file)

            bad_credit = dict(GOOD_CREDIT_SUMMARY)
            bad_credit["score"] = 580
            high_risk_payload = _payload("high-risk-customer", COMPLETE_DOCUMENTS, credit_summary=bad_credit)
            high_risk_record = _save_report_at(report_dir, high_risk_payload, "2026-06-17T09:00:00")
            high_risk_task = create_agent_task_from_report(high_risk_record, task_file=task_file)

            low_confidence_payload = _payload(
                "low-confidence-customer",
                COMPLETE_DOCUMENTS,
                statement_csv=SPARSE_LOW_RISK_STATEMENT,
            )
            low_confidence_record = _save_report_at(report_dir, low_confidence_payload, "2026-06-18T10:00:00")
            low_confidence_task = create_agent_task_from_report(low_confidence_record, task_file=task_file)

            dashboard = build_management_dashboard(
                report_dir=report_dir,
                task_file=task_file,
                application_file=application_file,
                audit_file=audit_file,
                review_file=review_file,
                now="2026-06-18T12:00:00",
            )

            metrics = dashboard["metrics"]
            self.assertEqual(metrics["today_new_applications"], 2)
            self.assertEqual(metrics["waiting_documents"], 1)
            self.assertEqual(metrics["manual_review_required"], 2)
            self.assertEqual(metrics["overdue_tasks"], 1)
            self.assertEqual(metrics["high_risk_applications"], 1)
            self.assertEqual(metrics["low_confidence_manual_reviews"], 1)
            self.assertEqual(metrics["avg_processing_hours"], 0)

            backlog = {item["role_label"]: item for item in dashboard["role_backlog"]}
            self.assertEqual(backlog[waiting_task["assignee_role"]]["overdue"], 1)
            self.assertEqual(backlog[waiting_task["assignee_role"]]["total"], 2)
            self.assertEqual(backlog[high_risk_task["assignee_role"]]["open"], 1)

            trend = {item["date"]: item["count"] for item in dashboard["application_trend_7d"]}
            self.assertEqual(trend["2026-06-16"], 1)
            self.assertEqual(trend["2026-06-17"], 1)
            self.assertEqual(trend["2026-06-18"], 2)

            risk_distribution = dashboard["risk_distribution"]
            self.assertEqual(risk_distribution[auto_record["risk_level"]], 2)
            self.assertEqual(risk_distribution[waiting_record["risk_level"]], 1)
            self.assertEqual(risk_distribution[high_risk_record["risk_level"]], 1)

            self.assertEqual(dashboard["sla_overdue_ranking"][0]["task_id"], waiting_task["id"])
            self.assertEqual(dashboard["sla_overdue_ranking"][0]["overdue_hours"], 3)
            self.assertEqual(dashboard["low_confidence_items"][0]["report_id"], low_confidence_record["id"])
            self.assertEqual(dashboard["low_confidence_items"][0]["task_id"], low_confidence_task["id"])


if __name__ == "__main__":
    unittest.main()
