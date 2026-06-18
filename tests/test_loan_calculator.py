import unittest

from bank_agent.loan_calculator import analyze_loan, monthly_payment


class LoanCalculatorTests(unittest.TestCase):
    def test_monthly_payment_uses_equal_installment_formula(self):
        payment = monthly_payment(200000, 4.8, 36)

        self.assertAlmostEqual(payment, 5976.24, places=2)

    def test_analyze_loan_returns_repayment_ratios(self):
        result = analyze_loan(
            loan_amount=200000,
            annual_rate_percent=4.8,
            term_months=36,
            monthly_income=18000,
            existing_monthly_debt=2000,
        )

        self.assertAlmostEqual(result["monthly_payment"], 5976.24, places=2)
        self.assertAlmostEqual(result["payment_to_income_ratio"], 0.3320, places=4)
        self.assertAlmostEqual(result["debt_to_income_ratio"], 0.4431, places=4)
        self.assertGreater(result["total_interest"], 0)


if __name__ == "__main__":
    unittest.main()
