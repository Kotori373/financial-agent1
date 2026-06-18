import unittest
from copy import deepcopy

from bank_agent.rule_config import load_rule_config
from bank_agent.risk_engine import evaluate_loan_review, evaluate_post_loan


GOOD_CREDIT_SUMMARY = {
    "score": 720,
    "overdue_count_24m": 0,
    "active_loan_count": 1,
    "credit_card_utilization": 0.30,
    "inquiry_count_3m": 1,
    "has_enforcement_record": False,
}


class RiskEngineTests(unittest.TestCase):
    def test_loan_review_uses_configured_credit_score_threshold(self):
        rules_config = deepcopy(load_rule_config())
        rules_config["loan_review"]["rules"]["credit_score"]["high_risk_below"] = 750

        result = evaluate_loan_review(
            loan_type="personal",
            loan_metrics={
                "monthly_income": 30000,
                "monthly_payment": 3000,
                "payment_to_income_ratio": 0.10,
                "debt_to_income_ratio": 0.20,
            },
            statement_summary={
                "avg_monthly_income": 30000,
                "avg_monthly_balance": 20000,
                "recent_income_volatility": 0.05,
                "abnormal_transactions_count": 0,
            },
            submitted_documents=[
                "id_card",
                "income_proof",
                "credit_authorization",
                "bank_statement",
                "loan_purpose",
            ],
            credit_summary=GOOD_CREDIT_SUMMARY,
            rules_config=rules_config,
        )

        self.assertEqual(result["risk_level"], "高风险")
        self.assertTrue(any("征信评分低于 750" in item for item in result["triggered_rules"]))

    def test_loan_review_marks_medium_risk_for_high_debt_ratio_and_missing_docs(self):
        loan_metrics = {
            "monthly_income": 18000,
            "monthly_payment": 5974.17,
            "payment_to_income_ratio": 0.3319,
            "debt_to_income_ratio": 0.4430,
        }
        statement_summary = {
            "avg_monthly_income": 17000,
            "avg_monthly_balance": 7333.33,
            "recent_income_volatility": 0.45,
            "abnormal_transactions_count": 1,
        }

        result = evaluate_loan_review(
            loan_type="personal",
            loan_metrics=loan_metrics,
            statement_summary=statement_summary,
            submitted_documents=["id_card", "bank_statement", "loan_purpose"],
            credit_summary=GOOD_CREDIT_SUMMARY,
        )

        self.assertEqual(result["risk_level"], "中风险")
        self.assertEqual(result["recommendation"], "建议人工复核")
        self.assertGreater(result["risk_score"], 0)
        self.assertTrue(result["score_details"])
        self.assertTrue(all("score" in item for item in result["rule_evaluations"]))
        self.assertIn("credit_authorization", result["missing_documents"])
        self.assertTrue(any("收入波动" in item for item in result["triggered_rules"]))

    def test_loan_review_marks_high_risk_when_declared_income_is_low(self):
        result = evaluate_loan_review(
            loan_type="personal",
            loan_metrics={
                "monthly_income": 12000,
                "monthly_payment": 5976.24,
                "payment_to_income_ratio": 0.4980,
                "debt_to_income_ratio": 0.6647,
            },
            statement_summary={
                "avg_monthly_income": 17000,
                "avg_monthly_balance": 12000,
                "recent_income_volatility": 0.10,
                "abnormal_transactions_count": 0,
            },
            submitted_documents=[
                "id_card",
                "income_proof",
                "credit_authorization",
                "bank_statement",
                "loan_purpose",
            ],
            credit_summary=GOOD_CREDIT_SUMMARY,
        )

        self.assertEqual(result["risk_level"], "高风险")
        self.assertTrue(any("负债收入比超过 60%" in item for item in result["triggered_rules"]))
        self.assertTrue(any(item["code"] == "debt_to_income" for item in result["rule_evaluations"]))

    def test_loan_review_flags_declared_income_not_supported_by_statement(self):
        result = evaluate_loan_review(
            loan_type="personal",
            loan_metrics={
                "monthly_income": 38000,
                "monthly_payment": 5976.24,
                "payment_to_income_ratio": 0.1573,
                "debt_to_income_ratio": 0.2099,
            },
            statement_summary={
                "avg_monthly_income": 14666.67,
                "avg_monthly_balance": 7333.33,
                "recent_income_volatility": 0.10,
                "abnormal_transactions_count": 0,
            },
            submitted_documents=[
                "id_card",
                "income_proof",
                "credit_authorization",
                "bank_statement",
                "loan_purpose",
            ],
            credit_summary=GOOD_CREDIT_SUMMARY,
        )

        self.assertEqual(result["risk_level"], "高风险")
        self.assertTrue(any("申报月收入明显高于流水月均收入" in item for item in result["triggered_rules"]))
        income_rule = next(item for item in result["rule_evaluations"] if item["code"] == "income_consistency")
        self.assertEqual(income_rule["status"], "高风险")
        self.assertEqual(income_rule["current_value"], "159.09%")

    def test_loan_review_returns_rule_evaluations_for_passed_rules(self):
        result = evaluate_loan_review(
            loan_type="personal",
            loan_metrics={
                "monthly_income": 30000,
                "monthly_payment": 3000,
                "payment_to_income_ratio": 0.10,
                "debt_to_income_ratio": 0.20,
            },
            statement_summary={
                "avg_monthly_income": 30000,
                "avg_monthly_balance": 20000,
                "recent_income_volatility": 0.05,
                "abnormal_transactions_count": 0,
            },
            submitted_documents=[
                "id_card",
                "income_proof",
                "credit_authorization",
                "bank_statement",
                "loan_purpose",
            ],
            credit_summary=GOOD_CREDIT_SUMMARY,
        )

        self.assertEqual(result["risk_level"], "低风险")
        self.assertGreaterEqual(len(result["rule_evaluations"]), 6)
        self.assertTrue(all("threshold" in item for item in result["rule_evaluations"]))

    def test_loan_review_returns_risk_traceability(self):
        result = evaluate_loan_review(
            loan_type="personal",
            loan_metrics={
                "monthly_income": 38000,
                "monthly_payment": 5976.24,
                "payment_to_income_ratio": 0.1573,
                "debt_to_income_ratio": 0.2099,
            },
            statement_summary={
                "avg_monthly_income": 14666.67,
                "avg_monthly_balance": 7333.33,
                "recent_income_volatility": 0.10,
                "abnormal_transactions_count": 0,
            },
            submitted_documents=["id_card", "bank_statement", "loan_purpose"],
            credit_summary=GOOD_CREDIT_SUMMARY,
        )

        traceability = result["risk_traceability"]
        self.assertEqual(len(traceability), len(result["rule_evaluations"]))
        self.assertTrue(all("rule_snapshot" in item for item in traceability))
        self.assertTrue(all("field_sources" in item for item in traceability))

        by_code = {item["rule_code"]: item for item in traceability}
        self.assertIn("declared_income", by_code)
        self.assertIn("income_consistency", by_code)
        self.assertIn("credit_score", by_code)
        self.assertIn("missing_documents", by_code)

        declared_sources = by_code["declared_income"]["field_sources"]
        self.assertEqual(declared_sources[0]["field"], "loan.monthly_income")
        self.assertEqual(declared_sources[0]["value"], 38000.0)
        self.assertEqual(declared_sources[0]["source"], "form")

        income_source_fields = {item["field"] for item in by_code["income_consistency"]["field_sources"]}
        self.assertIn("loan.monthly_income", income_source_fields)
        self.assertIn("statement.avg_monthly_income", income_source_fields)
        self.assertIn("risk.income_gap_ratio", income_source_fields)
        self.assertTrue(by_code["income_consistency"]["triggered"])

        credit_sources = by_code["credit_score"]["field_sources"]
        self.assertEqual(credit_sources[0]["field"], "credit_summary.score")
        self.assertEqual(credit_sources[0]["source"], "credit")

        document_sources = by_code["missing_documents"]["field_sources"]
        self.assertEqual(document_sources[0]["field"], "submitted_documents")
        self.assertEqual(document_sources[0]["source"], "upload")
        self.assertIn("income_proof", by_code["missing_documents"]["current_value"])

    def test_loan_review_marks_high_risk_when_balance_cannot_cover_payment(self):
        result = evaluate_loan_review(
            loan_type="personal",
            loan_metrics={
                "monthly_income": 16000,
                "monthly_payment": 9000,
                "payment_to_income_ratio": 0.55,
                "debt_to_income_ratio": 0.70,
            },
            statement_summary={
                "avg_monthly_income": 16000,
                "avg_monthly_balance": 3000,
                "recent_income_volatility": 0.10,
                "abnormal_transactions_count": 0,
            },
            submitted_documents=[
                "id_card",
                "income_proof",
                "credit_authorization",
                "bank_statement",
                "loan_purpose",
            ],
            credit_summary=GOOD_CREDIT_SUMMARY,
        )

        self.assertEqual(result["risk_level"], "高风险")
        self.assertEqual(result["recommendation"], "暂缓，需人工复核")

    def test_loan_review_marks_high_risk_for_poor_credit_summary(self):
        bad_credit = dict(GOOD_CREDIT_SUMMARY)
        bad_credit.update(
            {
                "score": 580,
                "overdue_count_24m": 3,
                "has_enforcement_record": True,
            }
        )

        result = evaluate_loan_review(
            loan_type="personal",
            loan_metrics={
                "monthly_income": 30000,
                "monthly_payment": 3000,
                "payment_to_income_ratio": 0.10,
                "debt_to_income_ratio": 0.20,
            },
            statement_summary={
                "avg_monthly_income": 30000,
                "avg_monthly_balance": 20000,
                "recent_income_volatility": 0.05,
                "abnormal_transactions_count": 0,
            },
            submitted_documents=[
                "id_card",
                "income_proof",
                "credit_authorization",
                "bank_statement",
                "loan_purpose",
            ],
            credit_summary=bad_credit,
        )

        self.assertEqual(result["risk_level"], "高风险")
        self.assertTrue(any("征信评分低于 600" in item for item in result["triggered_rules"]))
        self.assertTrue(any("近 24 个月逾期次数达到 3 次及以上" in item for item in result["triggered_rules"]))
        self.assertTrue(any("存在司法执行记录" in item for item in result["triggered_rules"]))

    def test_loan_review_marks_medium_risk_for_credit_pressure(self):
        medium_credit = dict(GOOD_CREDIT_SUMMARY)
        medium_credit.update(
            {
                "active_loan_count": 5,
                "credit_card_utilization": 0.85,
                "inquiry_count_3m": 6,
            }
        )

        result = evaluate_loan_review(
            loan_type="personal",
            loan_metrics={
                "monthly_income": 30000,
                "monthly_payment": 3000,
                "payment_to_income_ratio": 0.10,
                "debt_to_income_ratio": 0.20,
            },
            statement_summary={
                "avg_monthly_income": 30000,
                "avg_monthly_balance": 20000,
                "recent_income_volatility": 0.05,
                "abnormal_transactions_count": 0,
            },
            submitted_documents=[
                "id_card",
                "income_proof",
                "credit_authorization",
                "bank_statement",
                "loan_purpose",
            ],
            credit_summary=medium_credit,
        )

        self.assertEqual(result["risk_level"], "中风险")
        self.assertTrue(any("当前贷款笔数较多" in item for item in result["triggered_rules"]))
        self.assertTrue(any("信用卡使用率超过 80%" in item for item in result["triggered_rules"]))
        self.assertTrue(any("近 3 个月征信查询次数达到 6 次及以上" in item for item in result["triggered_rules"]))

    def test_post_loan_flags_warning_for_short_overdue_and_income_decline(self):
        result = evaluate_post_loan(
            repayment_summary={"max_overdue_days": 5, "overdue_count": 1},
            statement_summary={
                "income_decline_ratio": 0.35,
                "avg_monthly_balance": 5000,
                "lending_related_count": 2,
            },
        )

        self.assertEqual(result["risk_level"], "预警")
        self.assertTrue(any("逾期" in item for item in result["triggered_rules"]))
        self.assertTrue(any("收入下降" in item for item in result["triggered_rules"]))


if __name__ == "__main__":
    unittest.main()
