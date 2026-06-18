import unittest
from copy import deepcopy

from bank_agent.agent import parse_statement_preview, run_loan_review, run_post_loan_monitor, run_rules_sandbox
from bank_agent.rule_config import load_rule_config


LOAN_STATEMENT = """date,description,amount,type
2026-01-05,Salary,18000,income
2026-01-08,Rent,-4500,expense
2026-02-05,Salary,17000,income
2026-02-12,Large transfer,-15000,expense
2026-03-05,Salary,9000,income
2026-03-15,Online loan repayment,-2500,expense
"""


MONITOR_STATEMENT = """date,description,amount,type
2026-01-05,Salary,22000,income
2026-01-18,Loan repayment,-6500,expense
2026-02-05,Salary,21000,income
2026-02-18,Loan repayment,-6500,expense
2026-05-05,Salary,13000,income
2026-05-18,Online loan repayment,-2800,expense
2026-06-05,Salary,12000,income
2026-06-18,Credit card repayment,-3600,expense
"""


GOOD_CREDIT_SUMMARY = {
    "score": 720,
    "overdue_count_24m": 0,
    "active_loan_count": 1,
    "credit_card_utilization": 0.30,
    "inquiry_count_3m": 1,
    "has_enforcement_record": False,
}


COMPLETE_PERSONAL_DOCUMENTS = [
    "id_card",
    "income_proof",
    "credit_authorization",
    "bank_statement",
    "loan_purpose",
]


LOW_RISK_STATEMENT = """date,description,amount,type
2026-01-05,Salary,30000,income
2026-01-10,Living expense,-5000,expense
2026-02-05,Salary,30000,income
2026-02-10,Living expense,-5000,expense
2026-03-05,Salary,30000,income
2026-03-10,Living expense,-5000,expense
"""


SPARSE_LOW_RISK_STATEMENT = """date,description,amount,type
2026-01-05,Salary,30000,income
2026-01-10,Living expense,-5000,expense
"""


class AgentIntegrationTests(unittest.TestCase):
    def test_parse_statement_preview_returns_summary_and_first_rows(self):
        result = parse_statement_preview({"statement_csv": LOAN_STATEMENT})

        self.assertEqual(result["transactions_count"], 6)
        self.assertEqual(len(result["preview"]), 5)
        self.assertEqual(result["preview"][0]["date"], "2026-01-05")
        self.assertEqual(result["summary"]["months_count"], 3)
        self.assertAlmostEqual(result["summary"]["avg_monthly_income"], 14666.67, places=2)

    def test_parse_statement_preview_rejects_empty_statement(self):
        with self.assertRaises(ValueError) as context:
            parse_statement_preview({"statement_csv": "date,description,amount,type\n"})

        self.assertIn("statement", str(context.exception))

    def test_parse_statement_preview_rejects_non_text_statement(self):
        with self.assertRaises(ValueError) as context:
            parse_statement_preview({"statement_csv": {"bad": "value"}})

        self.assertIn("statement_csv must be text", str(context.exception))

    def test_run_loan_review_generates_report_without_ollama(self):
        result = run_loan_review(
            {
                "customer": {"name": "张三"},
                "loan_type": "personal",
                "loan": {
                    "amount": 200000,
                    "annual_rate_percent": 4.8,
                    "term_months": 36,
                    "monthly_income": 18000,
                    "existing_monthly_debt": 2000,
                },
                "submitted_documents": ["id_card", "bank_statement", "loan_purpose"],
                "credit_summary": GOOD_CREDIT_SUMMARY,
                "statement_csv": LOAN_STATEMENT,
            }
        )

        self.assertEqual(result["risk_result"]["risk_level"], "中风险")
        self.assertEqual(result["report_source"], "template")
        self.assertIn("贷款初审报告", result["report"])
        self.assertIn("规则引擎锁定结论", result["report"])
        self.assertIn("locked_conclusion", result)
        self.assertIn("rule_evaluations", result["risk_result"])
        self.assertIn("risk_traceability", result["risk_result"])
        self.assertTrue(result["risk_result"]["risk_traceability"])
        self.assertIn("risk_score", result["risk_result"])
        self.assertIn("score_details", result["risk_result"])
        self.assertIn("agent_confidence", result)
        self.assertEqual(result["agent_confidence"]["level"], "low")
        self.assertTrue(result["agent_confidence"]["low_confidence"])
        self.assertTrue(any("缺少必需材料" in item for item in result["agent_confidence"]["reasons"]))
        self.assertEqual(result["credit_summary"]["score"], 720)
        self.assertIn("征信摘要", result["report"])
        self.assertIn("风险总分", result["report"])
        self.assertIn("audit_trail", result)
        expected_audit_steps = [
            "receive_request",
            "validate_payload",
            "parse_statement",
            "calculate_loan_metrics",
            "evaluate_credit_summary",
            "run_risk_rules",
            "evaluate_confidence",
            "decide_next_action",
            "generate_report",
        ]
        self.assertEqual([item["step"] for item in result["audit_trail"]], expected_audit_steps)
        for item in result["audit_trail"]:
            self.assertTrue(item["title"])
            self.assertTrue(item["detail"])
            self.assertTrue(item["status"])
        decision_audit = next(item for item in result["audit_trail"] if item["step"] == "decide_next_action")
        self.assertIn("waiting_documents", decision_audit["detail"])
        self.assertIn("收入证明", decision_audit["detail"])
        self.assertEqual(result["agent_decision"]["application_status"], "waiting_documents")
        self.assertTrue(result["agent_decision"]["action_required"])
        self.assertIn("income_proof", [item["code"] for item in result["agent_decision"]["requested_documents"]])
        self.assertTrue(any("收入证明" in item for item in result["agent_decision"]["follow_up_questions"]))
        self.assertIn("申请状态", result["report"])
        self.assertIn("Agent 执行轨迹", result["report"])

    def test_run_loan_review_marks_auto_pass_when_materials_complete_and_low_risk(self):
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
                "submitted_documents": [
                    *COMPLETE_PERSONAL_DOCUMENTS,
                ],
                "credit_summary": GOOD_CREDIT_SUMMARY,
                "statement_csv": LOW_RISK_STATEMENT,
            }
        )

        self.assertEqual(result["risk_result"]["risk_level"], "低风险")
        self.assertEqual(result["agent_confidence"]["level"], "high")
        self.assertGreaterEqual(result["agent_confidence"]["score"], 80)
        self.assertFalse(result["agent_confidence"]["low_confidence"])
        self.assertEqual(result["agent_decision"]["application_status"], "auto_pass")
        self.assertFalse(result["agent_decision"]["action_required"])
        self.assertEqual(result["agent_decision"]["requested_documents"], [])
        self.assertIsNone(result["agent_decision"]["review_task"])
        self.assertIn("决策置信度", result["report"])

    def test_run_loan_review_routes_low_confidence_to_manual_review(self):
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
                "submitted_documents": COMPLETE_PERSONAL_DOCUMENTS,
                "credit_summary": GOOD_CREDIT_SUMMARY,
                "statement_csv": SPARSE_LOW_RISK_STATEMENT,
            }
        )

        confidence = result["agent_confidence"]
        self.assertEqual(result["risk_result"]["risk_level"], "低风险")
        self.assertEqual(confidence["level"], "low")
        self.assertLess(confidence["score"], 60)
        self.assertTrue(confidence["low_confidence"])
        self.assertTrue(any("流水交易笔数不足" in item for item in confidence["reasons"]))
        self.assertTrue(any("流水覆盖不足" in item for item in confidence["reasons"]))
        self.assertEqual(result["agent_decision"]["application_status"], "manual_review_required")
        self.assertTrue(result["agent_decision"]["action_required"])
        self.assertIn("置信度低", result["agent_decision"]["next_action"])
        self.assertEqual(result["agent_decision"]["review_task"]["task_type"], "manual_review")
        self.assertTrue(any("Agent 置信度低" in item for item in result["agent_decision"]["review_task"]["reasons"]))

    def test_run_loan_review_creates_manual_review_task_when_risk_is_high(self):
        bad_credit = dict(GOOD_CREDIT_SUMMARY)
        bad_credit["score"] = 580

        result = run_loan_review(
            {
                "customer": {"name": "赵六"},
                "loan_type": "personal",
                "loan": {
                    "amount": 100000,
                    "annual_rate_percent": 4.8,
                    "term_months": 36,
                    "monthly_income": 30000,
                    "existing_monthly_debt": 0,
                },
                "submitted_documents": [
                    "id_card",
                    "income_proof",
                    "credit_authorization",
                    "bank_statement",
                    "loan_purpose",
                ],
                "credit_summary": bad_credit,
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

        self.assertEqual(result["risk_result"]["risk_level"], "高风险")
        self.assertEqual(result["agent_decision"]["application_status"], "manual_review_required")
        self.assertTrue(result["agent_decision"]["action_required"])
        self.assertEqual(result["agent_decision"]["review_task"]["task_type"], "manual_review")
        self.assertEqual(result["agent_decision"]["review_task"]["assignee_role"], "风险经理")
        self.assertEqual(result["agent_decision"]["review_task"]["due_in_business_days"], 2)
        self.assertTrue(result["agent_decision"]["review_task"]["reasons"])

    def test_run_loan_review_rejects_invalid_payload(self):
        with self.assertRaises(ValueError) as context:
            run_loan_review(
                {
                    "loan_type": "personal",
                    "loan": {
                        "amount": 0,
                        "annual_rate_percent": 4.8,
                        "term_months": 36,
                        "monthly_income": 18000,
                    },
                    "credit_summary": GOOD_CREDIT_SUMMARY,
                    "statement_csv": LOAN_STATEMENT,
                }
            )

        self.assertIn("loan.amount", str(context.exception))

    def test_run_loan_review_rejects_empty_statement(self):
        with self.assertRaises(ValueError) as context:
            run_loan_review(
                {
                    "loan_type": "personal",
                    "loan": {
                        "amount": 200000,
                        "annual_rate_percent": 4.8,
                        "term_months": 36,
                        "monthly_income": 18000,
                    },
                    "credit_summary": GOOD_CREDIT_SUMMARY,
                    "statement_csv": "date,description,amount,type\n",
                }
            )

        self.assertIn("statement", str(context.exception))

    def test_run_loan_review_rejects_missing_credit_summary(self):
        with self.assertRaises(ValueError) as context:
            run_loan_review(
                {
                    "loan_type": "personal",
                    "loan": {
                        "amount": 200000,
                        "annual_rate_percent": 4.8,
                        "term_months": 36,
                        "monthly_income": 18000,
                    },
                    "statement_csv": LOAN_STATEMENT,
                }
            )

        self.assertIn("credit_summary", str(context.exception))

    def test_run_rules_sandbox_compares_current_and_temporary_config(self):
        loan_review_payload = {
            "customer": {"name": "张三"},
            "loan_type": "personal",
            "loan": {
                "amount": 100000,
                "annual_rate_percent": 4.8,
                "term_months": 36,
                "monthly_income": 30000,
                "existing_monthly_debt": 0,
            },
            "submitted_documents": [
                "id_card",
                "income_proof",
                "credit_authorization",
                "bank_statement",
                "loan_purpose",
            ],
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
        rules_config = deepcopy(load_rule_config())
        rules_config["loan_review"]["rules"]["credit_score"]["high_risk_below"] = 750

        result = run_rules_sandbox(
            {
                "loan_review_payload": loan_review_payload,
                "rules_config": rules_config,
            }
        )

        self.assertEqual(result["current"]["risk_level"], "低风险")
        self.assertEqual(result["sandbox"]["risk_level"], "高风险")
        self.assertEqual(result["comparison"]["risk_level_change"], "低风险 -> 高风险")
        self.assertTrue(any("征信评分低于 750" in item for item in result["comparison"]["added_triggered_rules"]))
        self.assertNotIn("report_record", result)

    def test_run_rules_sandbox_rejects_missing_payload(self):
        with self.assertRaises(ValueError) as context:
            run_rules_sandbox({"rules_config": load_rule_config()})

        self.assertIn("loan_review_payload", str(context.exception))

    def test_run_post_loan_monitor_generates_warning_report_without_ollama(self):
        result = run_post_loan_monitor(
            {
                "customer": {"name": "李四"},
                "as_of": "2026-06-12",
                "statement_csv": MONITOR_STATEMENT,
                "repayments": [
                    {"due_date": "2026-04-10", "paid_date": "2026-04-10", "amount": 6500},
                    {"due_date": "2026-05-10", "paid_date": "2026-05-15", "amount": 6500},
                    {"due_date": "2026-06-10", "paid_date": "", "amount": 6500, "status": "overdue"},
                ],
            }
        )

        self.assertEqual(result["risk_result"]["risk_level"], "预警")
        self.assertEqual(result["report_source"], "template")
        self.assertIn("贷后风险监控报告", result["report"])

    def test_run_post_loan_monitor_rejects_empty_repayments(self):
        with self.assertRaises(ValueError) as context:
            run_post_loan_monitor(
                {
                    "customer": {"name": "李四"},
                    "as_of": "2026-06-12",
                    "statement_csv": MONITOR_STATEMENT,
                    "repayments": [],
                }
            )

        self.assertIn("repayments", str(context.exception))


if __name__ == "__main__":
    unittest.main()
