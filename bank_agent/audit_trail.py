from __future__ import annotations

from bank_agent.decision_engine import DOCUMENT_LABELS


def _money(value) -> str:
    return "%.2f 元" % float(value or 0)


def _percent(value) -> str:
    return "%.2f%%" % (float(value or 0) * 100)


def _step(code: str, title: str, detail: str, status: str = "completed") -> dict:
    return {
        "step": code,
        "title": title,
        "detail": detail,
        "status": status,
    }


def _document_labels(codes: list[str]) -> str:
    if not codes:
        return "无"
    return "、".join(DOCUMENT_LABELS.get(code, code) for code in codes)


def _decision_detail(agent_decision: dict) -> str:
    status = agent_decision.get("application_status") or "unknown"
    next_action = agent_decision.get("next_action") or "-"
    requested = agent_decision.get("requested_documents") or []
    if requested:
        labels = "、".join(item.get("label") or item.get("code") for item in requested)
        return "状态 %s，需补充材料：%s；下一步：%s" % (status, labels, next_action)

    review_task = agent_decision.get("review_task")
    if review_task:
        return "状态 %s，已生成 %s 待办；下一步：%s" % (
            status,
            review_task.get("title") or "人工复核",
            next_action,
        )

    return "状态 %s，下一步：%s" % (status, next_action)


def _document_verification_step(document_verification: dict) -> dict:
    items = document_verification.get("items") or []
    failed = [item for item in items if item.get("status") != "passed"]
    detail = "核验 %s 份材料，通过 %s 份，不通过 %s 份" % (
        len(items),
        document_verification.get("passed_count") or 0,
        document_verification.get("failed_count") or 0,
    )
    if failed:
        detail += "；问题：%s" % "；".join(item.get("summary") or item.get("label") or item.get("document_code") or "" for item in failed)
    return _step(
        "verify_uploaded_documents",
        "核验补充材料",
        detail,
        "completed" if document_verification.get("status") == "passed" else "attention",
    )


def _confidence_detail(agent_confidence: dict) -> str:
    if not agent_confidence:
        return "未计算置信度"
    reasons = agent_confidence.get("reasons") or []
    detail = "置信度%s，分数 %s" % (
        agent_confidence.get("level_label") or agent_confidence.get("level") or "-",
        agent_confidence.get("score") if agent_confidence.get("score") is not None else "-",
    )
    if reasons:
        detail += "；原因：%s" % "；".join(reasons)
    return detail


def build_loan_audit_trail(
    payload: dict,
    transactions: list[dict],
    statement_summary: dict,
    loan_metrics: dict,
    credit_summary: dict,
    risk_result: dict,
    agent_confidence: dict,
    agent_decision: dict,
    use_ollama: bool = False,
) -> list[dict]:
    customer = payload.get("customer") or {}
    submitted_documents = payload.get("submitted_documents") or []
    missing_documents = risk_result.get("missing_documents") or []
    triggered_rules = risk_result.get("triggered_rules") or []
    report_method = "Ollama qwen3:1.7b" if use_ollama else "内置模板"
    document_verification = payload.get("document_verification") if isinstance(payload.get("document_verification"), dict) else None

    steps = [
        _step(
            "receive_request",
            "接收贷款初审请求",
            "客户：%s；贷款类型：%s；申请金额：%s"
            % (
                customer.get("name") or "未填写",
                payload.get("loan_type") or "personal",
                _money(loan_metrics.get("loan_amount")),
            ),
        ),
        _step(
            "validate_payload",
            "校验申请数据",
            "贷款要素、征信摘要、流水数据校验通过；已提交材料：%s；缺失材料：%s"
            % (_document_labels(submitted_documents), _document_labels(missing_documents)),
        ),
        _step(
            "parse_statement",
            "解析银行流水",
            "识别 %s 笔交易，覆盖 %s 个月；月均收入 %s，月均结余 %s"
            % (
                len(transactions),
                statement_summary.get("months_count") or 0,
                _money(statement_summary.get("avg_monthly_income")),
                _money(statement_summary.get("avg_monthly_balance")),
            ),
        ),
        _step(
            "calculate_loan_metrics",
            "计算还款能力",
            "预计月供 %s；月供收入比 %s；负债收入比 %s"
            % (
                _money(loan_metrics.get("monthly_payment")),
                _percent(loan_metrics.get("payment_to_income_ratio")),
                _percent(loan_metrics.get("debt_to_income_ratio")),
            ),
        ),
        _step(
            "evaluate_credit_summary",
            "评估征信摘要",
            "征信评分 %.0f；近 24 个月逾期 %s 次；信用卡使用率 %s；司法执行记录：%s"
            % (
                float(credit_summary.get("score") or 0),
                credit_summary.get("overdue_count_24m") or 0,
                _percent(credit_summary.get("credit_card_utilization")),
                "有" if credit_summary.get("has_enforcement_record") else "无",
            ),
        ),
        _step(
            "run_risk_rules",
            "运行风险规则",
            "风险等级 %s；风险总分 %s；触发规则 %s 条"
            % (
                risk_result.get("risk_level") or "未评定",
                risk_result.get("risk_score") if risk_result.get("risk_score") is not None else "未计算",
                len(triggered_rules),
            ),
        ),
        _step(
            "evaluate_confidence",
            "评估 Agent 决策置信度",
            _confidence_detail(agent_confidence),
            "attention" if (agent_confidence or {}).get("low_confidence") else "completed",
        ),
        _step("decide_next_action", "确定 Agent 下一步", _decision_detail(agent_decision)),
        _step("generate_report", "生成报告", "报告输入已锁定，生成方式：%s" % report_method),
    ]
    if document_verification:
        steps.insert(2, _document_verification_step(document_verification))
    return steps
