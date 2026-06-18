import unittest

from bank_agent.statement_analyzer import analyze_transactions, parse_csv_transactions


CSV_TEXT = """date,description,amount,type
2026-01-05,Salary,18000,income
2026-01-08,Rent,-4500,expense
2026-02-05,Salary,17000,income
2026-02-12,Large transfer,-15000,expense
2026-03-05,Salary,9000,income
2026-03-15,Online loan repayment,-2500,expense
"""

SPACE_TEXT = """date description amount type
2026/1/5 Salary 18500 income
2026/1/8 Rent -4200 expense
2026/1/12 Utilities -620 expense
2026/1/18 Daily consumption -2600 expense
2026/2/5 Salary 18800 income
2026/2/8 Rent -4200 expense
"""


class StatementAnalyzerTests(unittest.TestCase):
    def test_parse_csv_transactions(self):
        records = parse_csv_transactions(CSV_TEXT)

        self.assertEqual(len(records), 6)
        self.assertEqual(records[0]["date"], "2026-01-05")
        self.assertEqual(records[0]["amount"], 18000.0)

    def test_parse_space_separated_transactions_from_pasted_table(self):
        records = parse_csv_transactions(SPACE_TEXT)

        self.assertEqual(len(records), 6)
        self.assertEqual(records[0]["date"], "2026-01-05")
        self.assertEqual(records[3]["description"], "Daily consumption")
        self.assertEqual(records[3]["amount"], -2600.0)
        self.assertEqual(records[3]["type"], "expense")

    def test_analyze_transactions_summarizes_income_and_risk_signals(self):
        records = parse_csv_transactions(CSV_TEXT)
        summary = analyze_transactions(records)

        self.assertEqual(summary["transactions_count"], 6)
        self.assertEqual(summary["months_count"], 3)
        self.assertAlmostEqual(summary["avg_monthly_income"], 14666.67, places=2)
        self.assertAlmostEqual(summary["avg_monthly_expense"], 7333.33, places=2)
        self.assertAlmostEqual(summary["avg_monthly_balance"], 7333.33, places=2)
        self.assertGreater(summary["recent_income_volatility"], 0.4)
        self.assertEqual(summary["abnormal_transactions_count"], 1)
        self.assertEqual(summary["lending_related_count"], 1)


if __name__ == "__main__":
    unittest.main()
