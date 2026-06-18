import tempfile
import unittest
from pathlib import Path

from bank_agent.audit_store import list_audit_events
from bank_agent.exception_store import (
    create_exception_task,
    escalate_exception_task,
    ignore_exception_task,
    list_exception_tasks,
    retry_exception_task,
)


class ExceptionTaskTests(unittest.TestCase):
    def test_create_exception_task_records_audit_event(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            exception_file = root / "exception_tasks.json"
            audit_file = root / "audit_events.json"

            task = create_exception_task(
                exception_type="csv_parse_failed",
                title="CSV 解析失败",
                detail="statement transaction 1 amount must be a number",
                source="parse_statement",
                report_id="loan-review-test",
                retry_payload={"statement_csv": "bad"},
                metadata={"field": "statement_csv"},
                exception_file=exception_file,
                audit_file=audit_file,
            )

            self.assertEqual(task["status"], "open")
            self.assertEqual(task["exception_type"], "csv_parse_failed")
            self.assertEqual(task["report_id"], "loan-review-test")
            self.assertEqual(task["retry_count"], 0)
            self.assertTrue(task["retryable"])
            self.assertEqual(list_exception_tasks(exception_file=exception_file), [task])

            events = list_audit_events(event_type="exception_created", audit_file=audit_file)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["task_id"], task["id"])
            self.assertEqual(events[0]["metadata"]["exception_type"], "csv_parse_failed")

    def test_exception_task_actions_update_status_and_audit(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            exception_file = root / "exception_tasks.json"
            audit_file = root / "audit_events.json"

            retry_task = create_exception_task(
                exception_type="ollama_failed",
                title="Ollama 调用失败",
                detail="connection refused",
                source="loan_review",
                exception_file=exception_file,
                audit_file=audit_file,
            )
            retried = retry_exception_task(
                retry_task["id"],
                actor="风险经理A",
                comment="已重新触发生成报告",
                exception_file=exception_file,
                audit_file=audit_file,
            )
            self.assertEqual(retried["status"], "retried")
            self.assertEqual(retried["retry_count"], 1)
            self.assertEqual(retried["last_action"]["actor"], "风险经理A")

            ignore_task = create_exception_task(
                exception_type="rule_config_error",
                title="规则配置错误",
                detail="missing credit_score",
                source="rules_config",
                exception_file=exception_file,
                audit_file=audit_file,
            )
            ignored = ignore_exception_task(
                ignore_task["id"],
                actor="合规专员A",
                comment="测试数据，不处理",
                exception_file=exception_file,
                audit_file=audit_file,
            )
            self.assertEqual(ignored["status"], "ignored")

            escalate_task = create_exception_task(
                exception_type="material_parse_failed",
                title="材料解析失败",
                detail="unsupported file",
                source="document_upload",
                exception_file=exception_file,
                audit_file=audit_file,
            )
            escalated = escalate_exception_task(
                escalate_task["id"],
                actor="客户经理A",
                comment="转人工接管",
                exception_file=exception_file,
                audit_file=audit_file,
            )
            self.assertEqual(escalated["status"], "escalated")

            self.assertEqual(len(list_exception_tasks(status="open", exception_file=exception_file)), 0)
            self.assertEqual(len(list_exception_tasks(status="retried", exception_file=exception_file)), 1)
            self.assertEqual(len(list_exception_tasks(status="ignored", exception_file=exception_file)), 1)
            self.assertEqual(len(list_exception_tasks(status="escalated", exception_file=exception_file)), 1)
            self.assertEqual(len(list_audit_events(event_type="exception_retried", audit_file=audit_file)), 1)
            self.assertEqual(len(list_audit_events(event_type="exception_ignored", audit_file=audit_file)), 1)
            self.assertEqual(len(list_audit_events(event_type="exception_escalated", audit_file=audit_file)), 1)


if __name__ == "__main__":
    unittest.main()
