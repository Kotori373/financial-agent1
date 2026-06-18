import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from bank_agent.permission_matrix import load_permission_matrix
from bank_agent.permission_matrix_version_store import (
    create_permission_matrix_version,
    ensure_permission_matrix_version_for_config,
    get_permission_matrix_version,
    list_permission_matrix_versions,
    summarize_permission_matrix_version,
)


class PermissionMatrixVersionStoreTests(unittest.TestCase):
    def test_create_list_and_get_permission_matrix_version(self):
        config = deepcopy(load_permission_matrix())

        with tempfile.TemporaryDirectory() as temp_dir:
            version_file = Path(temp_dir) / "permission_matrix_versions.json"
            first = create_permission_matrix_version(
                config,
                operator="security-admin",
                summary="initial matrix",
                version_file=version_file,
                created_at="2026-06-17T10:00:00",
            )
            changed = deepcopy(config)
            changed["roles"]["risk_reviewer"]["actions"].remove("remind_task")
            second = create_permission_matrix_version(
                changed,
                operator="security-admin",
                summary="remove risk reminder",
                version_file=version_file,
                created_at="2026-06-17T10:05:00",
            )

            self.assertEqual(first["id"], "permission-matrix-version-000001")
            self.assertEqual(second["id"], "permission-matrix-version-000002")
            self.assertEqual(second["version_number"], 2)
            self.assertEqual(second["operator"], "security-admin")
            self.assertTrue(
                any(change["path"] == "roles.risk_reviewer.actions" for change in second["change_summary"])
            )

            versions = list_permission_matrix_versions(version_file=version_file)
            self.assertEqual(
                [item["id"] for item in versions],
                ["permission-matrix-version-000002", "permission-matrix-version-000001"],
            )
            self.assertNotIn("config_snapshot", versions[0])
            self.assertEqual(
                get_permission_matrix_version("permission-matrix-version-000002", version_file=version_file)["summary"],
                "remove risk reminder",
            )

    def test_ensure_permission_matrix_version_reuses_latest_matching_snapshot(self):
        config = deepcopy(load_permission_matrix())

        with tempfile.TemporaryDirectory() as temp_dir:
            version_file = Path(temp_dir) / "permission_matrix_versions.json"
            first = ensure_permission_matrix_version_for_config(
                config,
                operator="system",
                summary="baseline",
                version_file=version_file,
                created_at="2026-06-17T10:00:00",
            )
            second = ensure_permission_matrix_version_for_config(
                config,
                operator="system",
                summary="baseline",
                version_file=version_file,
                created_at="2026-06-17T10:05:00",
            )

            self.assertEqual(first["id"], second["id"])
            self.assertEqual(len(list_permission_matrix_versions(version_file=version_file)), 1)

            changed = deepcopy(config)
            changed["roles"]["branch_manager"]["can_view_all_tasks"] = True
            third = ensure_permission_matrix_version_for_config(
                changed,
                operator="system",
                summary="manual sync",
                version_file=version_file,
                created_at="2026-06-17T10:10:00",
            )

            self.assertEqual(third["id"], "permission-matrix-version-000002")
            self.assertEqual(len(list_permission_matrix_versions(version_file=version_file)), 2)

    def test_summarize_permission_matrix_version_omits_config_snapshot(self):
        config = deepcopy(load_permission_matrix())

        with tempfile.TemporaryDirectory() as temp_dir:
            version = create_permission_matrix_version(
                config,
                version_file=Path(temp_dir) / "permission_matrix_versions.json",
            )
            summary = summarize_permission_matrix_version(version)

            self.assertEqual(summary["id"], version["id"])
            self.assertEqual(summary["version_number"], 1)
            self.assertNotIn("config_snapshot", summary)


if __name__ == "__main__":
    unittest.main()
