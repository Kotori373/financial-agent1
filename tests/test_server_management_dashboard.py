import os
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

from tests.test_server_session import _json_request, _running_server


@contextmanager
def _management_dashboard_env(root: Path):
    keys = {
        "BANK_AGENT_REPORT_DIR": root / "reports",
        "BANK_AGENT_TASK_FILE": root / "agent_tasks.json",
        "BANK_AGENT_APPLICATION_FILE": root / "applications.json",
        "BANK_AGENT_AUDIT_FILE": root / "audit_events.json",
        "BANK_AGENT_REVIEW_FILE": root / "manual_reviews.json",
    }
    previous = {key: os.environ.get(key) for key in keys}
    try:
        keys["BANK_AGENT_REPORT_DIR"].mkdir(parents=True, exist_ok=True)
        for key, value in keys.items():
            os.environ[key] = str(value)
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class ServerManagementDashboardTests(unittest.TestCase):
    def test_management_dashboard_endpoint_returns_operating_metrics(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with _management_dashboard_env(Path(temp_dir)):
                with _running_server() as base_url:
                    status, payload = _json_request(base_url, "/api/management-dashboard")

        self.assertEqual(status, 200)
        self.assertIn("metrics", payload)
        self.assertIn("role_backlog", payload)
        self.assertIn("application_trend_7d", payload)
        self.assertIn("sla_overdue_ranking", payload)
        self.assertEqual(payload["metrics"]["today_new_applications"], 0)


if __name__ == "__main__":
    unittest.main()
