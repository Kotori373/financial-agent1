import base64
import tempfile
import unittest
from pathlib import Path

from bank_agent.approval_flow import build_approval_flow
from bank_agent.agent import run_loan_review
from bank_agent.application_store import upsert_application_from_report
from bank_agent.audit_store import list_audit_events
from bank_agent.document_store import list_document_uploads, save_document_upload
from bank_agent.document_verifier import verify_document_upload
from bank_agent.report_store import save_report
from bank_agent.review_store import list_manual_reviews
from bank_agent.task_actions import complete_agent_task, process_manual_review_task, remind_agent_task, resubmit_document_task
from bank_agent.task_store import create_agent_task_from_report, list_agent_tasks, update_agent_task
from tests.test_agent import GOOD_CREDIT_SUMMARY, LOAN_STATEMENT, SPARSE_LOW_RISK_STATEMENT


COMPLETE_DOCUMENTS = [
    "id_card",
    "income_proof",
    "credit_authorization",
    "bank_statement",
    "loan_purpose",
]

VALID_PDF_CONTENT = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF"
INVALID_PDF_CONTENT = b"not a pdf"


def _loan_payload(customer_name, submitted_documents, credit_summary=None):
    return {
        "customer": {"name": customer_name},
        "loan_type": "personal",
        "loan": {
            "amount": 200000,
            "annual_rate_percent": 4.8,
            "term_months": 36,
            "monthly_income": 18000,
            "existing_monthly_debt": 2000,
        },
        "submitted_documents": submitted_documents,
        "credit_summary": credit_summary or GOOD_CREDIT_SUMMARY,
        "statement_csv": LOAN_STATEMENT,
    }


def _record(report_id, result):
    return {
        "id": report_id,
        "type": "loan_review",
        "created_at": "2026-06-15T12:00:00",
        "customer_name": result["customer"]["name"],
        "risk_level": result["risk_result"]["risk_level"],
        "recommendation": result["risk_result"]["recommendation"],
        "result": result,
    }


def _approval_record(report_id):
    approval_flow = build_approval_flow(
        loan_amount=900000,
        risk_result={"risk_level": "高风险", "risk_score": 70, "triggered_rules": ["风险总分较高"]},
        credit_summary={},
    )
    return {
        "id": report_id,
        "type": "loan_review",
        "created_at": "2026-06-15T12:00:00",
        "customer_name": "approval-customer",
        "risk_level": "高风险",
        "recommendation": "建议人工复核",
        "result": {
            "customer": {"name": "approval-customer"},
            "risk_result": {
                "risk_level": "高风险",
                "risk_score": 70,
                "recommendation": "建议人工复核",
                "triggered_rules": ["风险总分较高"],
            },
            "agent_decision": {
                "application_status": "manual_review_required",
                "status_label": "需要人工复核",
                "next_action": "按分级审批流处理",
                "requested_documents": [],
                "follow_up_questions": [],
                "review_task": {
                    "task_type": "manual_review",
                    "title": "贷款初审人工复核",
                    "assignee_role": "客户经理",
                    "due_in_business_days": 3,
                    "priority": "high",
                    "reasons": ["风险总分较高"],
                    "approval_flow": approval_flow,
                },
            },
        },
    }


def _structured_review_opinion(
    income_authenticity="passed",
    credit_consistency="passed",
    document_completeness="complete",
    loan_purpose_reasonableness="reasonable",
):
    return {
        "income_authenticity": income_authenticity,
        "credit_consistency": credit_consistency,
        "document_completeness": document_completeness,
        "loan_purpose_reasonableness": loan_purpose_reasonableness,
    }


def _stable_low_risk_payload(customer_name, submitted_documents):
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
        "credit_summary": GOOD_CREDIT_SUMMARY,
        "statement_csv": """date,description,amount,type
2026-01-05,Salary,30000,income
2026-01-10,Living expense,-5000,expense
2026-02-05,Salary,30000,income
2026-02-10,Living expense,-5000,expense
2026-03-05,Salary,30000,income
2026-03-10,Living expense,-5000,expense
""",
    }


def _document_upload(document_code, file_name=None, content=None):
    content = content if content is not None else VALID_PDF_CONTENT
    return {
        "document_code": document_code,
        "file_name": file_name or ("%s.pdf" % document_code),
        "content_type": "application/pdf",
        "content_base64": base64.b64encode(content).decode("ascii"),
    }


class AgentTaskStoreTests(unittest.TestCase):
    def test_create_list_and_complete_waiting_document_task(self):
        result = run_loan_review(_loan_payload("张三", ["id_card", "bank_statement", "loan_purpose"]))

        with tempfile.TemporaryDirectory() as temp_dir:
            task_file = Path(temp_dir) / "agent_tasks.json"
            task = create_agent_task_from_report(_record("loan-review-test-1", result), task_file=task_file)

            self.assertEqual(task["id"], "agent-task-loan-review-test-1")
            self.assertEqual(task["status"], "open")
            self.assertEqual(task["task_type"], "document_request")
            self.assertEqual(task["application_status"], "waiting_documents")
            self.assertEqual(task["customer_name"], "张三")
            self.assertEqual(task["risk_level"], "中风险")
            self.assertIn("收入证明", [item["label"] for item in task["requested_documents"]])
            self.assertIn("客户经理", task["dispatch_reason"])
            self.assertIn("收入证明", task["dispatch_reason"])

            tasks = list_agent_tasks(task_file=task_file)
            self.assertEqual(len(tasks), 1)
            self.assertEqual(tasks[0]["id"], task["id"])

            completed = update_agent_task(task["id"], "done", task_file=task_file)
            self.assertEqual(completed["status"], "done")
            self.assertEqual(list_agent_tasks(status="open", task_file=task_file), [])
            self.assertEqual(len(list_agent_tasks(status="done", task_file=task_file)), 1)

    def test_create_manual_review_task_from_high_risk_report(self):
        bad_credit = dict(GOOD_CREDIT_SUMMARY)
        bad_credit["score"] = 580
        result = run_loan_review(_loan_payload("赵六", COMPLETE_DOCUMENTS, bad_credit))

        with tempfile.TemporaryDirectory() as temp_dir:
            task = create_agent_task_from_report(
                _record("loan-review-test-2", result),
                task_file=Path(temp_dir) / "agent_tasks.json",
            )

            self.assertEqual(task["task_type"], "manual_review")
            self.assertEqual(task["application_status"], "manual_review_required")
            self.assertEqual(task["assignee_role"], "风险经理")
            self.assertEqual(task["due_in_business_days"], 2)
            self.assertTrue(task["review_reasons"])
            self.assertIn("风险总分", task["dispatch_reason"])
            self.assertIn("风险经理", task["dispatch_reason"])

    def test_create_manual_review_task_from_low_confidence_report(self):
        payload = _stable_low_risk_payload("低置信客户", COMPLETE_DOCUMENTS)
        payload["statement_csv"] = SPARSE_LOW_RISK_STATEMENT
        result = run_loan_review(payload)

        with tempfile.TemporaryDirectory() as temp_dir:
            task = create_agent_task_from_report(
                _record("loan-review-low-confidence", result),
                task_file=Path(temp_dir) / "agent_tasks.json",
            )

            self.assertEqual(result["risk_result"]["risk_level"], "低风险")
            self.assertEqual(result["agent_confidence"]["level"], "low")
            self.assertEqual(task["task_type"], "manual_review")
            self.assertEqual(task["application_status"], "manual_review_required")
            self.assertEqual(task["assignee_role"], "客户经理")
            self.assertTrue(any("Agent 置信度低" in item for item in task["review_reasons"]))
            self.assertIn("Agent 置信度低", task["dispatch_reason"])

    def test_list_agent_tasks_can_filter_by_reviewer_role(self):
        bad_credit = dict(GOOD_CREDIT_SUMMARY)
        bad_credit["score"] = 580
        high_risk_result = run_loan_review(_loan_payload("赵六", COMPLETE_DOCUMENTS, bad_credit))
        document_result = run_loan_review(_loan_payload("张三", ["id_card", "bank_statement", "loan_purpose"]))

        with tempfile.TemporaryDirectory() as temp_dir:
            task_file = Path(temp_dir) / "agent_tasks.json"
            risk_task = create_agent_task_from_report(_record("loan-review-risk-role", high_risk_result), task_file=task_file)
            document_task = create_agent_task_from_report(_record("loan-review-doc-role", document_result), task_file=task_file)

            customer_tasks = list_agent_tasks(
                status="open",
                reviewer_role="customer_manager",
                task_file=task_file,
                now="2026-06-16T12:00:00",
            )
            risk_tasks = list_agent_tasks(
                status="open",
                reviewer_role="risk_reviewer",
                task_file=task_file,
                now="2026-06-16T12:00:00",
            )

            self.assertEqual([task["id"] for task in customer_tasks], [document_task["id"]])
            self.assertEqual([task["id"] for task in risk_tasks], [risk_task["id"]])
            with self.assertRaises(ValueError):
                list_agent_tasks(reviewer_role="unknown_role", task_file=task_file)

    def test_list_agent_tasks_marks_overdue_and_records_audit_event(self):
        result = run_loan_review(_loan_payload("张三", ["id_card", "bank_statement", "loan_purpose"]))

        with tempfile.TemporaryDirectory() as temp_dir:
            task_file = Path(temp_dir) / "agent_tasks.json"
            audit_file = Path(temp_dir) / "audit_events.json"
            task = create_agent_task_from_report(_record("loan-review-overdue", result), task_file=task_file)

            tasks = list_agent_tasks(
                status="overdue",
                task_file=task_file,
                audit_file=audit_file,
                now="2026-06-18T12:00:01",
            )

            self.assertEqual(task["due_at"], "2026-06-17T12:00:00")
            self.assertEqual([item["id"] for item in tasks], [task["id"]])
            self.assertEqual(tasks[0]["status"], "overdue")
            self.assertEqual(tasks[0]["status_label"], "已超时")
            events = list_audit_events(event_type="task_overdue", audit_file=audit_file)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["task_id"], task["id"])
            self.assertEqual(events[0]["metadata"]["due_at"], "2026-06-17T12:00:00")

            list_agent_tasks(
                status="overdue",
                task_file=task_file,
                audit_file=audit_file,
                now="2026-06-18T12:10:00",
            )
            self.assertEqual(len(list_audit_events(event_type="task_overdue", audit_file=audit_file)), 1)

    def test_remind_agent_task_records_overdue_reminder(self):
        result = run_loan_review(_loan_payload("张三", ["id_card", "bank_statement", "loan_purpose"]))

        with tempfile.TemporaryDirectory() as temp_dir:
            task_file = Path(temp_dir) / "agent_tasks.json"
            audit_file = Path(temp_dir) / "audit_events.json"
            task = create_agent_task_from_report(_record("loan-review-remind", result), task_file=task_file)
            list_agent_tasks(status="overdue", task_file=task_file, now="2026-06-18T12:00:01")

            response = remind_agent_task(
                task["id"],
                {"current_user_id": "customer-manager-a", "comment": "请尽快处理超时待办"},
                task_file=task_file,
                audit_file=audit_file,
            )

            self.assertTrue(response["reminded"])
            self.assertEqual(response["task"]["status"], "overdue")
            events = list_audit_events(event_type="task_reminded", audit_file=audit_file)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["task_id"], task["id"])
            self.assertEqual(events[0]["actor"], "客户经理A")
            self.assertEqual(events[0]["metadata"]["comment"], "请尽快处理超时待办")

    def test_auto_pass_report_does_not_create_task(self):
        result = run_loan_review(
            {
                "customer": {"name": "王五"},
                "loan_type": "personal",
                "loan": {
                    "amount": 100000,
                    "annual_rate_percent": 4.8,
                    "term_months": 36,
                    "monthly_income": 30000,
                    "existing_monthly_debt": 0,
                },
                "submitted_documents": COMPLETE_DOCUMENTS,
                "credit_summary": GOOD_CREDIT_SUMMARY,
                "statement_csv": """date,description,amount,type
2026-01-05,Salary,30000,income
2026-01-10,Living expense,-5000,expense
2026-02-05,Salary,30000,income
2026-02-10,Living expense,-5000,expense
2026-03-05,Salary,30000,income
2026-03-10,Living expense,-5000,expense
""",
            }
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            task_file = Path(temp_dir) / "agent_tasks.json"
            task = create_agent_task_from_report(_record("loan-review-test-3", result), task_file=task_file)

            self.assertIsNone(task)
            self.assertEqual(list_agent_tasks(task_file=task_file), [])

    def test_update_rejects_unknown_task(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaises(FileNotFoundError):
                update_agent_task("agent-task-missing", "done", task_file=Path(temp_dir) / "agent_tasks.json")

    def test_resubmit_document_task_creates_manual_review_after_document_verification_passes(self):
        payload = _stable_low_risk_payload("王五", ["id_card", "bank_statement", "loan_purpose"])
        result = run_loan_review(payload)

        with tempfile.TemporaryDirectory() as temp_dir:
            report_dir = Path(temp_dir) / "reports"
            task_file = Path(temp_dir) / "agent_tasks.json"
            record = save_report("loan_review", payload, result, report_dir=report_dir)
            task = create_agent_task_from_report(record, task_file=task_file)

            response = resubmit_document_task(
                task["id"],
                [_document_upload("income_proof"), _document_upload("credit_authorization")],
                current_user_id="customer-manager-a",
                task_file=task_file,
                report_dir=report_dir,
                document_dir=Path(temp_dir) / "documents",
                document_index_file=Path(temp_dir) / "document_uploads.json",
            )

            self.assertEqual(response["old_task"]["status"], "done")
            self.assertTrue(response["resubmitted"])
            self.assertEqual(response["next_task"]["task_type"], "manual_review")
            self.assertEqual(response["next_task"]["status"], "open")
            self.assertEqual(response["result"]["agent_decision"]["application_status"], "manual_review_required")
            self.assertEqual(response["result"]["document_verification"]["status"], "passed")
            self.assertIn("材料规格核验通过", response["next_task"]["review_reasons"])
            self.assertIn("income_proof", response["new_report"]["input"]["submitted_documents"])
            self.assertEqual(len(response["document_uploads"]), 2)
            self.assertTrue(Path(response["document_uploads"][0]["stored_path"]).is_file())
            self.assertTrue(response["flow_summary"]["resubmitted"])
            self.assertEqual(response["flow_summary"]["original_task"]["status_after"], "done")
            self.assertEqual(response["flow_summary"]["new_report"]["id"], response["new_report"]["id"])
            self.assertEqual(response["flow_summary"]["next_task"]["type"], "manual_review")
            self.assertEqual(response["flow_summary"]["remaining_documents"], [])
            self.assertEqual([item["status"] for item in response["flow_summary"]["uploads"]], ["passed", "passed"])
            self.assertEqual(len(list_agent_tasks(status="open", task_file=task_file)), 1)

    def test_resubmit_document_task_creates_manual_review_task_when_risk_remains_medium(self):
        payload = _loan_payload("张三", ["id_card", "bank_statement", "loan_purpose"])
        result = run_loan_review(payload)

        with tempfile.TemporaryDirectory() as temp_dir:
            report_dir = Path(temp_dir) / "reports"
            task_file = Path(temp_dir) / "agent_tasks.json"
            record = save_report("loan_review", payload, result, report_dir=report_dir)
            task = create_agent_task_from_report(record, task_file=task_file)

            response = resubmit_document_task(
                task["id"],
                [_document_upload("income_proof"), _document_upload("credit_authorization")],
                current_user_id="customer-manager-a",
                task_file=task_file,
                report_dir=report_dir,
                document_dir=Path(temp_dir) / "documents",
                document_index_file=Path(temp_dir) / "document_uploads.json",
            )

            self.assertEqual(response["result"]["agent_decision"]["application_status"], "manual_review_required")
            self.assertEqual(response["next_task"]["task_type"], "manual_review")
            self.assertEqual(response["next_task"]["status"], "open")
            self.assertEqual(response["next_task"]["report_id"], response["new_report"]["id"])
            self.assertEqual(len(list_agent_tasks(status="open", task_file=task_file)), 1)

    def test_resubmit_document_task_can_submit_partial_documents(self):
        payload = _stable_low_risk_payload("王五", ["id_card", "bank_statement", "loan_purpose"])
        result = run_loan_review(payload)

        with tempfile.TemporaryDirectory() as temp_dir:
            report_dir = Path(temp_dir) / "reports"
            task_file = Path(temp_dir) / "agent_tasks.json"
            record = save_report("loan_review", payload, result, report_dir=report_dir)
            task = create_agent_task_from_report(record, task_file=task_file)

            response = resubmit_document_task(
                task["id"],
                [_document_upload("income_proof")],
                current_user_id="customer-manager-a",
                task_file=task_file,
                report_dir=report_dir,
                document_dir=Path(temp_dir) / "documents",
                document_index_file=Path(temp_dir) / "document_uploads.json",
            )

            self.assertEqual(response["old_task"]["status"], "done")
            self.assertTrue(response["resubmitted"])
            self.assertEqual(response["result"]["agent_decision"]["application_status"], "waiting_documents")
            self.assertEqual(response["next_task"]["task_type"], "document_request")
            requested_codes = [item["code"] for item in response["next_task"]["requested_documents"]]
            self.assertEqual(requested_codes, ["credit_authorization"])
            self.assertEqual(response["flow_summary"]["remaining_documents"], ["credit_authorization"])

    def test_resubmit_document_task_keeps_task_open_when_all_uploads_fail_verification(self):
        payload = _stable_low_risk_payload("王五", ["id_card", "bank_statement", "loan_purpose"])
        result = run_loan_review(payload)

        with tempfile.TemporaryDirectory() as temp_dir:
            report_dir = Path(temp_dir) / "reports"
            task_file = Path(temp_dir) / "agent_tasks.json"
            record = save_report("loan_review", payload, result, report_dir=report_dir)
            task = create_agent_task_from_report(record, task_file=task_file)

            response = resubmit_document_task(
                task["id"],
                [_document_upload("income_proof", content=INVALID_PDF_CONTENT)],
                current_user_id="customer-manager-a",
                task_file=task_file,
                report_dir=report_dir,
                document_dir=Path(temp_dir) / "documents",
                document_index_file=Path(temp_dir) / "document_uploads.json",
            )

            self.assertFalse(response["resubmitted"])
            self.assertEqual(response["old_task"]["status"], "open")
            self.assertEqual(response["next_task"]["id"], task["id"])
            self.assertIsNone(response["new_report"])
            self.assertEqual(response["document_verification"]["status"], "failed")
            self.assertEqual(response["document_verification"]["failed_count"], 1)
            self.assertFalse(response["flow_summary"]["resubmitted"])
            self.assertEqual(response["flow_summary"]["original_task"]["status_after"], "open")
            self.assertIsNone(response["flow_summary"]["new_report"])
            self.assertEqual(response["flow_summary"]["next_task"]["id"], task["id"])
            self.assertEqual(response["flow_summary"]["uploads"][0]["status"], "failed")
            remaining_tasks = list_agent_tasks(task_file=task_file)
            self.assertEqual([item["id"] for item in remaining_tasks], [task["id"]])
            self.assertNotEqual(remaining_tasks[0]["status"], "done")

    def test_resubmit_document_task_rejects_wrong_current_user_role(self):
        payload = _stable_low_risk_payload("王五", ["id_card", "bank_statement", "loan_purpose"])
        result = run_loan_review(payload)

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            report_dir = root / "reports"
            task_file = root / "agent_tasks.json"
            application_file = root / "applications.json"
            audit_file = root / "audit_events.json"
            document_index_file = root / "document_uploads.json"
            record = save_report("loan_review", payload, result, report_dir=report_dir)
            task = create_agent_task_from_report(record, task_file=task_file)
            application = upsert_application_from_report(
                record,
                task=task,
                application_file=application_file,
                audit_file=audit_file,
            )

            with self.assertRaises(ValueError) as context:
                resubmit_document_task(
                    task["id"],
                    [_document_upload("income_proof")],
                    current_user_id="risk-manager-a",
                    task_file=task_file,
                    report_dir=report_dir,
                    document_dir=root / "documents",
                    document_index_file=document_index_file,
                    application_file=application_file,
                    audit_file=audit_file,
                )

            self.assertIn("当前用户岗位无权处理该待办", str(context.exception))
            remaining_tasks = list_agent_tasks(task_file=task_file)
            self.assertEqual([item["id"] for item in remaining_tasks], [task["id"]])
            self.assertNotEqual(remaining_tasks[0]["status"], "done")
            self.assertEqual(list_document_uploads(index_file=document_index_file), [])
            events = list_audit_events(event_type="task_permission_denied", audit_file=audit_file)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["application_id"], application["application_id"])
            self.assertEqual(events[0]["report_id"], record["id"])
            self.assertEqual(events[0]["task_id"], task["id"])
            self.assertEqual(events[0]["actor"], "风险经理A")
            self.assertEqual(events[0]["metadata"]["expected_role"], "customer_manager")
            self.assertEqual(events[0]["metadata"]["submitted_role"], "risk_reviewer")
            self.assertEqual(events[0]["metadata"]["current_user_id"], "risk-manager-a")

    def test_resubmit_rejects_manual_review_task(self):
        bad_credit = dict(GOOD_CREDIT_SUMMARY)
        bad_credit["score"] = 580
        result = run_loan_review(_loan_payload("赵六", COMPLETE_DOCUMENTS, bad_credit))

        with tempfile.TemporaryDirectory() as temp_dir:
            report_dir = Path(temp_dir) / "reports"
            task_file = Path(temp_dir) / "agent_tasks.json"
            record = save_report("loan_review", _loan_payload("赵六", COMPLETE_DOCUMENTS, bad_credit), result, report_dir=report_dir)
            task = create_agent_task_from_report(record, task_file=task_file)

            with self.assertRaises(ValueError):
                resubmit_document_task(
                    task["id"],
                    [_document_upload("income_proof")],
                    current_user_id="customer-manager-a",
                    task_file=task_file,
                    report_dir=report_dir,
                    document_dir=Path(temp_dir) / "documents",
                    document_index_file=Path(temp_dir) / "document_uploads.json",
                )

    def test_complete_agent_task_rejects_wrong_current_user_role(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            application_file = Path(temp_dir) / "applications.json"
            audit_file = Path(temp_dir) / "audit_events.json"
            task_file = Path(temp_dir) / "agent_tasks.json"
            record = _approval_record("loan-review-complete-permission")
            task = create_agent_task_from_report(record, task_file=task_file)
            application = upsert_application_from_report(
                record,
                task=task,
                application_file=application_file,
                audit_file=audit_file,
            )

            with self.assertRaises(ValueError) as context:
                complete_agent_task(
                    task["id"],
                    {"status": "done", "current_user_id": "customer-manager-a"},
                    task_file=task_file,
                    application_file=application_file,
                    audit_file=audit_file,
                )

            self.assertIn("当前用户岗位无权处理该待办", str(context.exception))
            remaining_tasks = list_agent_tasks(task_file=task_file)
            self.assertEqual([item["id"] for item in remaining_tasks], [task["id"]])
            self.assertNotEqual(remaining_tasks[0]["status"], "done")
            events = list_audit_events(event_type="task_permission_denied", audit_file=audit_file)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["application_id"], application["application_id"])
            self.assertEqual(events[0]["metadata"]["expected_role"], "risk_reviewer")
            self.assertEqual(events[0]["metadata"]["submitted_role"], "customer_manager")
            self.assertEqual(events[0]["metadata"]["operation"], "complete_task")
            self.assertEqual(events[0]["metadata"]["permission_matrix_version_id"], "permission-matrix-version-000001")

    def test_complete_agent_task_records_actor_when_current_user_role_matches(self):
        result = run_loan_review(_loan_payload("张三", ["id_card", "bank_statement", "loan_purpose"]))

        with tempfile.TemporaryDirectory() as temp_dir:
            application_file = Path(temp_dir) / "applications.json"
            audit_file = Path(temp_dir) / "audit_events.json"
            task_file = Path(temp_dir) / "agent_tasks.json"
            record = save_report(
                "loan_review",
                _loan_payload("张三", ["id_card", "bank_statement", "loan_purpose"]),
                result,
                report_dir=Path(temp_dir) / "reports",
            )
            task = create_agent_task_from_report(record, task_file=task_file)
            upsert_application_from_report(record, task=task, application_file=application_file, audit_file=audit_file)

            response = complete_agent_task(
                task["id"],
                {"status": "done", "current_user_id": "customer-manager-a"},
                task_file=task_file,
                application_file=application_file,
                audit_file=audit_file,
            )

            self.assertTrue(response["completed"])
            self.assertEqual(response["task"]["status"], "done")
            events = list_audit_events(event_type="task_completed", audit_file=audit_file)
            self.assertEqual(events[-1]["metadata"]["permission_matrix_version_id"], "permission-matrix-version-000001")
            self.assertEqual(events[-1]["metadata"]["permission_matrix_version_number"], 1)
            self.assertEqual(events[-1]["actor"], "客户经理A")

    def test_process_manual_review_task_can_approve_application(self):
        bad_credit = dict(GOOD_CREDIT_SUMMARY)
        bad_credit["score"] = 580
        payload = _loan_payload("赵六", COMPLETE_DOCUMENTS, bad_credit)
        result = run_loan_review(payload)

        with tempfile.TemporaryDirectory() as temp_dir:
            task_file = Path(temp_dir) / "agent_tasks.json"
            review_file = Path(temp_dir) / "manual_reviews.json"
            record = save_report("loan_review", payload, result, report_dir=Path(temp_dir) / "reports")
            task = create_agent_task_from_report(record, task_file=task_file)

            response = process_manual_review_task(
                task["id"],
                {
                    "decision": "approved",
                    "reviewer_user_id": "risk-manager-a",
                    "reviewer": "风险经理A",
                    "reviewer_role": "risk_reviewer",
                    "structured_opinion": _structured_review_opinion(),
                    "comment": "材料与征信核对通过，同意进入审批。",
                },
                task_file=task_file,
                review_file=review_file,
            )
            if response["next_task"]:
                response = process_manual_review_task(
                    response["next_task"]["id"],
                    {
                        "decision": "approved",
                        "reviewer_user_id": "risk-manager-a",
                        "reviewer": "风险经理A",
                        "structured_opinion": _structured_review_opinion(),
                        "comment": "风险可控，同意通过",
                    },
                    task_file=task_file,
                    review_file=review_file,
                )

            self.assertEqual(response["old_task"]["status"], "done")
            self.assertIsNone(response["next_task"])
            self.assertEqual(response["review"]["decision"], "approved")
            self.assertIn(response["review"]["reviewer"], ["风险经理A"])
            self.assertEqual(response["flow_summary"]["final_status"], "approved")
            self.assertGreaterEqual(len(list_manual_reviews(report_id=record["id"], review_file=review_file)), 1)
            self.assertEqual(list_agent_tasks(status="open", task_file=task_file), [])

    def test_process_manual_review_task_saves_structured_opinion(self):
        bad_credit = dict(GOOD_CREDIT_SUMMARY)
        bad_credit["score"] = 580
        payload = _loan_payload("structured-review", COMPLETE_DOCUMENTS, bad_credit)
        result = run_loan_review(payload)

        with tempfile.TemporaryDirectory() as temp_dir:
            task_file = Path(temp_dir) / "agent_tasks.json"
            review_file = Path(temp_dir) / "manual_reviews.json"
            record = save_report("loan_review", payload, result, report_dir=Path(temp_dir) / "reports")
            task = create_agent_task_from_report(record, task_file=task_file)

            response = process_manual_review_task(
                task["id"],
                {
                    "decision": "approved",
                    "reviewer_user_id": "risk-manager-a",
                    "reviewer": "风险经理A",
                    "reviewer_role": "risk_reviewer",
                    "structured_opinion": _structured_review_opinion(
                        income_authenticity="concern",
                        credit_consistency="passed",
                        document_completeness="complete",
                        loan_purpose_reasonableness="reasonable",
                    ),
                    "comment": "收入存在波动，但材料和征信可接受。",
                },
                task_file=task_file,
                review_file=review_file,
            )

            opinion = response["review"]["structured_opinion"]
            self.assertEqual(opinion["income_authenticity"]["value"], "concern")
            self.assertEqual(opinion["income_authenticity"]["label"], "存疑")
            self.assertEqual(opinion["document_completeness"]["field_label"], "材料完整性")
            self.assertIn("收入真实性：存疑", response["review"]["structured_summary"])
            self.assertEqual(response["flow_summary"]["review"]["structured_opinion"], opinion)

    def test_process_manual_review_task_requires_structured_opinion(self):
        bad_credit = dict(GOOD_CREDIT_SUMMARY)
        bad_credit["score"] = 580
        payload = _loan_payload("missing-structured-review", COMPLETE_DOCUMENTS, bad_credit)
        result = run_loan_review(payload)

        with tempfile.TemporaryDirectory() as temp_dir:
            task_file = Path(temp_dir) / "agent_tasks.json"
            review_file = Path(temp_dir) / "manual_reviews.json"
            record = save_report("loan_review", payload, result, report_dir=Path(temp_dir) / "reports")
            task = create_agent_task_from_report(record, task_file=task_file)

            with self.assertRaises(ValueError) as context:
                process_manual_review_task(
                    task["id"],
                    {
                        "decision": "approved",
                        "reviewer_user_id": "risk-manager-a",
                        "reviewer": "风险经理A",
                        "reviewer_role": "risk_reviewer",
                        "comment": "只有文本意见不应通过。",
                    },
                    task_file=task_file,
                    review_file=review_file,
                )

            self.assertIn("structured_opinion is required", str(context.exception))
            self.assertEqual(list_manual_reviews(report_id=record["id"], review_file=review_file), [])

    def test_process_manual_review_task_routes_to_next_approval_step(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            task_file = Path(temp_dir) / "agent_tasks.json"
            review_file = Path(temp_dir) / "manual_reviews.json"
            record = _approval_record("loan-review-approval-flow")
            task = create_agent_task_from_report(record, task_file=task_file)

            self.assertEqual(task["approval_step_id"], "risk_reviewer_review")
            self.assertEqual(task["assignee_role"], "风险经理")

            first = process_manual_review_task(
                task["id"],
                {
                    "decision": "approved",
                    "reviewer_user_id": "risk-manager-a",
                    "reviewer": "风险经理A",
                    "reviewer_role": "risk_reviewer",
                    "structured_opinion": _structured_review_opinion(),
                    "comment": "风险可控，同意提交分行主管审批",
                },
                task_file=task_file,
                review_file=review_file,
            )

            self.assertEqual(first["old_task"]["status"], "done")
            self.assertEqual(first["flow_summary"]["final_status"], "manual_review_required")
            self.assertEqual(first["next_task"]["task_type"], "manual_review")
            self.assertEqual(first["next_task"]["approval_step_id"], "branch_manager_review")
            self.assertEqual(first["next_task"]["assignee_role"], "分行主管")
            self.assertEqual([item["id"] for item in list_agent_tasks(status="open", task_file=task_file)], [first["next_task"]["id"]])

            final = process_manual_review_task(
                first["next_task"]["id"],
                {
                    "decision": "approved",
                    "reviewer_user_id": "branch-manager-a",
                    "reviewer": "分行主管A",
                    "reviewer_role": "branch_manager",
                    "structured_opinion": _structured_review_opinion(),
                    "comment": "同意审批",
                },
                task_file=task_file,
                review_file=review_file,
            )

            self.assertIsNone(final["next_task"])
            self.assertEqual(final["flow_summary"]["final_status"], "approved")
            self.assertEqual(len(list_manual_reviews(report_id=record["id"], review_file=review_file)), 2)
            self.assertEqual(list_agent_tasks(status="open", task_file=task_file), [])

    def test_process_manual_review_task_rejects_wrong_reviewer_role(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            application_file = Path(temp_dir) / "applications.json"
            audit_file = Path(temp_dir) / "audit_events.json"
            task_file = Path(temp_dir) / "agent_tasks.json"
            review_file = Path(temp_dir) / "manual_reviews.json"
            record = _approval_record("loan-review-role-check")
            task = create_agent_task_from_report(record, task_file=task_file)
            application = upsert_application_from_report(
                record,
                task=task,
                application_file=application_file,
                audit_file=audit_file,
            )
            with self.assertRaises(ValueError) as context:
                process_manual_review_task(
                    task["id"],
                    {
                        "decision": "approved",
                    "reviewer_user_id": "customer-manager-a",
                    "reviewer": "客户经理",
                    "reviewer_role": "customer_manager",
                    "structured_opinion": _structured_review_opinion(),
                    "comment": "尝试越权审批",
                    },
                    task_file=task_file,
                    review_file=review_file,
                    application_file=application_file,
                    audit_file=audit_file,
                )

            self.assertIn("提交岗位与当前审批角色不匹配", str(context.exception))
            self.assertEqual(len(list_manual_reviews(report_id=record["id"], review_file=review_file)), 0)
            events = list_audit_events(event_type="approval_role_mismatch", audit_file=audit_file)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["application_id"], application["application_id"])
            self.assertEqual(events[0]["report_id"], record["id"])
            self.assertEqual(events[0]["task_id"], task["id"])
            self.assertEqual(events[0]["actor"], "客户经理A")
            self.assertEqual(events[0]["metadata"]["expected_role"], "risk_reviewer")
            self.assertEqual(events[0]["metadata"]["submitted_role"], "customer_manager")
            self.assertEqual(events[0]["metadata"]["reviewer"], "客户经理A")
            self.assertEqual(events[0]["metadata"]["decision"], "approved")
            self.assertIn("风险经理(risk_reviewer)", events[0]["detail"])
            self.assertIn("客户经理(customer_manager)", events[0]["detail"])

    def test_process_manual_review_task_uses_login_user_instead_of_payload_role(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            application_file = Path(temp_dir) / "applications.json"
            audit_file = Path(temp_dir) / "audit_events.json"
            task_file = Path(temp_dir) / "agent_tasks.json"
            review_file = Path(temp_dir) / "manual_reviews.json"
            record = _approval_record("loan-review-reviewer-user-check")
            task = create_agent_task_from_report(record, task_file=task_file)
            upsert_application_from_report(
                record,
                task=task,
                application_file=application_file,
                audit_file=audit_file,
            )
            response = process_manual_review_task(
                task["id"],
                {
                    "decision": "approved",
                    "reviewer_user_id": "risk-manager-a",
                    "reviewer": "客户经理A",
                    "reviewer_role": "customer_manager",
                    "structured_opinion": _structured_review_opinion(),
                    "comment": "前端字段被篡改，但后端应使用登录用户岗位",
                },
                task_file=task_file,
                review_file=review_file,
                application_file=application_file,
                audit_file=audit_file,
            )

            self.assertEqual(response["review"]["reviewer"], "风险经理A")
            self.assertEqual(response["review"]["reviewer_user_id"], "risk-manager-a")
            self.assertEqual(response["review"]["reviewer_role"], "risk_reviewer")
            self.assertEqual(list_audit_events(event_type="approval_role_mismatch", audit_file=audit_file), [])

    def test_process_manual_review_task_requires_login_user(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            application_file = Path(temp_dir) / "applications.json"
            audit_file = Path(temp_dir) / "audit_events.json"
            task_file = Path(temp_dir) / "agent_tasks.json"
            review_file = Path(temp_dir) / "manual_reviews.json"
            record = _approval_record("loan-review-login-user-required")
            task = create_agent_task_from_report(record, task_file=task_file)
            upsert_application_from_report(
                record,
                task=task,
                application_file=application_file,
                audit_file=audit_file,
            )

            with self.assertRaises(ValueError) as context:
                process_manual_review_task(
                    task["id"],
                    {
                        "decision": "approved",
                        "comment": "缺少登录用户",
                    },
                    task_file=task_file,
                    review_file=review_file,
                    application_file=application_file,
                    audit_file=audit_file,
                )

            self.assertIn("reviewer_user_id is required", str(context.exception))
            self.assertEqual(len(list_manual_reviews(report_id=record["id"], review_file=review_file)), 0)
            self.assertEqual(list_audit_events(event_type="approval_role_mismatch", audit_file=audit_file), [])

    def test_process_manual_review_task_can_reject_application(self):
        bad_credit = dict(GOOD_CREDIT_SUMMARY)
        bad_credit["score"] = 580
        payload = _loan_payload("赵六", COMPLETE_DOCUMENTS, bad_credit)
        result = run_loan_review(payload)

        with tempfile.TemporaryDirectory() as temp_dir:
            task_file = Path(temp_dir) / "agent_tasks.json"
            review_file = Path(temp_dir) / "manual_reviews.json"
            record = save_report("loan_review", payload, result, report_dir=Path(temp_dir) / "reports")
            task = create_agent_task_from_report(record, task_file=task_file)

            response = process_manual_review_task(
                task["id"],
                {
                    "decision": "rejected",
                    "reviewer_user_id": "risk-manager-a",
                    "reviewer": "风险经理A",
                    "reviewer_role": "risk_reviewer",
                    "structured_opinion": _structured_review_opinion(
                        income_authenticity="failed",
                        credit_consistency="failed",
                        document_completeness="complete",
                        loan_purpose_reasonableness="concern",
                    ),
                    "comment": "征信评分低于政策准入要求，拒绝本次申请。",
                },
                task_file=task_file,
                review_file=review_file,
            )

            self.assertEqual(response["old_task"]["status"], "done")
            self.assertIsNone(response["next_task"])
            self.assertEqual(response["review"]["decision"], "rejected")
            self.assertEqual(response["flow_summary"]["final_status"], "rejected")
            self.assertEqual(list_manual_reviews(task_id=task["id"], review_file=review_file)[0]["decision"], "rejected")

    def test_process_manual_review_task_can_return_to_document_request(self):
        bad_credit = dict(GOOD_CREDIT_SUMMARY)
        bad_credit["score"] = 580
        payload = _loan_payload("赵六", COMPLETE_DOCUMENTS, bad_credit)
        result = run_loan_review(payload)

        with tempfile.TemporaryDirectory() as temp_dir:
            task_file = Path(temp_dir) / "agent_tasks.json"
            review_file = Path(temp_dir) / "manual_reviews.json"
            record = save_report("loan_review", payload, result, report_dir=Path(temp_dir) / "reports")
            task = create_agent_task_from_report(record, task_file=task_file)

            response = process_manual_review_task(
                task["id"],
                {
                    "decision": "request_documents",
                    "reviewer_user_id": "risk-manager-a",
                    "reviewer": "风险经理A",
                    "reviewer_role": "risk_reviewer",
                    "structured_opinion": _structured_review_opinion(
                        income_authenticity="concern",
                        credit_consistency="passed",
                        document_completeness="needs_supplement",
                        loan_purpose_reasonableness="reasonable",
                    ),
                    "comment": "收入证明有效期不足，请补充近期开具版本。",
                    "requested_documents": ["income_proof"],
                },
                task_file=task_file,
                review_file=review_file,
            )

            self.assertEqual(response["old_task"]["status"], "done")
            self.assertEqual(response["review"]["decision"], "request_documents")
            self.assertEqual(response["next_task"]["task_type"], "document_request")
            self.assertEqual(response["next_task"]["status"], "open")
            self.assertEqual([item["code"] for item in response["next_task"]["requested_documents"]], ["income_proof"])
            self.assertEqual(response["flow_summary"]["final_status"], "waiting_documents")
            self.assertEqual(response["flow_summary"]["next_task"]["type"], "document_request")
            self.assertEqual(len(list_agent_tasks(status="open", task_file=task_file)), 1)

    def test_process_manual_review_task_rejects_document_request_task(self):
        result = run_loan_review(_loan_payload("张三", ["id_card", "bank_statement", "loan_purpose"]))

        with tempfile.TemporaryDirectory() as temp_dir:
            task_file = Path(temp_dir) / "agent_tasks.json"
            record = save_report("loan_review", _loan_payload("张三", ["id_card", "bank_statement", "loan_purpose"]), result, report_dir=Path(temp_dir) / "reports")
            task = create_agent_task_from_report(record, task_file=task_file)

            with self.assertRaises(ValueError):
                process_manual_review_task(
                    task["id"],
                    {"decision": "approved", "reviewer": "客户经理A", "comment": "不应处理"},
                    task_file=task_file,
                    review_file=Path(temp_dir) / "manual_reviews.json",
                )

    def test_document_upload_rejects_unsupported_file_type(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaises(ValueError):
                save_document_upload(
                    report_id="loan-review-test-4",
                    task_id="agent-task-loan-review-test-4",
                    document_code="income_proof",
                    file_name="income.exe",
                    content_type="application/octet-stream",
                    content_base64=base64.b64encode(b"bad").decode("ascii"),
                    document_dir=Path(temp_dir) / "documents",
                    index_file=Path(temp_dir) / "document_uploads.json",
                )

    def test_document_upload_can_be_listed_by_report(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            index_file = Path(temp_dir) / "document_uploads.json"
            upload = save_document_upload(
                report_id="loan-review-test-5",
                task_id="agent-task-loan-review-test-5",
                document_code="bank_statement",
                file_name="statement.csv",
                content_type="text/csv",
                content_base64=base64.b64encode(b"date,amount\n").decode("ascii"),
                document_dir=Path(temp_dir) / "documents",
                index_file=index_file,
            )

            uploads = list_document_uploads(report_id="loan-review-test-5", index_file=index_file)
            self.assertEqual([item["id"] for item in uploads], [upload["id"]])
            self.assertEqual(uploads[0]["document_code"], "bank_statement")

            task_uploads = list_document_uploads(task_id="agent-task-loan-review-test-5", index_file=index_file)
            self.assertEqual([item["id"] for item in task_uploads], [upload["id"]])

    def test_document_verifier_rejects_invalid_pdf_content(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            upload = save_document_upload(
                report_id="loan-review-test-6",
                task_id="agent-task-loan-review-test-6",
                document_code="income_proof",
                file_name="income_proof.pdf",
                content_type="application/pdf",
                content_base64=base64.b64encode(INVALID_PDF_CONTENT).decode("ascii"),
                document_dir=Path(temp_dir) / "documents",
                index_file=Path(temp_dir) / "document_uploads.json",
            )

            verification = verify_document_upload(upload)
            self.assertEqual(verification["status"], "failed")
            self.assertIn("PDF 文件头无效", verification["issues"])


if __name__ == "__main__":
    unittest.main()
