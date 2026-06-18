import tempfile
import unittest
from pathlib import Path

from bank_agent.audit_store import append_audit_event
from bank_agent.sensitive_data import (
    mask_bank_card,
    mask_customer_id,
    mask_id_card,
    mask_name,
    mask_phone,
    mask_sensitive_text,
    sanitize_sensitive_data,
)


class SensitiveDataTests(unittest.TestCase):
    def test_masks_common_sensitive_values(self):
        self.assertEqual(mask_phone("13812345678"), "138****5678")
        self.assertEqual(mask_id_card("110101199001011234"), "110***********1234")
        self.assertEqual(mask_bank_card("6222020202020202123"), "6222 **** **** 2123")
        self.assertEqual(mask_customer_id("CUST-10086"), "CUST****086")
        self.assertEqual(mask_name("张三"), "张*")
        self.assertEqual(mask_name("欧阳娜娜"), "欧**娜")

    def test_sanitizes_nested_sensitive_fields(self):
        data = {
            "customer": {
                "name": "张三",
                "phone": "13812345678",
                "id_card": "110101199001011234",
                "bank_card_no": "6222020202020202123",
                "customer_id": "CUST-10086",
            },
            "current_user_id": "risk-manager-a",
        }

        sanitized = sanitize_sensitive_data(data)

        self.assertEqual(sanitized["customer"]["name"], "张*")
        self.assertEqual(sanitized["customer"]["phone"], "138****5678")
        self.assertEqual(sanitized["customer"]["id_card"], "110***********1234")
        self.assertEqual(sanitized["customer"]["bank_card_no"], "6222 **** **** 2123")
        self.assertEqual(sanitized["customer"]["customer_id"], "CUST****086")
        self.assertEqual(sanitized["current_user_id"], "risk-manager-a")

    def test_masks_sensitive_text_and_audit_event_payload(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            event = append_audit_event(
                event_type="sensitive_test",
                title="敏感字段测试",
                detail="客户：张三，手机号 13812345678，身份证 110101199001011234，银行卡 6222020202020202123",
                metadata={
                    "customer_name": "张三",
                    "mobile": "13812345678",
                    "id_card_no": "110101199001011234",
                    "bank_account": "6222020202020202123",
                    "operator_user_id": "risk-manager-a",
                },
                audit_file=Path(temp_dir) / "audit_events.json",
            )

            text = event["detail"]
            self.assertNotIn("张三", text)
            self.assertNotIn("13812345678", text)
            self.assertNotIn("110101199001011234", text)
            self.assertNotIn("6222020202020202123", text)
            self.assertIn("张*", text)
            self.assertIn("138****5678", text)
            self.assertEqual(event["metadata"]["customer_name"], "张*")
            self.assertEqual(event["metadata"]["operator_user_id"], "risk-manager-a")

        self.assertEqual(mask_sensitive_text("电话 13812345678"), "电话 138****5678")


if __name__ == "__main__":
    unittest.main()
