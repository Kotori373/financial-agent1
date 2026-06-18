# Demo data

## Loan review

Use these files in the `银行流水 CSV` field:

- `samples/loan-review-low-risk.csv`: stable income, low risk demo
- `samples/loan-review-medium-risk.csv`: income volatility and debt ratio, medium risk demo
- `samples/loan-review-high-risk.csv`: lower income, frequent repayments, high risk demo

Recommended form values for the screenshot:

```text
客户姓名: 张三
年龄: 23
职业: 个体
贷款类型: 个人消费贷
贷款金额: 250000
贷款期限（月）: 24
年利率（%）: 5.2
月收入: 15000
已有月负债: 2500
征信评分: 720
近 24 个月逾期次数: 0
当前贷款笔数: 1
信用卡使用率（%）: 30
近 3 个月征信查询次数: 1
司法执行记录: 不勾选
已提交材料: 全部勾选
银行流水 CSV: samples/loan-review-medium-risk.csv
```

With the screenshot values, the repayment pressure is high because `250000 / 24 months / 15000 monthly income` creates a high payment-to-income ratio. That case should usually return high risk.

Recommended form values for a medium-risk demo:

```text
客户姓名: 张三
年龄: 23
职业: 个体
贷款类型: 个人消费贷
贷款金额: 100000
贷款期限（月）: 24
年利率（%）: 5.2
月收入: 15000
已有月负债: 2500
征信评分: 680
近 24 个月逾期次数: 1
当前贷款笔数: 5
信用卡使用率（%）: 85
近 3 个月征信查询次数: 6
司法执行记录: 不勾选
已提交材料: 全部勾选
银行流水 CSV: samples/loan-review-medium-risk.csv
```

Credit summary examples:

- `samples/credit-summary-low-risk.json`
- `samples/credit-summary-medium-risk.json`
- `samples/credit-summary-high-risk.json`
- `samples/credit-summary-examples.csv`

## Post-loan monitor

Normal case:

```text
最新流水 CSV: samples/post-loan-normal-statement.csv
还款记录: 点击页面里的“正常示例”
```

Warning case:

```text
最新流水 CSV: samples/post-loan-warning-statement.csv
还款记录: 点击页面里的“逾期示例”
```
