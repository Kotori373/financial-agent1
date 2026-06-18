import unittest

from bank_agent.repayment_analyzer import analyze_repayments


class RepaymentAnalyzerTests(unittest.TestCase):
    def test_analyze_repayments_calculates_overdue_days(self):
        summary = analyze_repayments(
            [
                {
                    "due_date": "2026-01-10",
                    "paid_date": "2026-01-10",
                    "amount": 6000,
                },
                {
                    "due_date": "2026-02-10",
                    "paid_date": "2026-02-15",
                    "amount": 6000,
                },
            ]
        )

        self.assertEqual(summary["max_overdue_days"], 5)
        self.assertEqual(summary["overdue_count"], 1)
        self.assertEqual(summary["total_due_amount"], 12000)


if __name__ == "__main__":
    unittest.main()
