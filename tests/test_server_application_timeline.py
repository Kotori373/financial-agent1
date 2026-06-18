import json
import os
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

from tests.test_server_session import _json_request, _running_server


@contextmanager
def _timeline_env(root: Path):
    keys = {
        "BANK_AGENT_REPORT_DIR": root / "reports",
        "BANK_AGENT_TASK_FILE": root / "agent_tasks.json",
        "BANK_AGENT_APPLICATION_FILE": root / "applications.json",
        "BANK_AGENT_AUDIT_FILE": root / "audit_events.json",
        "BANK_AGENT_REVIEW_FILE": root / "manual_reviews.json",
        "BANK_AGENT_DOCUMENT_INDEX_FILE": root / "document_uploads.json",
    }
    previous = {key: os.environ.get(key) for key in keys}
    try:
        keys["BANK_AGENT_REPORT_DIR"].mkdir(parents=True, exist_ok=True)
        keys["BANK_AGENT_APPLICATION_FILE"].write_text(
            json.dumps(
                [
                    {
                        "application_id": "application-missing-report",
                        "root_report_id": "loan-review-missing-root",
                        "report_ids": ["loan-review-missing-root"],
                        "customer_name": "历史脏数据客户",
                        "current_report_id": "loan-review-missing-current",
                        "current_status": "approved",
                        "current_status_label": "已通过",
                        "current_risk_level": "低风险",
                        "current_recommendation": "建议进入审批流程",
                        "current_task_id": "",
                        "assigned_reviewer": "客户经理A",
                    }
                ],
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        for key, value in keys.items():
            os.environ[key] = str(value)
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class ServerApplicationTimelineTests(unittest.TestCase):
    def test_application_timeline_returns_empty_timeline_for_stale_application_report_reference(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with _timeline_env(Path(temp_dir)):
                with _running_server() as base_url:
                    status, payload = _json_request(
                        base_url,
                        "/api/applications/application-missing-report/timeline",
                    )

            self.assertEqual(status, 200)
            self.assertEqual(payload["application"]["root_report_id"], "loan-review-missing-root")
            self.assertEqual(payload["application"]["current_report_id"], "loan-review-missing-current")
            self.assertEqual(payload["application"]["current_status"], "approved")
            self.assertEqual(payload["reports"], [])
            self.assertEqual(payload["timeline"], [])


if __name__ == "__main__":
    unittest.main()
