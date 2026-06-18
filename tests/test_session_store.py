import tempfile
import unittest
from pathlib import Path

from bank_agent.session_store import create_session, get_session_user


class SessionStoreTests(unittest.TestCase):
    def test_create_session_returns_token_and_user(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            session_file = Path(temp_dir) / "sessions.json"

            session = create_session("risk-manager-a", session_file=session_file)
            user = get_session_user(session["session_token"], session_file=session_file)

            self.assertTrue(session["session_token"].startswith("session-"))
            self.assertEqual(session["user"]["id"], "risk-manager-a")
            self.assertEqual(user["role"], "risk_reviewer")

    def test_get_session_user_rejects_missing_or_invalid_token(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            session_file = Path(temp_dir) / "sessions.json"

            with self.assertRaises(PermissionError):
                get_session_user("", session_file=session_file)
            with self.assertRaises(PermissionError):
                get_session_user("missing-token", session_file=session_file)


if __name__ == "__main__":
    unittest.main()
