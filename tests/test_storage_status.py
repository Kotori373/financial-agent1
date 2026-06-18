import json
import os
import tempfile
import threading
import unittest
import urllib.request
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path

from bank_agent.audit_store import append_audit_event
from bank_agent.server import BankAgentHandler


@contextmanager
def _temporary_storage_env(root: Path):
    keys = {
        "BANK_AGENT_DB_FILE": root / "agent1.sqlite3",
        "BANK_AGENT_APPLICATION_FILE": None,
        "BANK_AGENT_AUDIT_FILE": None,
        "BANK_AGENT_NOTIFICATION_FILE": None,
        "BANK_AGENT_SESSION_FILE": None,
        "BANK_AGENT_TASK_FILE": None,
        "BANK_AGENT_REPORT_DIR": None,
        "BANK_AGENT_REVIEW_FILE": None,
        "BANK_AGENT_DOCUMENT_INDEX_FILE": None,
        "BANK_AGENT_EXCEPTION_FILE": None,
    }
    previous = {key: os.environ.get(key) for key in keys}
    try:
        for key, value in keys.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = str(value)
        yield keys
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


@contextmanager
def _running_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), BankAgentHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield "http://127.0.0.1:%s" % server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _get_json(base_url, path):
    request = urllib.request.Request(base_url + path, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=5) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


class StorageStatusTests(unittest.TestCase):
    def test_storage_status_api_reports_sqlite_tables(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with _temporary_storage_env(root) as paths:
                append_audit_event(
                    event_type="report_created",
                    title="report",
                    report_id="loan-review-storage-status",
                    event_key="report:loan-review-storage-status",
                )

                with _running_server() as base_url:
                    status, payload = _get_json(base_url, "/api/storage/status")

                self.assertEqual(status, 200)
                storage = payload["storage"]
                self.assertEqual(storage["mode"], "sqlite")
                self.assertEqual(storage["database_path"], str(paths["BANK_AGENT_DB_FILE"]))
                self.assertGreaterEqual(storage["record_counts"]["audit_events"], 1)
                self.assertIn("agent_tasks", storage["record_counts"])
                self.assertTrue(any(table["name"] == "reports" for table in storage["tables"]))


if __name__ == "__main__":
    unittest.main()
