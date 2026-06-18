const loanStatementCsv = `date,description,amount,type
2026-01-05,Salary,18000,income
2026-01-08,Rent,-4500,expense
2026-02-05,Salary,17000,income
2026-02-12,Large transfer,-15000,expense
2026-03-05,Salary,9000,income
2026-03-15,Online loan repayment,-2500,expense`;

const monitorStatementCsv = `date,description,amount,type
2026-01-05,Salary,22000,income
2026-01-18,Loan repayment,-6500,expense
2026-02-05,Salary,21000,income
2026-02-18,Loan repayment,-6500,expense
2026-05-05,Salary,13000,income
2026-05-18,Online loan repayment,-2800,expense
2026-06-05,Salary,12000,income
2026-06-18,Credit card repayment,-3600,expense`;

const warningMonitorRepayments = [
  { due_date: "2026-04-10", paid_date: "2026-04-10", amount: 6500 },
  { due_date: "2026-05-10", paid_date: "2026-05-15", amount: 6500 },
  { due_date: "2026-06-10", paid_date: "", amount: 6500, status: "overdue" }
];

const normalMonitorRepayments = [
  { due_date: "2026-04-10", paid_date: "2026-04-10", amount: 6200 },
  { due_date: "2026-05-10", paid_date: "2026-05-10", amount: 6200 },
  { due_date: "2026-06-10", paid_date: "2026-06-10", amount: 6200 }
];

const loanSample = {
  customerName: "张三",
  age: 35,
  occupation: "个体经营者",
  loanType: "personal",
  loanAmount: 200000,
  termMonths: 36,
  annualRate: 4.8,
  monthlyIncome: 18000,
  existingDebt: 2000,
  creditScore: 720,
  overdueCount24m: 0,
  activeLoanCount: 1,
  creditCardUtilization: 30,
  inquiryCount3m: 1,
  hasEnforcementRecord: false,
  statementCsv: loanStatementCsv,
  docs: ["id_card", "bank_statement", "loan_purpose"]
};

const documentOptions = [
  ["id_card", "身份证明"],
  ["income_proof", "收入证明"],
  ["credit_authorization", "征信授权"],
  ["bank_statement", "银行流水"],
  ["loan_purpose", "贷款用途证明"],
  ["business_license", "营业执照"],
  ["legal_person_id", "法定代表人身份证明"],
  ["tax_record", "纳税记录"]
];

const manualReviewRoleOptions = [
  ["customer_manager", "客户经理"],
  ["risk_reviewer", "风险经理"],
  ["branch_manager", "分行主管"],
  ["compliance_reviewer", "合规复核"]
];

const structuredReviewFields = [
  {
    code: "income_authenticity",
    label: "收入真实性",
    options: [
      ["passed", "通过"],
      ["concern", "存疑"],
      ["failed", "不通过"]
    ]
  },
  {
    code: "credit_consistency",
    label: "征信一致性",
    options: [
      ["passed", "通过"],
      ["concern", "存疑"],
      ["failed", "不通过"]
    ]
  },
  {
    code: "document_completeness",
    label: "材料完整性",
    options: [
      ["complete", "完整"],
      ["needs_supplement", "需补充"],
      ["incomplete", "不完整"]
    ]
  },
  {
    code: "loan_purpose_reasonableness",
    label: "贷款用途合理性",
    options: [
      ["reasonable", "合理"],
      ["concern", "存疑"],
      ["unreasonable", "不合理"]
    ]
  }
];

const monitorSample = {
  customerName: "李四",
  customerId: "CUST-10086",
  asOf: "2026-06-12",
  statementCsv: monitorStatementCsv
};

let selectedReport = null;
let currentRulesConfig = null;
let currentRuleVersions = [];
let currentRuleChangeRequests = [];
let currentApprovalPolicy = null;
let currentApprovalPolicyVersions = [];
let currentPermissionMatrix = null;
let currentPermissionMatrixVersions = [];
let currentRoleResponsibilities = [];
let currentUsers = [];
let currentReviewUser = null;
const currentUserStorageKey = "bankAgentCurrentUserId";
const sessionTokenStorageKey = "bankAgentSessionToken";
let currentSessionToken = localStorage.getItem(sessionTokenStorageKey) || "";
const agentTaskScopeStorageKey = "bankAgentTaskScope";
let agentTaskScope = localStorage.getItem(agentTaskScopeStorageKey) === "all" ? "all" : "mine";

const sensitiveNameKeys = new Set(["name", "customer_name", "legal_person_name"]);
const sensitivePhoneKeys = new Set(["phone", "mobile", "mobile_phone", "phone_number", "tel", "telephone"]);
const sensitiveIdKeys = new Set(["id_card", "id_card_no", "identity_no", "identity_number", "legal_person_id"]);
const sensitiveBankCardKeys = new Set(["bank_card", "bank_card_no", "bank_account", "account_number", "card_number"]);
const sensitiveCustomerIdKeys = new Set(["customer_id", "customer_no", "customer_number", "client_id", "client_no"]);

function maskName(value) {
  const text = String(value || "").trim();
  if (!text) return "";
  if (text.length === 1) return "*";
  if (text.length === 2) return `${text[0]}*`;
  return `${text[0]}${"*".repeat(text.length - 2)}${text[text.length - 1]}`;
}

function maskPhone(value) {
  return String(value || "").replace(/(^|[^\d])(1[3-9]\d)\d{4}(\d{4})(?!\d)/g, "$1$2****$3");
}

function maskIdCard(value) {
  return String(value || "").replace(/(^|[^\d])(\d{3})\d{11}(\d{3}[\dXx])(?!\d)/g, "$1$2***********$3");
}

function maskBankCard(value) {
  const text = String(value || "");
  const digits = text.replace(/\D/g, "");
  if (digits.length < 12) return text;
  return `${digits.slice(0, 4)} **** **** ${digits.slice(-4)}`;
}

function maskCustomerId(value) {
  const text = String(value || "");
  if (text.length <= 4) return "*".repeat(text.length);
  if (text.length <= 8) return `${text.slice(0, 1)}****${text.slice(-1)}`;
  return `${text.slice(0, 4)}****${text.slice(-3)}`;
}

function maskSensitiveText(value) {
  return String(value || "")
    .replace(/(^|[^\d])(1[3-9]\d)\d{4}(\d{4})(?!\d)/g, "$1$2****$3")
    .replace(/(^|[^\d])(\d{3})\d{11}(\d{3}[\dXx])(?!\d)/g, "$1$2***********$3")
    .replace(/(^|[^\d])(\d{4})\d{8,12}(\d{4})(?!\d)/g, "$1$2 **** **** $3")
    .replace(/(客户(?:姓名)?[:：])([A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff·]{1,20})/g, (_, label, name) => `${label}${maskName(name)}`);
}

function maskSensitiveValue(value, key = "") {
  if (value == null) return value;
  const normalized = String(key || "").trim().toLowerCase();
  if (sensitiveNameKeys.has(normalized)) return maskName(value);
  if (sensitivePhoneKeys.has(normalized)) return maskPhone(value);
  if (sensitiveIdKeys.has(normalized)) return maskIdCard(value);
  if (sensitiveBankCardKeys.has(normalized)) return maskBankCard(value);
  if (sensitiveCustomerIdKeys.has(normalized)) return maskCustomerId(value);
  if (normalized === "客户" || normalized === "客户姓名") return maskName(value);
  if (normalized === "客户编号") return maskCustomerId(value);
  return typeof value === "string" ? maskSensitiveText(value) : value;
}

function maskSensitiveObject(value, key = "") {
  if (Array.isArray(value)) return value.map((item) => maskSensitiveObject(item));
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.entries(value).map(([itemKey, itemValue]) => [itemKey, maskSensitiveObject(itemValue, itemKey)]));
  }
  return maskSensitiveValue(value, key);
}

const rulesConfigFields = [
  { path: ["loan_review", "score_cap"], rule: "总分", label: "风险总分上限", format: "integer" },
  { path: ["loan_review", "rules", "payment_to_income", "medium_min"], rule: "月供收入比", label: "中风险起点（%）", format: "percent" },
  { path: ["loan_review", "rules", "payment_to_income", "high_above"], rule: "月供收入比", label: "高风险超过（%）", format: "percent" },
  { path: ["loan_review", "rules", "payment_to_income", "medium_score"], rule: "月供收入比", label: "中风险分值", format: "integer" },
  { path: ["loan_review", "rules", "payment_to_income", "high_score"], rule: "月供收入比", label: "高风险分值", format: "integer" },
  { path: ["loan_review", "rules", "debt_to_income", "medium_min"], rule: "负债收入比", label: "中风险起点（%）", format: "percent" },
  { path: ["loan_review", "rules", "debt_to_income", "high_above"], rule: "负债收入比", label: "高风险超过（%）", format: "percent" },
  { path: ["loan_review", "rules", "debt_to_income", "medium_score"], rule: "负债收入比", label: "中风险分值", format: "integer" },
  { path: ["loan_review", "rules", "debt_to_income", "high_score"], rule: "负债收入比", label: "高风险分值", format: "integer" },
  { path: ["loan_review", "rules", "income_consistency", "medium_above"], rule: "收入一致性", label: "中风险超过（%）", format: "percent" },
  { path: ["loan_review", "rules", "income_consistency", "high_above"], rule: "收入一致性", label: "高风险超过（%）", format: "percent" },
  { path: ["loan_review", "rules", "income_consistency", "medium_score"], rule: "收入一致性", label: "中风险分值", format: "integer" },
  { path: ["loan_review", "rules", "income_consistency", "high_score"], rule: "收入一致性", label: "高风险分值", format: "integer" },
  { path: ["loan_review", "rules", "income_volatility", "medium_above"], rule: "收入波动", label: "中风险超过（%）", format: "percent" },
  { path: ["loan_review", "rules", "income_volatility", "medium_score"], rule: "收入波动", label: "中风险分值", format: "integer" },
  { path: ["loan_review", "rules", "abnormal_transactions", "medium_min"], rule: "大额异常交易", label: "中风险起点（笔）", format: "integer" },
  { path: ["loan_review", "rules", "abnormal_transactions", "medium_score"], rule: "大额异常交易", label: "中风险分值", format: "integer" },
  { path: ["loan_review", "rules", "credit_score", "high_risk_below"], rule: "征信评分", label: "高风险低于", format: "integer" },
  { path: ["loan_review", "rules", "credit_score", "high_score"], rule: "征信评分", label: "高风险分值", format: "integer" },
  { path: ["loan_review", "rules", "credit_overdue_24m", "high_risk_min"], rule: "近 24 个月逾期", label: "高风险起点（次）", format: "integer" },
  { path: ["loan_review", "rules", "credit_overdue_24m", "high_score"], rule: "近 24 个月逾期", label: "高风险分值", format: "integer" },
  { path: ["loan_review", "rules", "active_loan_count", "medium_min"], rule: "当前贷款笔数", label: "中风险起点（笔）", format: "integer" },
  { path: ["loan_review", "rules", "active_loan_count", "medium_score"], rule: "当前贷款笔数", label: "中风险分值", format: "integer" },
  { path: ["loan_review", "rules", "credit_card_utilization", "medium_above"], rule: "信用卡使用率", label: "中风险超过（%）", format: "percent" },
  { path: ["loan_review", "rules", "credit_card_utilization", "medium_score"], rule: "信用卡使用率", label: "中风险分值", format: "integer" },
  { path: ["loan_review", "rules", "credit_inquiry_3m", "medium_min"], rule: "近 3 个月查询", label: "中风险起点（次）", format: "integer" },
  { path: ["loan_review", "rules", "credit_inquiry_3m", "medium_score"], rule: "近 3 个月查询", label: "中风险分值", format: "integer" },
  { path: ["loan_review", "rules", "enforcement_record", "high_score"], rule: "司法执行记录", label: "高风险分值", format: "integer" },
  { path: ["loan_review", "rules", "missing_documents", "medium_score"], rule: "材料完整性", label: "中风险分值", format: "integer" }
];

const approvalPolicyFields = [
  { path: ["approval_flow", "risk_reviewer_score_min"], label: "风险经理复核风险分阈值", format: "integer" },
  { path: ["approval_flow", "branch_manager_loan_amount_min"], label: "分行主管审批金额阈值", format: "number" },
  { path: ["approval_flow", "compliance_score_min"], label: "合规复核风险分阈值", format: "integer" }
];

function getCheckedValues(form, name) {
  return Array.from(form.querySelectorAll(`input[name="${name}"]:checked`)).map((item) => item.value);
}

function fillForm(form, sample) {
  Object.entries(sample).forEach(([key, value]) => {
    if (Array.isArray(value)) {
      form.querySelectorAll(`input[name="${key}"]`).forEach((item) => {
        item.checked = value.includes(item.value);
      });
      return;
    }

    const field = form.elements[key];
    if (!field) return;
    if (field.type === "checkbox") {
      field.checked = Boolean(value);
    } else {
      field.value = value;
    }
  });
}

function deepClone(value) {
  return JSON.parse(JSON.stringify(value));
}

function getPathValue(source, path) {
  return path.reduce((target, key) => target && target[key], source);
}

function setPathValue(target, path, value) {
  let node = target;
  path.slice(0, -1).forEach((key) => {
    if (!node[key]) node[key] = {};
    node = node[key];
  });
  node[path[path.length - 1]] = value;
}

function buildLoanPayload(form) {
  return {
    use_ollama: Boolean(form.elements.useOllama.checked),
    loan_type: form.elements.loanType.value,
    customer: {
      name: form.elements.customerName.value.trim(),
      age: Number(form.elements.age.value || 0),
      occupation: form.elements.occupation.value.trim()
    },
    loan: {
      amount: Number(form.elements.loanAmount.value),
      annual_rate_percent: Number(form.elements.annualRate.value),
      term_months: Number(form.elements.termMonths.value),
      monthly_income: Number(form.elements.monthlyIncome.value),
      existing_monthly_debt: Number(form.elements.existingDebt.value || 0)
    },
    credit_summary: {
      score: Number(form.elements.creditScore.value),
      overdue_count_24m: Number(form.elements.overdueCount24m.value),
      active_loan_count: Number(form.elements.activeLoanCount.value),
      credit_card_utilization: Number(form.elements.creditCardUtilization.value) / 100,
      inquiry_count_3m: Number(form.elements.inquiryCount3m.value),
      has_enforcement_record: Boolean(form.elements.hasEnforcementRecord.checked)
    },
    submitted_documents: getCheckedValues(form, "docs"),
    statement_csv: form.elements.statementCsv.value
  };
}

function createRepaymentInput(type, className, value, attributes = {}) {
  const input = document.createElement("input");
  input.type = type;
  input.className = className;
  input.value = value == null ? "" : String(value);
  Object.entries(attributes).forEach(([name, itemValue]) => {
    input.setAttribute(name, itemValue);
  });
  return input;
}

function addRepaymentRow(record = {}) {
  const body = document.getElementById("repayment-table-body");
  const row = document.createElement("tr");

  const dueDateCell = document.createElement("td");
  dueDateCell.appendChild(createRepaymentInput("date", "repayment-due-date", record.due_date, { required: "required" }));
  row.appendChild(dueDateCell);

  const paidDateCell = document.createElement("td");
  paidDateCell.appendChild(createRepaymentInput("date", "repayment-paid-date", record.paid_date));
  row.appendChild(paidDateCell);

  const amountCell = document.createElement("td");
  amountCell.appendChild(createRepaymentInput("number", "repayment-amount", record.amount, {
    min: "0.01",
    step: "0.01",
    required: "required"
  }));
  row.appendChild(amountCell);

  const statusCell = document.createElement("td");
  const status = document.createElement("select");
  status.className = "repayment-status";
  [
    ["normal", "正常"],
    ["overdue", "逾期"]
  ].forEach(([value, label]) => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    status.appendChild(option);
  });
  status.value = record.status === "overdue" ? "overdue" : "normal";
  statusCell.appendChild(status);
  row.appendChild(statusCell);

  const actionCell = document.createElement("td");
  const removeButton = document.createElement("button");
  removeButton.type = "button";
  removeButton.className = "secondary compact";
  removeButton.textContent = "删除";
  removeButton.addEventListener("click", () => {
    row.remove();
    if (!body.children.length) addRepaymentRow();
  });
  actionCell.appendChild(removeButton);
  row.appendChild(actionCell);

  body.appendChild(row);
}

function renderRepaymentRows(rows) {
  const body = document.getElementById("repayment-table-body");
  body.replaceChildren();
  (rows && rows.length ? rows : [{}]).forEach((record) => addRepaymentRow(record));
}

function buildRepaymentsFromTable() {
  const rows = Array.from(document.querySelectorAll("#repayment-table-body tr"));
  const repayments = rows.map((row, index) => {
    const dueDate = row.querySelector(".repayment-due-date").value;
    const paidDate = row.querySelector(".repayment-paid-date").value;
    const amount = Number(row.querySelector(".repayment-amount").value);
    const status = row.querySelector(".repayment-status").value;

    if (!dueDate) {
      throw new Error(`第 ${index + 1} 期还款记录缺少应还日期`);
    }
    if (!Number.isFinite(amount) || amount <= 0) {
      throw new Error(`第 ${index + 1} 期还款金额必须大于 0`);
    }

    const record = {
      due_date: dueDate,
      paid_date: paidDate,
      amount
    };
    if (status === "overdue") record.status = "overdue";
    return record;
  });

  if (!repayments.length) {
    throw new Error("请至少填写一条还款记录");
  }

  return repayments;
}

function fillNormalRepayments() {
  renderRepaymentRows(normalMonitorRepayments);
}

function fillWarningRepayments() {
  renderRepaymentRows(warningMonitorRepayments);
}

function buildMonitorPayload(form) {
  const repayments = buildRepaymentsFromTable();

  return {
    use_ollama: Boolean(form.elements.useOllama.checked),
    as_of: form.elements.asOf.value,
    customer: {
      name: form.elements.customerName.value.trim(),
      customer_id: form.elements.customerId.value.trim()
    },
    statement_csv: form.elements.statementCsv.value,
    repayments
  };
}

function normalizeResult(payload) {
  const risk = payload.risk_result || {};
  const statement = payload.statement_summary || {};
  const loan = payload.loan_metrics || {};
  return {
    riskLevel: String(risk.risk_level || payload.risk_level || "未知"),
    riskScore: risk.risk_score,
    agentDecision: payload.agent_decision || {},
    agentConfidence: payload.agent_confidence || risk.agent_confidence || {},
    auditTrail: Array.isArray(payload.audit_trail) ? payload.audit_trail : [],
    scoreDetails: Array.isArray(risk.score_details) ? risk.score_details : [],
    triggeredRules: Array.isArray(risk.triggered_rules) ? risk.triggered_rules : [],
    reportText: String(payload.report || JSON.stringify(payload, null, 2)),
    statementSummary: statement,
    loanMetrics: loan,
    incomeCheck: risk.income_check || {},
    documentVerification: payload.document_verification || {},
    ruleEvaluations: Array.isArray(risk.rule_evaluations) ? risk.rule_evaluations : [],
    riskTraceability: Array.isArray(risk.risk_traceability) ? risk.risk_traceability : [],
    ruleVersion: payload.rule_version || {}
  };
}

function formatMoney(value) {
  return Number(value || 0).toLocaleString("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2
  });
}

function formatPercent(value) {
  return `${(Number(value || 0) * 100).toFixed(2)}%`;
}

function formatRiskScore(value) {
  return value === undefined || value === null ? "未计算" : `${Number(value)} 分`;
}

function formatStatementSummary(summary) {
  return [
    `流水解析：${summary.transactions_count || 0} 笔`,
    `${summary.months_count || 0} 个月`,
    `月均收入 ${formatMoney(summary.avg_monthly_income)} 元`,
    `月均支出 ${formatMoney(summary.avg_monthly_expense)} 元`,
    `月均结余 ${formatMoney(summary.avg_monthly_balance)} 元`
  ].join("；");
}

function formatLoanMetrics(metrics, incomeCheck) {
  if (!metrics || Object.keys(metrics).length === 0) {
    return "还款测算：无";
  }

  return [
    `还款测算：月供 ${formatMoney(metrics.monthly_payment)} 元`,
    `申报月收入 ${formatMoney(incomeCheck.declared_monthly_income || metrics.monthly_income)} 元`,
    `流水月均收入 ${formatMoney(incomeCheck.statement_avg_monthly_income)} 元`,
    `月供收入比 ${formatPercent(metrics.payment_to_income_ratio)}`,
    `负债收入比 ${formatPercent(metrics.debt_to_income_ratio)}`
  ].join("；");
}

function riskClass(riskLevel) {
  const text = String(riskLevel || "").toLowerCase();
  if (text.includes("高") || text.includes("危") || text.includes("high")) return "high";
  if (text.includes("中") || text.includes("预警") || text.includes("关注") || text.includes("medium")) return "medium";
  if (text.includes("低") || text.includes("正常") || text.includes("low")) return "low";
  return "medium";
}

function appendText(parent, tag, text, className = "") {
  const node = document.createElement(tag);
  if (className) node.className = className;
  node.textContent = maskSensitiveText(text || "");
  parent.appendChild(node);
  return node;
}

function appendKeyValues(parent, items) {
  const grid = document.createElement("div");
  grid.className = "detail-grid";
  items.forEach(([label, value]) => {
    const item = document.createElement("div");
    item.className = "detail-item";
    appendText(item, "span", label);
    appendText(item, "strong", value == null || value === "" ? "-" : String(maskSensitiveValue(value, label)));
    grid.appendChild(item);
  });
  parent.appendChild(grid);
}

function appendList(parent, items) {
  const list = document.createElement("ul");
  list.className = "detail-list";
  if (!items || !items.length) {
    appendText(list, "li", "无");
  } else {
    items.forEach((item) => appendText(list, "li", item));
  }
  parent.appendChild(list);
}

function createDetailCard(title) {
  const card = document.createElement("section");
  card.className = "detail-card";
  appendText(card, "h4", title);
  return card;
}

function documentVerificationStatusLabel(status) {
  if (status === "passed") return "通过";
  if (status === "failed") return "未通过";
  return status || "-";
}

function documentVerificationSummary(verification) {
  if (!verification || !Array.isArray(verification.items) || !verification.items.length) {
    return "暂无材料核验结果";
  }
  return `通过 ${verification.passed_count || 0} 份，不通过 ${verification.failed_count || 0} 份`;
}

function renderDocumentVerification(parent, verification, showTitle = true) {
  const items = verification && Array.isArray(verification.items) ? verification.items : [];
  if (!items.length) return;

  const block = document.createElement("div");
  block.className = "document-verification";
  if (showTitle) {
    appendText(block, "strong", "材料规格核验");
  }
  appendKeyValues(block, [
    ["核验状态", documentVerificationStatusLabel(verification.status)],
    ["通过材料", `${verification.passed_count || 0} 份`],
    ["不通过材料", `${verification.failed_count || 0} 份`]
  ]);

  const list = document.createElement("ul");
  list.className = "document-verification-list";
  items.forEach((item) => {
    const row = document.createElement("li");
    row.className = item.status === "passed" ? "verification-passed" : "verification-failed";
    row.textContent = `${item.label || item.document_code || "-"}（${item.file_name || "-"}）：${item.summary || documentVerificationStatusLabel(item.status)}`;
    list.appendChild(row);
  });
  block.appendChild(list);
  parent.appendChild(block);
}

function formatFileSize(value) {
  const size = Number(value || 0);
  if (size >= 1024 * 1024) return `${(size / 1024 / 1024).toFixed(2)} MB`;
  if (size >= 1024) return `${(size / 1024).toFixed(2)} KB`;
  return `${size} B`;
}

function taskFlowStatusText(task) {
  if (!task) return "-";
  return `${task.title || task.type || "-"} / ${taskStatusLabel(task.status)}`;
}

function uploadFlowText(upload) {
  return `${upload.label || upload.document_code || "-"}（${upload.file_name || "-"}，${formatFileSize(upload.size_bytes)}）：${documentVerificationStatusLabel(upload.status)}${upload.summary ? `，${upload.summary}` : ""}`;
}

function renderDocumentFlowUploads(parent, uploads) {
  const list = document.createElement("ul");
  list.className = "document-flow-list";
  if (!uploads || !uploads.length) {
    appendText(list, "li", "暂无上传材料");
  } else {
    uploads.forEach((upload) => {
      const item = appendText(list, "li", uploadFlowText(upload));
      item.className = upload.status === "passed" ? "verification-passed" : "verification-failed";
    });
  }
  parent.appendChild(list);
}

function renderDocumentResubmissionFlow(data) {
  const target = document.getElementById("agent-task-flow");
  if (!target) return;
  const flow = data.flow_summary || {};
  target.replaceChildren();
  if (!flow.original_task) return;

  const card = document.createElement("section");
  card.className = "document-flow-card";
  appendText(card, "h3", "补材料闭环");

  appendKeyValues(card, [
    ["原待办", `${flow.original_task.id || "-"} / ${taskStatusLabel(flow.original_task.status_before)} -> ${taskStatusLabel(flow.original_task.status_after)}`],
    ["上传材料", `${(flow.uploads || []).length} 份`],
    ["规格核验", documentVerificationStatusLabel(flow.verification_status)],
    ["是否重审", flow.resubmitted ? "已重新初审" : "未重审"],
    ["新报告", flow.new_report ? flow.new_report.id : "未生成"],
    ["新待办", flow.next_task ? taskFlowStatusText(flow.next_task) : "无"]
  ]);

  appendText(card, "div", "上传与核验", "detail-subtitle");
  renderDocumentFlowUploads(card, flow.uploads || []);

  appendText(card, "div", "剩余缺失材料", "detail-subtitle");
  appendList(card, flow.remaining_documents || []);

  if (flow.new_report) {
    const actions = document.createElement("div");
    actions.className = "document-flow-actions";
    const button = document.createElement("button");
    button.type = "button";
    button.className = "secondary compact";
    button.textContent = "查看新报告";
    button.addEventListener("click", () => {
      loadReportDetail(flow.new_report.id);
      document.getElementById("reports-title").scrollIntoView({ behavior: "smooth", block: "start" });
    });
    actions.appendChild(button);
    card.appendChild(actions);
  }

  target.appendChild(card);
}

function manualReviewDecisionLabel(decision) {
  if (decision === "approved") return "通过";
  if (decision === "rejected") return "拒绝";
  if (decision === "request_documents") return "退回补材料";
  if (decision === "waiting_documents") return "等待补充资料";
  if (decision === "manual_review_required") return "待人工复核";
  return decision || "-";
}

function approvalStepStatusLabel(status) {
  if (status === "pending") return "待处理";
  if (status === "approved") return "已通过";
  if (status === "rejected") return "已拒绝";
  if (status === "request_documents") return "退回补材料";
  return status || "-";
}

function structuredReviewOptionLabel(field, value) {
  const match = (field.options || []).find(([optionValue]) => optionValue === value);
  return match ? match[1] : value || "-";
}

function buildStructuredReviewOpinion(form) {
  const result = {};
  structuredReviewFields.forEach((field) => {
    const input = form.elements[`structured_${field.code}`];
    result[field.code] = input ? input.value : "";
  });
  return result;
}

function renderStructuredReviewOpinion(parent, opinion) {
  const block = document.createElement("div");
  block.className = "structured-review-summary";
  const data = opinion || {};
  structuredReviewFields.forEach((field) => {
    const raw = data[field.code];
    const value = raw && typeof raw === "object" ? raw.value : raw;
    const label = raw && typeof raw === "object" ? raw.label : structuredReviewOptionLabel(field, value);
    appendText(block, "div", `${field.label}：${label || "-"}`);
  });
  parent.appendChild(block);
}

function renderApprovalFlow(parent, flow) {
  if (!flow || !Array.isArray(flow.steps) || !flow.steps.length) return;

  const block = document.createElement("div");
  block.className = "approval-flow";
  appendText(block, "strong", "分级审批流");
  appendKeyValues(block, [
    ["当前状态", manualReviewDecisionLabel(flow.status)],
    ["风险总分", formatRiskScore(flow.risk_score)],
    ["贷款金额", `${formatMoney(flow.loan_amount)} 元`]
  ]);

  const list = document.createElement("ol");
  list.className = "approval-flow-list";
  flow.steps.forEach((step) => {
    const item = document.createElement("li");
    item.className = `approval-flow-item ${step.status || "pending"}`;
    const meta = document.createElement("div");
    meta.className = "approval-step-meta";
    appendText(meta, "strong", `${step.order || ""}. ${step.title || step.role_label || "-"}`);
    appendText(meta, "span", approvalStepStatusLabel(step.status));
    item.appendChild(meta);
    appendText(item, "div", `${step.role_label || "-"}｜${step.reason || "-"}`, "approval-step-detail");
    if (step.reviewer || step.comment) {
      appendText(item, "div", `${step.reviewer || "-"}：${step.comment || "-"}`, "approval-step-comment");
    }
    list.appendChild(item);
  });
  block.appendChild(list);
  parent.appendChild(block);
}

function renderManualReviewFlow(data) {
  const target = document.getElementById("agent-task-flow");
  if (!target) return;
  const flow = data.flow_summary || {};
  const review = flow.review || data.review || {};
  target.replaceChildren();
  if (!review.id) return;

  const card = document.createElement("section");
  card.className = "document-flow-card manual-review-flow-card";
  appendText(card, "h3", "人工复核闭环");
  appendKeyValues(card, [
    ["原待办", `${(flow.original_task || {}).id || "-"} / ${taskStatusLabel((flow.original_task || {}).status_after)}`],
    ["审批节点", flow.approval_role_label || "-"],
    ["复核结论", manualReviewDecisionLabel(review.decision)],
    ["复核人", review.reviewer || "-"],
    ["新待办", flow.next_task ? taskFlowStatusText(flow.next_task) : "无"],
    ["最终状态", manualReviewDecisionLabel(flow.final_status)],
    ["复核时间", review.created_at || "-"]
  ]);
  appendText(card, "div", "结构化复核", "detail-subtitle");
  renderStructuredReviewOpinion(card, review.structured_opinion || {});
  appendText(card, "div", "复核意见", "detail-subtitle");
  appendText(card, "div", review.comment || "-", "summary-line");
  if ((review.requested_documents || []).length) {
    appendText(card, "div", "退回补充材料", "detail-subtitle");
    appendList(card, review.requested_documents);
  }
  target.appendChild(card);
}

function renderRuleEvaluations(container, evaluations) {
  container.replaceChildren();

  if (!evaluations.length) {
    container.textContent = "暂无规则解释";
    return;
  }

  const table = document.createElement("table");
  table.innerHTML = `
    <thead>
      <tr>
        <th>规则</th>
        <th>阈值</th>
        <th>当前值</th>
        <th>结果</th>
        <th>分值</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;

  const body = table.querySelector("tbody");
  evaluations.forEach((rule) => {
    const row = document.createElement("tr");
    const status = String(rule.status || "");
    row.className = status.includes("高") || status.includes("危")
      ? "rule-high"
      : status.includes("中") || status.includes("预警") || status.includes("关注")
        ? "rule-medium"
        : "";

    [rule.name || rule.code, rule.threshold, rule.current_value, rule.status, rule.score || 0].forEach((value) => {
      const cell = document.createElement("td");
      cell.textContent = value == null ? "" : String(value);
      row.appendChild(cell);
    });
    body.appendChild(row);
  });

  container.appendChild(table);
}

function formatTraceValue(value) {
  if (Array.isArray(value)) {
    return value.length ? value.join("、") : "-";
  }
  if (typeof value === "boolean") {
    return value ? "是" : "否";
  }
  if (value && typeof value === "object") {
    return JSON.stringify(value);
  }
  return value == null || value === "" ? "-" : String(value);
}

function formatRuleSnapshot(snapshot) {
  const entries = Object.entries(snapshot || {});
  if (!entries.length) return "-";
  return entries.map(([key, value]) => `${key}=${formatTraceValue(value)}`).join("；");
}

function renderTraceSources(parent, sources) {
  const list = document.createElement("ul");
  list.className = "trace-source-list";
  if (!sources || !sources.length) {
    appendText(list, "li", "-");
  } else {
    sources.forEach((source) => {
      const label = source.label || source.field || "-";
      const sourceLabel = source.source_label || source.source || "-";
      appendText(list, "li", `${sourceLabel} · ${label}（${source.field || "-"}）：${formatTraceValue(source.value)}`);
    });
  }
  parent.appendChild(list);
}

function renderRiskTraceability(container, traceability, ruleVersion = {}) {
  container.replaceChildren();

  if (!traceability || !traceability.length) {
    container.textContent = "暂无风险追溯";
    return;
  }

  const versionLine = document.createElement("div");
  versionLine.className = "trace-version";
  versionLine.textContent = `规则版本：${formatRuleVersionLabel(ruleVersion)}`;
  container.appendChild(versionLine);

  const table = document.createElement("table");
  table.innerHTML = `
    <thead>
      <tr>
        <th>规则</th>
        <th>来源字段</th>
        <th>当前值</th>
        <th>阈值</th>
        <th>规则快照</th>
        <th>结果</th>
        <th>分值</th>
        <th>触发说明</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;

  const body = table.querySelector("tbody");
  traceability.forEach((item) => {
    const row = document.createElement("tr");
    const status = String(item.status || "");
    row.className = status.includes("高") || status.includes("危")
      ? "rule-high"
      : status.includes("中") || status.includes("预警") || status.includes("关注")
        ? "rule-medium"
        : "";

    [
      item.rule_name || item.rule_code,
      null,
      item.current_value,
      item.threshold,
      formatRuleSnapshot(item.rule_snapshot),
      item.status,
      item.score || 0,
      item.trigger_reason || item.message || "-"
    ].forEach((value, index) => {
      const cell = document.createElement("td");
      if (index === 1) {
        renderTraceSources(cell, item.field_sources || []);
      } else {
        cell.textContent = formatTraceValue(value);
      }
      row.appendChild(cell);
    });
    body.appendChild(row);
  });

  container.appendChild(table);
}

function dashboardMetric(parent, label, value) {
  const item = document.createElement("div");
  item.className = "dashboard-metric";
  appendText(item, "span", label);
  appendText(item, "strong", value == null ? "0" : String(value));
  parent.appendChild(item);
}

function renderDashboardList(parent, title, rows, formatter) {
  const card = document.createElement("section");
  card.className = "dashboard-card";
  appendText(card, "h3", title);
  const list = document.createElement("ul");
  list.className = "dashboard-list";
  if (!rows || !rows.length) {
    appendText(list, "li", "暂无记录");
  } else {
    rows.forEach((row) => appendText(list, "li", formatter(row)));
  }
  card.appendChild(list);
  parent.appendChild(card);
}

function renderRiskDistribution(parent, distribution) {
  const rows = Object.entries(distribution || {});
  renderDashboardList(parent, "风险分布", rows, ([level, count]) => `${level}：${count}`);
}

function renderAgentDashboard(data) {
  const target = document.getElementById("agent-dashboard");
  target.replaceChildren();

  const counts = data.task_counts || {};
  const metrics = document.createElement("div");
  metrics.className = "dashboard-metrics";
  dashboardMetric(metrics, data.reviewer_role ? "我的待办" : "全部待办", counts.pending || counts.open || 0);
  dashboardMetric(metrics, "超时待办", counts.overdue || 0);
  dashboardMetric(metrics, "补材料待办", counts.document_request_pending || counts.document_request_open || 0);
  dashboardMetric(metrics, "人工复核待办", counts.manual_review_pending || counts.manual_review_open || 0);
  dashboardMetric(metrics, "今日处理", counts.done_today || 0);
  dashboardMetric(metrics, "贷款初审报告", (data.report_counts || {}).loan_review || 0);
  target.appendChild(metrics);

  const grid = document.createElement("div");
  grid.className = "dashboard-grid";
  renderDashboardList(grid, "最近 Agent 动作", data.recent_actions || [], (item) => {
    const actor = item.customer_name ? maskSensitiveValue(item.customer_name, "customer_name") : item.actor || "-";
    return `${item.time || "-"}｜${actor}｜${item.title || "-"}｜${taskStatusLabel(item.status)}｜${item.detail || "-"}`;
  });
  renderDashboardList(grid, "最近人工复核", data.recent_reviews || [], (item) => {
    return `${item.created_at || "-"}｜${maskSensitiveValue(item.customer_name || "-", "customer_name")}｜${manualReviewDecisionLabel(item.decision)}｜${item.reviewer || "-"}｜${item.comment || "-"}`;
  });
    renderRiskDistribution(grid, data.risk_distribution || {});
    target.appendChild(grid);
  }

async function loadAgentDashboard() {
  const target = document.getElementById("agent-dashboard");
  target.textContent = "总览加载中...";
  const params = new URLSearchParams();
  if (shouldScopeAgentTasksToCurrentUser() && currentReviewUser && currentReviewUser.role) {
    params.set("reviewer_role", currentReviewUser.role);
  }
  try {
    const response = await fetch(`/api/agent-dashboard?${params.toString()}`, {
      headers: authHeaders({ Accept: "application/json" })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    renderAgentDashboard(data);
  } catch (error) {
    target.textContent = `总览加载失败：${error.message}`;
  }
}

function appendManagementTable(parent, title, headers, rows, formatter) {
  const card = document.createElement("section");
  card.className = "dashboard-card";
  appendText(card, "h3", title);

  const table = document.createElement("table");
  table.className = "management-table";
  const head = document.createElement("thead");
  const headRow = document.createElement("tr");
  headers.forEach((header) => appendText(headRow, "th", header));
  head.appendChild(headRow);
  table.appendChild(head);

  const body = document.createElement("tbody");
  if (!rows || !rows.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = headers.length;
    cell.textContent = "暂无记录";
    row.appendChild(cell);
    body.appendChild(row);
  } else {
    rows.forEach((item) => {
      const row = document.createElement("tr");
      formatter(item).forEach((value) => appendText(row, "td", value == null ? "-" : String(value)));
      body.appendChild(row);
    });
  }
  table.appendChild(body);
  card.appendChild(table);
  parent.appendChild(card);
}

function formatManagementHours(value) {
  const number = Number(value || 0);
  if (!Number.isFinite(number) || number <= 0) return "0h";
  return `${number}h`;
}

function renderManagementDashboard(data) {
  const target = document.getElementById("management-dashboard");
  target.replaceChildren();

  const metrics = data.metrics || {};
  const metricCard = document.createElement("section");
  metricCard.className = "dashboard-card management-card-full";
  appendText(metricCard, "h3", "经营指标");
  const metricGrid = document.createElement("div");
  metricGrid.className = "dashboard-metrics management-metrics";
  dashboardMetric(metricGrid, "今日新增申请", metrics.today_new_applications || 0);
  dashboardMetric(metricGrid, "待补材料", metrics.waiting_documents || 0);
  dashboardMetric(metricGrid, "待人工复核", metrics.manual_review_required || 0);
  dashboardMetric(metricGrid, "超时待办", metrics.overdue_tasks || 0);
  dashboardMetric(metricGrid, "高风险申请", metrics.high_risk_applications || 0);
  dashboardMetric(metricGrid, "低置信度转人工", metrics.low_confidence_manual_reviews || 0);
  dashboardMetric(metricGrid, "平均处理时长", formatManagementHours(metrics.avg_processing_hours));
  metricCard.appendChild(metricGrid);
  target.appendChild(metricCard);

  const grid = document.createElement("div");
  grid.className = "dashboard-grid management-grid";
  appendManagementTable(
    grid,
    "岗位积压",
    ["岗位", "待处理", "超时", "合计"],
    data.role_backlog || [],
    (item) => [item.role_label || item.role || "-", item.open || 0, item.overdue || 0, item.total || 0]
  );
  appendManagementTable(
    grid,
    "最近 7 天申请趋势",
    ["日期", "申请数"],
    data.application_trend_7d || [],
    (item) => [item.date || "-", item.count || 0]
  );
  renderRiskDistribution(grid, data.risk_distribution || {});
  appendManagementTable(
    grid,
    "SLA 超时排行",
    ["待办", "客户", "岗位", "到期时间", "超时小时"],
    data.sla_overdue_ranking || [],
    (item) => [
      item.title || item.task_id || "-",
      maskSensitiveValue(item.customer_name || "-", "customer_name"),
      item.assignee_role || "-",
      item.due_at || "-",
      item.overdue_hours || 0
    ]
  );
  renderDashboardList(grid, "低置信度转人工", data.low_confidence_items || [], (item) => {
    return `${item.created_at || "-"}｜${maskSensitiveValue(item.customer_name || "-", "customer_name")}｜置信度 ${item.confidence_score || 0}｜${(item.reasons || []).join("；") || "-"}`;
  });
  target.appendChild(grid);
}

async function loadManagementDashboard() {
  const target = document.getElementById("management-dashboard");
  if (!target) return;
  target.textContent = "经营驾驶舱加载中...";
  try {
    const response = await fetch("/api/management-dashboard", {
      headers: authHeaders({ Accept: "application/json" })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    renderManagementDashboard(data);
  } catch (error) {
    target.textContent = `经营驾驶舱加载失败：${error.message}`;
  }
}

function storageTableLabel(name) {
  const labels = {
    applications: "申请单",
    audit_events: "审计日志",
    notifications: "通知",
    sessions: "登录会话",
    agent_tasks: "Agent 待办",
    manual_reviews: "人工复核",
    document_uploads: "材料上传索引",
    exception_tasks: "异常任务",
    reports: "业务报告"
  };
  return labels[name] || name;
}

function storageKindLabel(kind) {
  const labels = {
    sqlite: "SQLite",
    json_file: "JSON 文件",
    json_directory: "JSON 目录"
  };
  return labels[kind] || kind || "-";
}

function renderStorageStatus(storage) {
  const target = document.getElementById("storage-status");
  if (!target) return;
  target.replaceChildren();

  const record_counts = storage.record_counts || {};
  const summary = document.createElement("section");
  summary.className = "dashboard-card management-card-full";
  appendText(summary, "h3", "当前存储");
  const metrics = document.createElement("div");
  metrics.className = "dashboard-metrics storage-metrics";
  dashboardMetric(metrics, "存储模式", storage.mode || "-");
  dashboardMetric(metrics, "申请单", record_counts.applications || 0);
  dashboardMetric(metrics, "待办", record_counts.agent_tasks || 0);
  dashboardMetric(metrics, "报告", record_counts.reports || 0);
  dashboardMetric(metrics, "审计日志", record_counts.audit_events || 0);
  dashboardMetric(metrics, "数据库大小", `${Math.round((storage.database_size_bytes || 0) / 1024)} KB`);
  summary.appendChild(metrics);
  appendKeyValues(summary, [
    ["数据库路径", storage.database_path || "-"],
    ["数据库文件", storage.database_exists ? "已创建" : "未创建"]
  ]);
  target.appendChild(summary);

  const tableCard = document.createElement("section");
  tableCard.className = "dashboard-card management-card-full";
  appendText(tableCard, "h3", "数据表记录数");
  const table = document.createElement("table");
  table.className = "management-table storage-table";
  table.innerHTML = `
    <thead>
      <tr>
        <th>数据</th>
        <th>存储</th>
        <th>记录数</th>
        <th>旧数据迁移</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;
  const body = table.querySelector("tbody");
  (storage.tables || []).forEach((item) => {
    const row = document.createElement("tr");
    appendText(row, "td", storageTableLabel(item.name));
    appendText(row, "td", storageKindLabel(item.storage));
    appendText(row, "td", item.records == null ? "0" : String(item.records));
    appendText(row, "td", item.migration_applied ? "已导入" : "-");
    body.appendChild(row);
  });
  tableCard.appendChild(table);
  target.appendChild(tableCard);
}

async function loadStorageStatus() {
  const target = document.getElementById("storage-status");
  if (!target) return;
  target.textContent = "存储状态加载中...";
  try {
    const response = await fetch("/api/storage/status", {
      headers: authHeaders({ Accept: "application/json" })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    renderStorageStatus(data.storage || {});
  } catch (error) {
    target.textContent = `存储状态加载失败：${error.message}`;
  }
}

function permissionItemLabels(items) {
  return (items || []).map((item) => item.label || item.code || item).filter(Boolean).join("、") || "-";
}

function permissionItemCodes(items) {
  return (items || []).map((item) => item.code || item).filter(Boolean);
}

function appendPermissionCheckboxes(cell, role, kind, options, selectedCodes) {
  const selected = new Set(selectedCodes || []);
  (options || []).forEach((option) => {
    const label = document.createElement("label");
    label.className = "permission-check";
    const input = document.createElement("input");
    input.type = "checkbox";
    input.dataset.role = role;
    input.dataset.permissionKind = kind;
    input.value = option.code;
    input.checked = selected.has(option.code);
    label.appendChild(input);
    label.appendChild(document.createTextNode(option.label || option.code));
    cell.appendChild(label);
  });
}

function renderRoleResponsibilities(rows) {
  currentRoleResponsibilities = rows || [];
  const target = document.getElementById("role-responsibilities");
  if (!target) return;
  target.replaceChildren();
  if (!currentRoleResponsibilities.length) {
    target.textContent = "暂无岗位职责说明";
    return;
  }

  currentRoleResponsibilities.forEach((role) => {
    const item = document.createElement("section");
    item.className = "role-responsibility";
    appendText(item, "h3", `${role.label || role.role}（${role.role}）`);
    if (role.title || role.policy_reason) {
      appendText(item, "div", [role.title, role.policy_reason].filter(Boolean).join("｜"), "role-responsibility-summary");
    }
    appendText(item, "strong", "负责事务");
    appendList(item, role.duties || []);
    appendText(item, "strong", "触发条件");
    appendList(item, role.dispatch_triggers || []);
    target.appendChild(item);
  });
}

function renderPermissionMatrix(matrix) {
  currentPermissionMatrix = matrix || null;
  const target = document.getElementById("permission-matrix");
  const status = document.getElementById("permission-matrix-status");
  target.replaceChildren();
  if (status) status.textContent = matrix ? `已加载版本：${matrix.version || 1}` : "";

  const roles = (matrix || {}).roles || [];
  if (!roles.length) {
    target.textContent = "暂无权限矩阵";
    return;
  }

  const table = document.createElement("table");
  table.innerHTML = `
    <thead>
      <tr>
        <th>岗位代码</th>
        <th>岗位名称</th>
        <th>待办类型</th>
        <th>审批角色</th>
        <th>允许动作</th>
        <th>查看范围</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;
  const body = table.querySelector("tbody");
  const actionOptions = matrix.actions || [];
  const taskTypeOptions = matrix.task_types || [];
  const approvalRoleOptions = roles.map((role) => ({
    code: role.role,
    label: role.label || manualReviewRoleLabel(role.role)
  }));
  roles.forEach((role) => {
    const row = document.createElement("tr");
    row.dataset.role = role.role;
    appendText(row, "td", role.role);

    const labelCell = document.createElement("td");
    const labelInput = document.createElement("input");
    labelInput.type = "text";
    labelInput.dataset.role = role.role;
    labelInput.dataset.permissionKind = "label";
    labelInput.value = role.label || manualReviewRoleLabel(role.role);
    labelCell.appendChild(labelInput);
    row.appendChild(labelCell);

    const taskTypesCell = document.createElement("td");
    appendPermissionCheckboxes(taskTypesCell, role.role, "task_types", taskTypeOptions, permissionItemCodes(role.task_types));
    row.appendChild(taskTypesCell);

    const approvalRolesCell = document.createElement("td");
    appendPermissionCheckboxes(approvalRolesCell, role.role, "approval_roles", approvalRoleOptions, permissionItemCodes(role.approval_roles));
    row.appendChild(approvalRolesCell);

    const actionsCell = document.createElement("td");
    appendPermissionCheckboxes(actionsCell, role.role, "actions", actionOptions, permissionItemCodes(role.actions));
    row.appendChild(actionsCell);

    const viewAllCell = document.createElement("td");
    const viewAllLabel = document.createElement("label");
    viewAllLabel.className = "permission-check";
    const viewAllInput = document.createElement("input");
    viewAllInput.type = "checkbox";
    viewAllInput.dataset.role = role.role;
    viewAllInput.dataset.permissionKind = "can_view_all_tasks";
    viewAllInput.checked = Boolean(role.can_view_all_tasks);
    viewAllLabel.appendChild(viewAllInput);
    viewAllLabel.appendChild(document.createTextNode("全部待办"));
    viewAllCell.appendChild(viewAllLabel);
    row.appendChild(viewAllCell);

    body.appendChild(row);
  });
  target.appendChild(table);
}

function checkedPermissionCodes(role, kind) {
  return Array.from(document.querySelectorAll(`#permission-matrix input[data-role="${role}"][data-permission-kind="${kind}"]:checked`))
    .map((input) => input.value)
    .filter(Boolean);
}

function buildPermissionMatrixFromForm() {
  if (!currentPermissionMatrix) {
    throw new Error("权限矩阵尚未加载");
  }
  const config = {
    version: currentPermissionMatrix.version || 1,
    roles: {}
  };

  (currentPermissionMatrix.roles || []).forEach((role) => {
    const labelInput = document.querySelector(`#permission-matrix input[data-role="${role.role}"][data-permission-kind="label"]`);
    const label = String((labelInput || {}).value || "").trim();
    if (!label) {
      throw new Error(`${role.role} 的岗位名称不能为空`);
    }
    const actions = checkedPermissionCodes(role.role, "actions");
    const taskTypes = checkedPermissionCodes(role.role, "task_types");
    const approvalRoles = checkedPermissionCodes(role.role, "approval_roles");
    if (!actions.length || !taskTypes.length || !approvalRoles.length) {
      throw new Error(`${label} 至少需要一个动作、待办类型和审批角色`);
    }
    const viewAllInput = document.querySelector(`#permission-matrix input[data-role="${role.role}"][data-permission-kind="can_view_all_tasks"]`);
    config.roles[role.role] = {
      label,
      actions,
      task_types: taskTypes,
      approval_roles: approvalRoles,
      can_view_all_tasks: Boolean(viewAllInput && viewAllInput.checked)
    };
  });

  return config;
}

async function loadPermissionMatrix(silent = false) {
  const target = document.getElementById("permission-matrix");
  const status = document.getElementById("permission-matrix-status");
  if (!silent && target) target.textContent = "权限矩阵加载中...";
  if (status) status.textContent = "加载中...";
  try {
    const response = await fetch("/api/permission-matrix", {
      headers: authHeaders({ Accept: "application/json" })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    renderRoleResponsibilities(data.role_responsibilities || []);
    renderPermissionMatrix(data.permission_matrix);
    if (!silent) loadPermissionMatrixVersions();
  } catch (error) {
    currentPermissionMatrix = null;
    if (target && !silent) target.textContent = `权限矩阵加载失败：${error.message}`;
    if (status) status.textContent = `加载失败：${error.message}`;
  }
}

async function savePermissionMatrix() {
  const status = document.getElementById("permission-matrix-status");
  const saveButton = document.getElementById("save-permission-matrix");
  saveButton.disabled = true;
  status.textContent = "保存中...";

  try {
    const config = buildPermissionMatrixFromForm();
    const data = await submitJson("/api/permission-matrix", { config, summary: "前端发布权限矩阵" }, "PUT");
    currentPermissionMatrix = data.permission_matrix;
    renderRoleResponsibilities(data.role_responsibilities || currentRoleResponsibilities);
    renderPermissionMatrix(currentPermissionMatrix);
    await loadPermissionMatrixVersions();
    loadAgentTasks();
    loadAgentDashboard();
    loadManagementDashboard();
    loadNotifications();
    status.textContent = `权限矩阵已保存，已发布 ${formatRuleVersionLabel(data.permission_matrix_version)}`;
  } catch (error) {
    status.textContent = `保存失败：${error.message}`;
  } finally {
    saveButton.disabled = false;
  }
}

function renderPermissionMatrixVersions(versions) {
  const target = document.getElementById("permission-matrix-versions-list");
  target.replaceChildren();
  if (!versions || !versions.length) {
    target.textContent = "暂无权限矩阵发布记录";
    return;
  }

  const table = document.createElement("table");
  table.innerHTML = `
    <thead>
      <tr>
        <th>版本</th>
        <th>发布时间</th>
        <th>操作人</th>
        <th>摘要</th>
        <th>变更</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;
  const body = table.querySelector("tbody");
  versions.forEach((version) => {
    const row = document.createElement("tr");
    appendText(row, "td", formatRuleVersionLabel(version));
    appendText(row, "td", version.created_at || "-");
    appendText(row, "td", version.operator || "-");
    appendText(row, "td", version.summary || "-");
    const changesCell = document.createElement("td");
    const changes = Array.isArray(version.change_summary) ? version.change_summary : [];
    if (!changes.length) {
      changesCell.textContent = "无字段变更";
    } else {
      appendText(changesCell, "strong", `${changes.length} 项`);
      const list = document.createElement("ul");
      list.className = "rule-version-changes";
      changes.slice(0, 3).forEach((change) => appendText(list, "li", formatRuleVersionChange(change)));
      if (changes.length > 3) appendText(list, "li", `另有 ${changes.length - 3} 项`);
      changesCell.appendChild(list);
    }
    row.appendChild(changesCell);
    body.appendChild(row);
  });
  target.appendChild(table);
}

async function loadPermissionMatrixVersions() {
  const target = document.getElementById("permission-matrix-versions-list");
  if (!target) return;
  target.textContent = "加载中...";
  try {
    const response = await fetch("/api/permission-matrix-versions?limit=10", {
      headers: authHeaders({ Accept: "application/json" })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    currentPermissionMatrixVersions = data.versions || [];
    renderPermissionMatrixVersions(currentPermissionMatrixVersions);
  } catch (error) {
    target.textContent = `权限矩阵发布记录加载失败：${error.message}`;
  }
}

function applicationStatusLabel(application) {
  const labels = {
    draft: "草稿",
    submitted: "已提交",
    waiting_documents: "待补材料",
    document_verification: "材料核验中",
    manual_review_required: "待人工复核",
    approved: "已通过",
    rejected: "已拒绝",
    withdrawn: "已撤回",
    archived: "已归档"
  };
  return application.current_status_label || labels[application.current_status] || application.current_status || "-";
}

function clearApplicationDetail(message = "请选择一条申请单") {
  const target = document.getElementById("application-detail");
  if (target) {
    target.textContent = message;
  }
}

function renderApplications(applications) {
  const list = document.getElementById("applications-list");
  list.replaceChildren();

  if (!applications.length) {
    list.textContent = "暂无申请单";
    clearApplicationDetail("当前筛选或当前用户下暂无可查看申请单");
    return;
  }

  const table = document.createElement("table");
  table.innerHTML = `
    <thead>
      <tr>
        <th>更新时间</th>
        <th>申请编号</th>
        <th>客户</th>
        <th>贷款金额</th>
        <th>当前状态</th>
        <th>当前风险</th>
        <th>当前待办</th>
        <th>操作</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;

  const body = table.querySelector("tbody");
  applications.forEach((application) => {
    const row = document.createElement("tr");
    [
      application.updated_at,
      application.application_id,
      maskSensitiveValue(application.customer_name, "customer_name"),
      `${formatMoney(application.loan_amount)} 元`,
      applicationStatusLabel(application)
    ].forEach((value) => appendText(row, "td", value || "-"));

    const riskCell = document.createElement("td");
    appendText(riskCell, "span", application.current_risk_level || "-", `risk-badge ${riskClass(application.current_risk_level)}`);
    row.appendChild(riskCell);

    appendText(row, "td", application.current_task_title || application.current_task_id || "-");

    const actionCell = document.createElement("td");
    actionCell.className = "task-actions";
    const detailButton = document.createElement("button");
    detailButton.type = "button";
    detailButton.className = "secondary compact";
    detailButton.textContent = "查看申请";
    detailButton.addEventListener("click", () => loadApplicationDetail(application.application_id));
    actionCell.appendChild(detailButton);

    if (application.current_report_id) {
      const reportButton = document.createElement("button");
      reportButton.type = "button";
      reportButton.className = "secondary compact";
      reportButton.textContent = "查看报告";
      reportButton.addEventListener("click", () => {
        loadReportDetail(application.current_report_id);
        document.getElementById("reports-title").scrollIntoView({ behavior: "smooth", block: "start" });
      });
      actionCell.appendChild(reportButton);
    }
    row.appendChild(actionCell);
    body.appendChild(row);
  });

  list.appendChild(table);
}

function workflowTaskActionCode(task) {
  if (task.task_type === "document_request") return "resubmit_documents";
  if (task.task_type === "manual_review") return "manual_review";
  return "complete_task";
}

async function handleApplicationQuickAction(action, application, actionContainer) {
  const task = application.current_task || {};
  if (action.code === "open_report") {
    loadReportDetail(action.report_id || application.current_report_id);
    document.getElementById("reports-title").scrollIntoView({ behavior: "smooth", block: "start" });
    return;
  }

  if (action.code === "decision_replay") {
    const reportId = action.report_id || application.current_report_id || "";
    const status = document.getElementById("decision-replay-status");
    const target = document.getElementById("decision-replay-result");
    const select = document.getElementById("decision-replay-report-select");
    if (select && reportId) select.value = reportId;
    document.getElementById("decision-replay-title").scrollIntoView({ behavior: "smooth", block: "start" });
    if (!reportId) {
      status.textContent = "当前申请没有可回放报告";
      return;
    }
    status.textContent = "回放中...";
    try {
      const data = await submitJson("/api/decision-replay", { report_id: reportId });
      renderDecisionReplayResult(data);
      status.textContent = "申请单决策回放完成，不会保存报告或生成待办";
    } catch (error) {
      target.textContent = "决策回放失败";
      status.textContent = error.message;
    }
    return;
  }

  if (!task.id) return;
  if (action.code === "upload_documents") {
    renderDocumentCompletionForm(task, actionContainer);
    return;
  }
  if (action.code === "manual_review") {
    renderManualReviewForm(task, actionContainer);
  }
}

function renderApplicationWorkflowSummary(parent, application) {
  const workflow = application.workflow_summary || {};
  const card = document.createElement("section");
  card.className = "application-detail-card application-workflow";
  appendText(card, "h3", "当前工作流");
  appendKeyValues(card, [
    ["当前节点", workflow.current_node || application.current_task_title || applicationStatusLabel(application)],
    ["当前状态", workflow.current_status_label || applicationStatusLabel(application)],
    ["下一处理岗位", workflow.next_owner || application.assigned_reviewer || "无"],
    ["当前卡点", workflow.blocked_at || "无"],
    ["截止时间", workflow.due_at || "-"],
    ["下一步建议", workflow.recommended_action || "-"]
  ]);
  if (workflow.dispatch_reason) {
    appendText(card, "div", "派发原因", "detail-subtitle");
    appendText(card, "div", workflow.dispatch_reason, "agent-next-action");
  }
  parent.appendChild(card);
}

function renderApplicationQuickActions(parent, application) {
  const workflow = application.workflow_summary || {};
  const task = application.current_task || {};
  const actions = workflow.available_actions || [];
  const card = document.createElement("section");
  card.className = "application-detail-card application-quick-actions";
  appendText(card, "h3", "快捷处理");

  const actionRow = document.createElement("div");
  actionRow.className = "task-actions";
  actions.forEach((action) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = action.code === "upload_documents" || action.code === "manual_review" ? "compact" : "secondary compact";
    button.textContent = action.label || action.code;
    if (action.code === "upload_documents" || action.code === "manual_review") {
      const permission = canCurrentUserHandleTask(task, workflowTaskActionCode(task));
      button.disabled = !permission.allowed;
      button.title = permission.reason || "";
      renderTaskPermissionHint(card, permission);
    }
    button.addEventListener("click", () => handleApplicationQuickAction(action, application, card));
    actionRow.appendChild(button);
  });

  if (!actions.length) {
    appendText(actionRow, "span", "当前没有可执行操作", "status");
  }
  card.appendChild(actionRow);
  parent.appendChild(card);
}

function downloadTextFile(fileName, content, contentType) {
  const blob = new Blob([content], { type: contentType });
  downloadBlobFile(fileName, blob);
}

function downloadBlobFile(fileName, blob) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName;
  link.click();
  URL.revokeObjectURL(url);
}

async function downloadApprovalPackageJson(applicationId, status) {
  status.textContent = "审批包 JSON 生成中...";
  const response = await fetch(`/api/approval-packages/${encodeURIComponent(applicationId)}`, {
    headers: authHeaders({ Accept: "application/json" })
  });
  const data = await response.json();
  if (!response.ok) {
    throw new Error(data.error || `HTTP ${response.status}`);
  }
  const approvalPackage = data.approval_package || {};
  const fileName = `${approvalPackage.id || `approval-package-${applicationId}`}.json`;
  downloadTextFile(fileName, JSON.stringify(maskSensitiveObject(approvalPackage), null, 2), "application/json;charset=utf-8");
  status.textContent = "审批包 JSON 已导出";
}

async function downloadApprovalPackageHtml(applicationId, status) {
  status.textContent = "审批包 HTML 生成中...";
  const response = await fetch(`/api/approval-packages/${encodeURIComponent(applicationId)}/html`, {
    headers: authHeaders({ Accept: "application/json" })
  });
  const data = await response.json();
  if (!response.ok) {
    throw new Error(data.error || `HTTP ${response.status}`);
  }
  downloadTextFile(data.file_name || `approval-package-${applicationId}.html`, data.html || "", "text/html;charset=utf-8");
  status.textContent = "审批包 HTML 已导出";
}

async function downloadApprovalPackagePdf(applicationId, status) {
  status.textContent = "审批包 PDF 生成中...";
  const response = await fetch(`/api/approval-packages/${encodeURIComponent(applicationId)}/pdf`, {
    headers: authHeaders({ Accept: "application/pdf" })
  });
  if (!response.ok) {
    const text = await response.text();
    let error = text;
    try {
      error = JSON.parse(text).error || text;
    } catch (_) {
      error = text || `HTTP ${response.status}`;
    }
    throw new Error(error);
  }
  const blob = await response.blob();
  downloadBlobFile(`approval-package-${applicationId}.pdf`, blob);
  status.textContent = "审批包 PDF 已导出";
}

function renderApprovalPackageActions(parent, application) {
  const card = document.createElement("section");
  card.className = "application-detail-card approval-package-actions";
  appendText(card, "h3", "审批包归档");

  const actionRow = document.createElement("div");
  actionRow.className = "task-actions";
  const status = appendText(card, "div", "", "status");
  [
    ["导出审批包 JSON", downloadApprovalPackageJson],
    ["导出审批包 HTML", downloadApprovalPackageHtml],
    ["导出审批包 PDF", downloadApprovalPackagePdf]
  ].forEach(([label, handler]) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "secondary compact";
    button.textContent = label;
    button.disabled = !application.application_id;
    button.addEventListener("click", async () => {
      try {
        await handler(application.application_id, status);
      } catch (error) {
        status.textContent = `审批包导出失败：${error.message}`;
      }
    });
    actionRow.appendChild(button);
  });

  card.appendChild(actionRow);
  parent.appendChild(card);
}

async function loadApplications() {
  const filter = document.getElementById("application-status-filter").value;
  const status = document.getElementById("applications-status");
  const list = document.getElementById("applications-list");
  const params = new URLSearchParams();
  if (filter) params.set("status", filter);

  status.textContent = "加载中...";
  clearApplicationDetail("申请单列表加载中...");
  try {
    const response = await fetch(`/api/applications?${params.toString()}`, {
      headers: authHeaders({ Accept: "application/json" })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    renderApplications(data.applications || []);
    status.textContent = `共 ${data.applications.length} 条`;
  } catch (error) {
    list.textContent = "申请单加载失败";
    status.textContent = error.message;
    clearApplicationDetail("申请单详情不可用，请先确认当前用户是否有数据权限");
  }
}

function renderApplicationDetail(application) {
  const target = document.getElementById("application-detail");
  target.replaceChildren();

  const card = document.createElement("section");
  card.className = "application-detail-card";
  appendText(card, "h3", "申请单详情");
  appendKeyValues(card, [
    ["申请编号", application.application_id],
    ["根报告", application.root_report_id],
    ["当前报告", application.current_report_id],
    ["客户", maskSensitiveValue(application.customer_name, "客户")],
    ["客户编号", maskSensitiveValue(application.customer_id, "客户编号")],
    ["贷款金额", `${formatMoney(application.loan_amount)} 元`],
    ["当前状态", applicationStatusLabel(application)],
    ["当前风险", application.current_risk_level],
    ["当前待办", application.current_task_title || application.current_task_id],
    ["复核人", application.assigned_reviewer],
    ["创建时间", application.created_at],
    ["更新时间", application.updated_at]
  ]);
  target.appendChild(card);

  renderApplicationWorkflowSummary(target, application);
  renderApplicationQuickActions(target, application);
  renderApprovalPackageActions(target, application);

  const timelineCard = document.createElement("section");
  timelineCard.className = "application-detail-card";
  appendText(timelineCard, "h3", "申请时间线");
  const timelineBox = document.createElement("div");
  timelineBox.className = "application-timeline-box";
  timelineBox.textContent = "加载中...";
  timelineCard.appendChild(timelineBox);
  target.appendChild(timelineCard);
  loadApplicationTimeline(application.application_id, timelineBox);

  const auditCard = document.createElement("section");
  auditCard.className = "application-detail-card";
  appendText(auditCard, "h3", "审计日志");
  const auditBox = document.createElement("div");
  auditBox.className = "audit-events";
  auditBox.textContent = "加载中...";
  auditCard.appendChild(auditBox);
  target.appendChild(auditCard);
  loadApplicationAuditEvents(application.application_id, auditBox);
}

async function loadApplicationDetail(applicationId) {
  const target = document.getElementById("application-detail");
  target.textContent = "申请单详情加载中...";
  try {
    const response = await fetch(`/api/applications/${encodeURIComponent(applicationId)}`, {
      headers: authHeaders({ Accept: "application/json" })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    renderApplicationDetail(data.application || {});
  } catch (error) {
    const message = String(error.message || "");
    target.textContent = message.includes("permission denied")
      ? "申请单详情加载失败：当前用户无权查看该申请单"
      : `申请单详情加载失败：${message}`;
  }
}

  function auditEventTypeLabel(type) {
    const labels = {
      application_created: "创建申请",
      report_created: "生成报告",
      task_created: "生成待办",
      task_completed: "完成待办",
      document_uploaded: "上传材料",
      document_verification_passed: "材料核验通过",
      document_verification_failed: "材料核验失败",
      approval_role_mismatch: "审批角色不匹配",
      task_permission_denied: "待办权限拒绝",
      permission_matrix_updated: "权限矩阵发布",
      manual_review_completed: "人工复核",
      status_changed: "状态变化"
    };
  return labels[type] || type || "事件";
}

function renderAuditEvents(container, events) {
  container.replaceChildren();
  if (!events.length) {
    container.textContent = "暂无审计日志";
    return;
  }

  const list = document.createElement("ol");
  list.className = "audit-events-list";
  events.forEach((event) => {
    const item = document.createElement("li");
    item.className = `audit-event-item audit-event-${event.event_type || "event"}`;

    const meta = document.createElement("div");
    meta.className = "audit-event-meta";
    appendText(meta, "strong", event.title || auditEventTypeLabel(event.event_type));
    appendText(meta, "span", event.created_at || "-");
    item.appendChild(meta);

    appendText(item, "div", event.detail || auditEventTypeLabel(event.event_type), "audit-event-detail");

    const tags = document.createElement("div");
    tags.className = "audit-event-tags";
    appendText(tags, "span", auditEventTypeLabel(event.event_type), "audit-event-tag");
    appendText(tags, "span", `操作人 ${event.actor || "system"}`, "audit-event-tag");
    if (event.before_status || event.after_status) {
      appendText(tags, "span", `${event.before_status || "-"} -> ${event.after_status || "-"}`, "audit-event-tag");
    }
    if (event.report_id) appendText(tags, "span", `报告 ${event.report_id}`, "audit-event-tag");
    if (event.task_id) appendText(tags, "span", `待办 ${event.task_id}`, "audit-event-tag");
    item.appendChild(tags);
    list.appendChild(item);
  });
  container.appendChild(list);
}

async function loadApplicationAuditEvents(applicationId, container) {
  try {
    const response = await fetch(`/api/audit-events?application_id=${encodeURIComponent(applicationId)}`, {
      headers: authHeaders({ Accept: "application/json" })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    renderAuditEvents(container, data.events || []);
  } catch (error) {
    container.textContent = `审计日志加载失败：${error.message}`;
  }
}

function agentConfidenceLevelLabel(confidence) {
  const level = confidence && confidence.level;
  if (confidence && confidence.level_label) return confidence.level_label;
  if (level === "high") return "高";
  if (level === "medium") return "中";
  if (level === "low") return "低";
  return level || "未评定";
}

function agentConfidenceClass(confidence) {
  const level = confidence && confidence.level;
  if (level === "high") return "confidence-high";
  if (level === "medium") return "confidence-medium";
  if (level === "low" || (confidence && confidence.low_confidence)) return "confidence-low";
  return "confidence-unknown";
}

function fillAgentConfidenceBlock(block, confidence) {
  block.className = `agent-confidence ${agentConfidenceClass(confidence)}`;

  if (!confidence || confidence.score === undefined || confidence.score === null) {
    block.textContent = "Agent 置信度：待提交";
    return;
  }

  appendText(
    block,
    "strong",
    `Agent 置信度：${agentConfidenceLevelLabel(confidence)}（${confidence.score} 分）`,
    "agent-confidence-title"
  );

  const reasons = Array.isArray(confidence.reasons) ? confidence.reasons.filter(Boolean) : [];
  if (reasons.length) {
    appendText(block, "div", "置信度原因", "detail-subtitle");
    appendList(block, reasons);
  }

  const factors = Array.isArray(confidence.factors) ? confidence.factors : [];
  if (factors.length) {
    appendText(block, "div", "置信度因素", "detail-subtitle");
    appendList(
      block,
      factors.slice(0, 6).map((item) => {
        const label = item.label || item.code || "-";
        const status = item.status || "-";
        const evidence = item.evidence || "-";
        return `${label}：${status}；${evidence}`;
      })
    );
  }

}

function appendAgentConfidence(parent, confidence) {
  const block = document.createElement("div");
  fillAgentConfidenceBlock(block, confidence);
  parent.appendChild(block);
}

function renderAgentConfidence(container, confidence) {
  container.replaceChildren();
  fillAgentConfidenceBlock(container, confidence);
}

function renderAgentDecision(container, decision) {
  container.replaceChildren();

  if (!decision || !decision.application_status) {
    const status = document.createElement("div");
    status.id = "loan-application-status";
    status.className = "summary-line";
    status.textContent = "申请状态：未评定";
    container.appendChild(status);
    return;
  }

  const status = document.createElement("div");
  status.id = "loan-application-status";
  status.className = "summary-line";
  status.textContent = `申请状态：${decision.status_label || decision.application_status}`;
  container.appendChild(status);

  const nextAction = document.createElement("div");
  nextAction.className = "agent-next-action";
  nextAction.textContent = `下一步：${decision.next_action || "-"}`;
  container.appendChild(nextAction);

  const requested = decision.requested_documents || [];
  if (requested.length) {
    const block = document.createElement("div");
    block.className = "agent-decision-block";
    appendText(block, "strong", "需补充材料");
    appendList(block, requested.map((item) => item.label || item.code));
    container.appendChild(block);
  }

  if (decision.review_task) {
    const task = decision.review_task;
    const block = document.createElement("div");
    block.className = "agent-decision-block";
    appendText(block, "strong", "人工复核待办");
    appendKeyValues(block, [
      ["待办类型", task.task_type],
      ["处理人", task.assignee_role],
      ["期限", `${task.due_in_business_days || 0} 个工作日`],
      ["优先级", task.priority]
    ]);
    appendText(block, "div", "复核原因", "detail-subtitle");
    appendList(block, task.reasons || []);
    renderApprovalFlow(block, task.approval_flow || decision.approval_flow);
    container.appendChild(block);
  }
}

function renderAuditTrail(container, auditTrail) {
  container.replaceChildren();

  if (!auditTrail.length) {
    container.textContent = "暂无执行轨迹";
    return;
  }

  const list = document.createElement("ol");
  list.className = "audit-trail-list";
  auditTrail.forEach((step, index) => {
    const item = document.createElement("li");
    item.className = "audit-trail-item";

    const meta = document.createElement("div");
    meta.className = "audit-step-meta";
    appendText(meta, "strong", `${index + 1}. ${step.title || step.step || "未命名步骤"}`, "audit-step-title");
    appendText(meta, "span", step.status || "-", "audit-step-status");
    item.appendChild(meta);

    appendText(item, "div", step.detail || "-", "audit-step-detail");
    list.appendChild(item);
  });

  container.appendChild(list);
}

function renderResult(config, payload) {
  const result = normalizeResult(payload);
  const riskEl = document.getElementById(config.riskId);
  const scoreEl = config.scoreId ? document.getElementById(config.scoreId) : null;
  const summaryEl = document.getElementById(config.summaryId);
  const metricsEl = config.metricsId ? document.getElementById(config.metricsId) : null;
  const evaluationsEl = document.getElementById(config.evaluationsId);
  const traceabilityEl = config.traceabilityId ? document.getElementById(config.traceabilityId) : null;
  const rulesEl = document.getElementById(config.rulesId);
  const reportEl = document.getElementById(config.reportId);
  const decisionEl = config.decisionId ? document.getElementById(config.decisionId) : null;
  const confidenceEl = config.confidenceId ? document.getElementById(config.confidenceId) : null;
  const auditEl = config.auditId ? document.getElementById(config.auditId) : null;

  riskEl.textContent = result.riskLevel;
  riskEl.className = `risk-badge ${riskClass(result.riskLevel)}`;
  if (scoreEl) {
    scoreEl.textContent = `风险总分：${formatRiskScore(result.riskScore)}`;
  }
  if (confidenceEl) {
    renderAgentConfidence(confidenceEl, result.agentConfidence);
  }
  summaryEl.textContent = formatStatementSummary(result.statementSummary);
  if (metricsEl) {
    metricsEl.textContent = formatLoanMetrics(result.loanMetrics, result.incomeCheck);
  }
  if (decisionEl) {
    renderAgentDecision(decisionEl, result.agentDecision);
    renderDocumentVerification(decisionEl, result.documentVerification);
  }
  if (auditEl) {
    renderAuditTrail(auditEl, result.auditTrail);
  }
  renderRuleEvaluations(evaluationsEl, result.ruleEvaluations);
  if (traceabilityEl) {
    renderRiskTraceability(traceabilityEl, result.riskTraceability, result.ruleVersion);
  }

  rulesEl.replaceChildren();
  result.triggeredRules.filter(Boolean).forEach((rule) => {
    const item = document.createElement("li");
    item.textContent = typeof rule === "string" ? rule : JSON.stringify(rule);
    rulesEl.appendChild(item);
  });

  reportEl.textContent = maskSensitiveText(result.reportText);
}

function authHeaders(headers = {}) {
  const result = { ...headers };
  if (currentSessionToken) {
    result["X-Session-Token"] = currentSessionToken;
  }
  return result;
}

async function submitJson(endpoint, payload, method = "POST") {
  const response = await fetch(endpoint, {
    method,
    headers: authHeaders({
      "Content-Type": "application/json",
      Accept: "application/json"
    }),
    body: JSON.stringify(payload)
  });

  const text = await response.text();
  const data = text ? JSON.parse(text) : {};

  if (!response.ok) {
    throw new Error(data.message || data.error || `HTTP ${response.status}`);
  }

  return data;
}

function renderStatementPreview(previewId, data) {
  const target = document.getElementById(previewId);
  const summary = data.summary || {};
  target.replaceChildren();

  const summaryEl = document.createElement("div");
  summaryEl.className = "preview-summary";
  summaryEl.textContent = [
    `解析成功：${data.transactions_count || 0} 笔`,
    `${summary.months_count || 0} 个月`,
    `月均收入 ${formatMoney(summary.avg_monthly_income)} 元`,
    `月均支出 ${formatMoney(summary.avg_monthly_expense)} 元`,
    `月均结余 ${formatMoney(summary.avg_monthly_balance)} 元`
  ].join("；");
  target.appendChild(summaryEl);

  const table = document.createElement("table");
  table.innerHTML = `
    <thead>
      <tr>
        <th>日期</th>
        <th>描述</th>
        <th>金额</th>
        <th>类型</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;
  const body = table.querySelector("tbody");
  (data.preview || []).forEach((record) => {
    const row = document.createElement("tr");
    [record.date, record.description, record.amount, record.type].forEach((value) => {
      const cell = document.createElement("td");
      cell.textContent = value ?? "";
      row.appendChild(cell);
    });
    body.appendChild(row);
  });
  target.appendChild(table);
}

async function parseStatementForForm(formId, previewId) {
  const form = document.getElementById(formId);
  const csvText = form.elements.statementCsv.value;
  const target = document.getElementById(previewId);

  if (!csvText.trim()) {
    target.textContent = "请先粘贴或上传 CSV 流水";
    return;
  }

  target.textContent = "解析中...";
  try {
    const data = await submitJson("/api/parse-statement", {
      statement_csv: csvText
    });
    renderStatementPreview(previewId, data);
  } catch (error) {
    target.textContent = `解析失败：${error.message}`;
  }
}

function bindStatementUpload(formId, fileInputId, parseButtonId, previewId) {
  const form = document.getElementById(formId);
  const fileInput = document.getElementById(fileInputId);
  const parseButton = document.getElementById(parseButtonId);

  fileInput.addEventListener("change", async () => {
    const file = fileInput.files && fileInput.files[0];
    if (!file) return;

    if (file.size === 0) {
      document.getElementById(previewId).textContent = "解析失败：文件为空";
      return;
    }

    try {
      form.elements.statementCsv.value = await file.text();
      await parseStatementForForm(formId, previewId);
    } catch (error) {
      document.getElementById(previewId).textContent = `读取文件失败：${error.message}`;
    }
  });

  parseButton.addEventListener("click", () => parseStatementForForm(formId, previewId));
}

function formatConfigInputValue(value, format) {
  if (format === "percent") return Number(value || 0) * 100;
  return value == null ? "" : value;
}

function parseConfigInputValue(value, format, label) {
  const number = Number(value);
  if (!Number.isFinite(number) || number < 0) {
    throw new Error(`${label} 必须是非负数字`);
  }
  if (format === "integer" && !Number.isInteger(number)) {
    throw new Error(`${label} 必须是整数`);
  }
  return format === "percent" ? number / 100 : number;
}

function renderRulesConfig(config) {
  const target = document.getElementById("rules-config-list");
  target.replaceChildren();

  const table = document.createElement("table");
  table.innerHTML = `
    <thead>
      <tr>
        <th>规则</th>
        <th>配置项</th>
        <th>当前值</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;
  const body = table.querySelector("tbody");

  rulesConfigFields.forEach((field, index) => {
    const row = document.createElement("tr");
    appendText(row, "td", field.rule);
    appendText(row, "td", field.label);

    const valueCell = document.createElement("td");
    const input = document.createElement("input");
    input.type = "number";
    input.min = "0";
    input.step = field.format === "integer" ? "1" : "0.01";
    input.value = formatConfigInputValue(getPathValue(config, field.path), field.format);
    input.dataset.index = String(index);
    valueCell.appendChild(input);
    row.appendChild(valueCell);
    body.appendChild(row);
  });

  target.appendChild(table);
}

function formatRuleVersionLabel(version) {
  if (!version || !version.id) return "-";
  const number = version.version_number ? `V${version.version_number}` : "未编号";
  return `${number} / ${version.id}`;
}

function formatRuleVersionChange(change) {
  if (!change || !change.path) return "";
  return `${change.path}: ${change.before ?? "-"} -> ${change.after ?? "-"}`;
}

function renderRuleVersions(versions) {
  const target = document.getElementById("rule-versions-list");
  target.replaceChildren();

  if (!versions || !versions.length) {
    target.textContent = "暂无策略发布记录";
    return;
  }

  const table = document.createElement("table");
  table.innerHTML = `
    <thead>
      <tr>
        <th>版本</th>
        <th>发布时间</th>
        <th>操作人</th>
        <th>摘要</th>
        <th>变更</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;
  const body = table.querySelector("tbody");

  versions.forEach((version) => {
    const row = document.createElement("tr");
    appendText(row, "td", formatRuleVersionLabel(version));
    appendText(row, "td", version.created_at || "-");
    appendText(row, "td", version.operator || "-");
    appendText(row, "td", version.summary || "-");

    const changesCell = document.createElement("td");
    const changes = Array.isArray(version.change_summary) ? version.change_summary : [];
    if (!changes.length) {
      changesCell.textContent = "无字段变更";
    } else {
      appendText(changesCell, "strong", `${changes.length} 项`);
      const list = document.createElement("ul");
      list.className = "rule-version-changes";
      changes.slice(0, 3).forEach((change) => appendText(list, "li", formatRuleVersionChange(change)));
      if (changes.length > 3) {
        appendText(list, "li", `另有 ${changes.length - 3} 项`);
      }
      changesCell.appendChild(list);
    }
    row.appendChild(changesCell);
    body.appendChild(row);
  });

  target.appendChild(table);
}

async function loadRuleVersions() {
  const target = document.getElementById("rule-versions-list");
  target.textContent = "加载中...";

  try {
    const response = await fetch("/api/rule-versions?limit=10", {
      headers: authHeaders({ Accept: "application/json" })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    currentRuleVersions = data.versions || [];
    renderRuleVersions(currentRuleVersions);
  } catch (error) {
    target.textContent = `策略发布记录加载失败：${error.message}`;
  }
}

function ruleChangeRequestStatusLabel(status) {
  if (status === "pending") return "待审批";
  if (status === "approved") return "已发布";
  if (status === "rejected") return "已驳回";
  return status || "-";
}

function canApproveRuleChangeRequests() {
  const role = (currentReviewUser || {}).role || "";
  return role === "risk_reviewer" || role === "compliance_reviewer";
}

function renderRuleChangeRequests(requests) {
  const target = document.getElementById("rule-change-requests-list");
  target.replaceChildren();

  if (!requests || !requests.length) {
    target.textContent = "暂无规则变更申请";
    return;
  }

  const table = document.createElement("table");
  table.innerHTML = `
    <thead>
      <tr>
        <th>申请编号</th>
        <th>状态</th>
        <th>提交时间</th>
        <th>提交人</th>
        <th>摘要</th>
        <th>影响说明</th>
        <th>变更</th>
        <th>审批</th>
        <th>操作</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;
  const body = table.querySelector("tbody");

  requests.forEach((request) => {
    const row = document.createElement("tr");
    appendText(row, "td", request.id || "-");
    appendText(row, "td", ruleChangeRequestStatusLabel(request.status));
    appendText(row, "td", request.created_at || "-");
    appendText(row, "td", request.requester || "-");
    appendText(row, "td", request.summary || "-");
    appendText(row, "td", request.impact || "-");

    const changesCell = document.createElement("td");
    const changes = Array.isArray(request.change_summary) ? request.change_summary : [];
    if (!changes.length) {
      changesCell.textContent = "无字段变更";
    } else {
      appendText(changesCell, "strong", `${changes.length} 项`);
      const list = document.createElement("ul");
      list.className = "rule-version-changes";
      changes.slice(0, 3).forEach((change) => appendText(list, "li", formatRuleVersionChange(change)));
      if (changes.length > 3) appendText(list, "li", `另有 ${changes.length - 3} 项`);
      changesCell.appendChild(list);
    }
    row.appendChild(changesCell);

    const approvalCell = document.createElement("td");
    appendText(approvalCell, "div", request.approver || "-");
    if (request.approval_comment) appendText(approvalCell, "div", request.approval_comment, "role-responsibility-summary");
    if (request.rule_version && request.rule_version.id) {
      appendText(approvalCell, "div", formatRuleVersionLabel(request.rule_version), "role-responsibility-summary");
    }
    row.appendChild(approvalCell);

    const actionCell = document.createElement("td");
    actionCell.className = "task-actions";
    if (request.status === "pending") {
      if (canApproveRuleChangeRequests()) {
        const approveButton = document.createElement("button");
        approveButton.type = "button";
        approveButton.className = "compact";
        approveButton.textContent = "审批通过发布";
        approveButton.addEventListener("click", () => approveRuleChangeRequest(request.id));
        actionCell.appendChild(approveButton);

        const rejectButton = document.createElement("button");
        rejectButton.type = "button";
        rejectButton.className = "secondary compact";
        rejectButton.textContent = "驳回";
        rejectButton.addEventListener("click", () => rejectRuleChangeRequest(request.id));
        actionCell.appendChild(rejectButton);
      } else {
        appendText(actionCell, "span", "需要风险经理或合规复核");
      }
    } else {
      appendText(actionCell, "span", "已处理");
    }
    row.appendChild(actionCell);
    body.appendChild(row);
  });

  target.appendChild(table);
}

async function loadRuleChangeRequests() {
  const target = document.getElementById("rule-change-requests-list");
  target.textContent = "加载中...";

  try {
    const response = await fetch("/api/rule-change-requests?limit=10", {
      headers: authHeaders({ Accept: "application/json" })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    currentRuleChangeRequests = data.rule_change_requests || [];
    renderRuleChangeRequests(currentRuleChangeRequests);
  } catch (error) {
    target.textContent = `规则变更申请加载失败：${error.message}`;
  }
}

async function createRuleChangeRequest() {
  const status = document.getElementById("rules-config-status");
  const button = document.getElementById("create-rule-change-request");
  button.disabled = true;
  status.textContent = "提交规则变更申请中...";
  try {
    requireCurrentReviewUser();
    const config = buildRulesConfigFromForm();
    const data = await submitJson("/api/rule-change-requests", {
      config,
      summary: "前端提交规则变更申请",
      impact: "请审批人结合规则沙盒和决策回放评估影响"
    });
    await loadRuleChangeRequests();
    status.textContent = `规则变更申请已提交：${data.rule_change_request.id}`;
  } catch (error) {
    status.textContent = `提交规则变更申请失败：${error.message}`;
  } finally {
    button.disabled = false;
  }
}

async function approveRuleChangeRequest(requestId) {
  const status = document.getElementById("rules-config-status");
  status.textContent = "审批发布中...";
  try {
    requireCurrentReviewUser();
    const data = await submitJson(`/api/rule-change-requests/${encodeURIComponent(requestId)}/approve`, {
      comment: "前端审批通过发布"
    });
    currentRulesConfig = data.config || currentRulesConfig;
    await loadRulesConfig();
    await loadRuleVersions();
    await loadRuleChangeRequests();
    status.textContent = `规则变更申请已发布：${formatRuleVersionLabel(data.rule_change_request.rule_version)}`;
  } catch (error) {
    status.textContent = `审批发布失败：${error.message}`;
  }
}

async function rejectRuleChangeRequest(requestId) {
  const status = document.getElementById("rules-config-status");
  status.textContent = "驳回规则变更申请中...";
  try {
    requireCurrentReviewUser();
    await submitJson(`/api/rule-change-requests/${encodeURIComponent(requestId)}/reject`, {
      comment: "前端驳回规则变更申请"
    });
    await loadRuleChangeRequests();
    status.textContent = "规则变更申请已驳回";
  } catch (error) {
    status.textContent = `驳回失败：${error.message}`;
  }
}

function renderApprovalPolicy(config) {
  const target = document.getElementById("approval-policy-list");
  target.replaceChildren();

  const table = document.createElement("table");
  table.innerHTML = `
    <thead>
      <tr>
        <th>配置项</th>
        <th>当前值</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;
  const body = table.querySelector("tbody");
  approvalPolicyFields.forEach((field, index) => {
    const row = document.createElement("tr");
    appendText(row, "td", field.label);
    const valueCell = document.createElement("td");
    const input = document.createElement("input");
    input.type = "number";
    input.min = "0";
    input.step = field.format === "integer" ? "1" : "0.01";
    input.value = getPathValue(config, field.path);
    input.dataset.index = String(index);
    valueCell.appendChild(input);
    row.appendChild(valueCell);
    body.appendChild(row);
  });

  const complianceRow = document.createElement("tr");
  appendText(complianceRow, "td", "司法执行记录进入合规复核");
  const complianceCell = document.createElement("td");
  const complianceInput = document.createElement("input");
  complianceInput.type = "checkbox";
  complianceInput.id = "approval-policy-enforcement";
  complianceInput.checked = Boolean(config.approval_flow.require_compliance_on_enforcement_record);
  complianceCell.appendChild(complianceInput);
  complianceRow.appendChild(complianceCell);
  body.appendChild(complianceRow);
  target.appendChild(table);

  renderApprovalPolicyRoles(config);
}

function renderApprovalPolicyRoles(config) {
  const target = document.getElementById("approval-policy-roles");
  target.replaceChildren();

  const table = document.createElement("table");
  table.innerHTML = `
    <thead>
      <tr>
        <th>角色代码（不可改）</th>
        <th>角色名称</th>
        <th>节点标题</th>
        <th>触发说明</th>
        <th>期限</th>
        <th>优先级</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;
  const body = table.querySelector("tbody");
  (config.approval_flow.roles || []).forEach((role, index) => {
    const row = document.createElement("tr");
    appendText(row, "td", role.role);
    ["label", "title", "reason", "due_in_business_days", "priority"].forEach((key) => {
      const cell = document.createElement("td");
      const input = key === "priority" ? document.createElement("select") : document.createElement("input");
      input.dataset.roleIndex = String(index);
      input.dataset.roleKey = key;
      if (key === "due_in_business_days") {
        input.type = "number";
        input.min = "1";
        input.step = "1";
      }
      if (key === "priority") {
        [["normal", "普通"], ["high", "高"]].forEach(([value, label]) => {
          const option = document.createElement("option");
          option.value = value;
          option.textContent = label;
          input.appendChild(option);
        });
      }
      input.value = role[key] == null ? "" : String(role[key]);
      cell.appendChild(input);
      row.appendChild(cell);
    });
    body.appendChild(row);
  });
  target.appendChild(table);
}

function validateApprovalPolicy(config) {
  const policy = config.approval_flow || {};
  approvalPolicyFields.forEach((field) => {
    const value = getPathValue(config, field.path);
    if (!Number.isFinite(Number(value)) || Number(value) < 0) {
      throw new Error(`${field.label} 必须是非负数字`);
    }
    if (field.format === "integer" && !Number.isInteger(Number(value))) {
      throw new Error(`${field.label} 必须是整数`);
    }
  });
  if (!Array.isArray(policy.roles) || !policy.roles.length) {
    throw new Error("审批角色不能为空");
  }
  policy.roles.forEach((role) => {
    if (!role.label || !role.title || !role.reason) {
      throw new Error(`${role.role} 的角色名称、节点标题和触发说明不能为空`);
    }
    if (!Number.isInteger(Number(role.due_in_business_days)) || Number(role.due_in_business_days) <= 0) {
      throw new Error(`${role.role} 的期限必须是正整数`);
    }
  });
  const labels = policy.roles.map((role) => String(role.label || "").trim()).filter(Boolean);
  if (new Set(labels).size !== labels.length) {
    throw new Error("审批角色名称不能重复，请保留客户经理、风险经理、分行主管、合规复核的区分");
  }
}

function buildApprovalPolicyFromForm() {
  if (!currentApprovalPolicy) {
    throw new Error("审批策略尚未加载");
  }
  const config = deepClone(currentApprovalPolicy);
  document.querySelectorAll("#approval-policy-list input[type='number']").forEach((input) => {
    const field = approvalPolicyFields[Number(input.dataset.index)];
    if (!field) return;
    setPathValue(config, field.path, field.format === "integer" ? Number.parseInt(input.value, 10) : Number(input.value));
  });
  config.approval_flow.require_compliance_on_enforcement_record = Boolean(document.getElementById("approval-policy-enforcement").checked);
  document.querySelectorAll("#approval-policy-roles input, #approval-policy-roles select").forEach((input) => {
    const role = config.approval_flow.roles[Number(input.dataset.roleIndex)];
    const key = input.dataset.roleKey;
    if (!role || !key) return;
    role[key] = key === "due_in_business_days" ? Number.parseInt(input.value, 10) : input.value.trim();
  });
  validateApprovalPolicy(config);
  return config;
}

async function loadApprovalPolicy() {
  const status = document.getElementById("approval-policy-status");
  const list = document.getElementById("approval-policy-list");
  status.textContent = "加载中...";

  try {
    const response = await fetch("/api/approval-policy", {
      headers: authHeaders({ Accept: "application/json" })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    currentApprovalPolicy = data.config;
    renderApprovalPolicy(currentApprovalPolicy);
    loadApprovalPolicyVersions();
    status.textContent = "已加载当前审批策略";
  } catch (error) {
    list.textContent = "审批策略加载失败";
    status.textContent = error.message;
  }
}

async function saveApprovalPolicy() {
  const status = document.getElementById("approval-policy-status");
  const saveButton = document.getElementById("save-approval-policy");
  saveButton.disabled = true;
  status.textContent = "保存中...";

  try {
    const config = buildApprovalPolicyFromForm();
    const data = await submitJson("/api/approval-policy", { config }, "PUT");
    currentApprovalPolicy = data.config;
    renderApprovalPolicy(currentApprovalPolicy);
    await loadApprovalPolicyVersions();
    status.textContent = `审批策略已保存，已发布 ${formatRuleVersionLabel(data.approval_policy_version)}`;
  } catch (error) {
    status.textContent = `保存失败：${error.message}`;
  } finally {
    saveButton.disabled = false;
  }
}

function renderApprovalPolicyVersions(versions) {
  const target = document.getElementById("approval-policy-versions-list");
  target.replaceChildren();
  if (!versions || !versions.length) {
    target.textContent = "暂无审批策略发布记录";
    return;
  }
  const table = document.createElement("table");
  table.innerHTML = `
    <thead>
      <tr>
        <th>版本</th>
        <th>发布时间</th>
        <th>操作人</th>
        <th>摘要</th>
        <th>变更</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;
  const body = table.querySelector("tbody");
  versions.forEach((version) => {
    const row = document.createElement("tr");
    appendText(row, "td", formatRuleVersionLabel(version));
    appendText(row, "td", version.created_at || "-");
    appendText(row, "td", version.operator || "-");
    appendText(row, "td", version.summary || "-");
    appendText(row, "td", `${version.changed_count || 0} 项`);
    body.appendChild(row);
  });
  target.appendChild(table);
}

async function loadApprovalPolicyVersions() {
  const target = document.getElementById("approval-policy-versions-list");
  target.textContent = "加载中...";
  try {
    const response = await fetch("/api/approval-policy-versions?limit=10", {
      headers: authHeaders({ Accept: "application/json" })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    currentApprovalPolicyVersions = data.versions || [];
    renderApprovalPolicyVersions(currentApprovalPolicyVersions);
  } catch (error) {
    target.textContent = `审批策略发布记录加载失败：${error.message}`;
  }
}

function validateRulesConfig(config) {
  const rules = config.loan_review.rules;
  const checks = [
    ["payment_to_income", "medium_min", "high_above", "月供收入比"],
    ["debt_to_income", "medium_min", "high_above", "负债收入比"],
    ["income_consistency", "medium_above", "high_above", "收入一致性"]
  ];

  checks.forEach(([ruleCode, lowerKey, upperKey, label]) => {
    if (Number(rules[ruleCode][upperKey]) <= Number(rules[ruleCode][lowerKey])) {
      throw new Error(`${label} 的高风险阈值必须大于中风险阈值`);
    }
  });
}

function buildRulesConfigFromForm() {
  if (!currentRulesConfig) {
    throw new Error("规则配置尚未加载");
  }

  const config = deepClone(currentRulesConfig);
  document.querySelectorAll("#rules-config-list input").forEach((input) => {
    const field = rulesConfigFields[Number(input.dataset.index)];
    setPathValue(config, field.path, parseConfigInputValue(input.value, field.format, `${field.rule} ${field.label}`));
  });
  validateRulesConfig(config);
  return config;
}

async function loadRulesConfig() {
  const status = document.getElementById("rules-config-status");
  const list = document.getElementById("rules-config-list");
  status.textContent = "加载中...";

  try {
    const response = await fetch("/api/rules-config", {
      headers: authHeaders({ Accept: "application/json" })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    currentRulesConfig = data.config;
    renderRulesConfig(currentRulesConfig);
    loadRuleVersions();
    loadRuleChangeRequests();
    status.textContent = "已加载当前配置";
  } catch (error) {
    list.textContent = "规则配置加载失败";
    status.textContent = error.message;
  }
}

function appendSandboxSummary(parent, title, result) {
  const card = document.createElement("section");
  card.className = "sandbox-card";
  appendText(card, "h4", title);
  appendKeyValues(card, [
    ["风险等级", result.risk_level || "-"],
    ["风险总分", formatRiskScore(result.risk_score)],
    ["处理建议", result.recommendation || "-"]
  ]);
  appendText(card, "div", "触发规则", "detail-subtitle");
  appendList(card, result.triggered_rules || []);
  parent.appendChild(card);
}

function renderRulesSandboxResult(data) {
  const target = document.getElementById("rules-sandbox-result");
  target.replaceChildren();

  const summaryGrid = document.createElement("div");
  summaryGrid.className = "sandbox-grid";
  appendSandboxSummary(summaryGrid, "当前配置结果", data.current || {});
  appendSandboxSummary(summaryGrid, "临时配置结果", data.sandbox || {});
  target.appendChild(summaryGrid);

  const comparison = data.comparison || {};
  const diffCard = document.createElement("section");
  diffCard.className = "sandbox-card sandbox-diff";
  appendText(diffCard, "h4", "变化");
  appendKeyValues(diffCard, [
    ["风险等级", comparison.risk_level_change || "-"],
    ["风险总分", comparison.risk_score_change || "-"],
    ["分数变化", comparison.risk_score_delta == null ? "-" : comparison.risk_score_delta]
  ]);
  appendText(diffCard, "div", "新增触发规则", "detail-subtitle");
  appendList(diffCard, comparison.added_triggered_rules || []);
  appendText(diffCard, "div", "移除触发规则", "detail-subtitle");
  appendList(diffCard, comparison.removed_triggered_rules || []);
  target.appendChild(diffCard);
}

function impactLevelLabel(level) {
  if (level === "high") return "高影响";
  if (level === "medium") return "中影响";
  if (level === "none") return "无影响";
  return level || "-";
}

function replaySummaryTitle(summary) {
  return [
    `风险 ${summary.risk_level || "-"}`,
    `状态 ${summary.application_status || "-"}`,
    `岗位 ${summary.assignee_role || "无"}`
  ].join("；");
}

function appendReplaySummary(parent, title, summary) {
  const card = document.createElement("section");
  card.className = "sandbox-card";
  appendText(card, "h4", title);
  appendKeyValues(card, [
    ["风险等级", summary.risk_level || "-"],
    ["风险总分", formatRiskScore(summary.risk_score)],
    ["申请状态", summary.status_label || summary.application_status || "-"],
    ["复核岗位", summary.assignee_role || "无"],
    ["置信度", summary.confidence_level ? `${agentConfidenceLevelLabel({ level: summary.confidence_level })}（${summary.confidence_score || 0} 分）` : "-"]
  ]);
  if ((summary.triggered_rules || []).length) {
    appendText(card, "div", "触发规则", "detail-subtitle");
    appendList(card, summary.triggered_rules);
  }
  parent.appendChild(card);
}

function appendReplayDiff(parent, comparison) {
  const card = document.createElement("section");
  card.className = "sandbox-card sandbox-diff";
  appendText(card, "h4", "变化");
  appendKeyValues(card, [
    ["是否变化", comparison.changed ? "是" : "否"],
    ["变化字段", (comparison.changed_fields || []).join("、") || "无"],
    ["风险分差", comparison.risk_score_delta == null ? "-" : comparison.risk_score_delta],
    ["置信度分差", comparison.confidence_score_delta == null ? "-" : comparison.confidence_score_delta]
  ]);
  appendText(card, "div", "新增触发规则", "detail-subtitle");
  appendList(card, comparison.added_triggered_rules || []);
  appendText(card, "div", "移除触发规则", "detail-subtitle");
  appendList(card, comparison.removed_triggered_rules || []);
  parent.appendChild(card);
}

function renderDecisionReplayItem(parent, item) {
  const shell = document.createElement("section");
  shell.className = `decision-replay-item impact-${item.impact_level || "none"}`;
  appendText(
    shell,
    "h4",
    `${item.customer_name || "-"} / ${item.report_id || "-"} / ${impactLevelLabel(item.impact_level)}`,
    "decision-replay-title"
  );

  const grid = document.createElement("div");
  grid.className = "sandbox-grid";
  appendReplaySummary(grid, "历史结果", item.original || {});
  appendReplaySummary(grid, "当前规则回放", item.replayed || {});
  shell.appendChild(grid);
  appendReplayDiff(shell, item.comparison || {});

  const summary = document.createElement("div");
  summary.className = "agent-next-action";
  summary.textContent = `对比摘要：${replaySummaryTitle(item.original || {})} -> ${replaySummaryTitle(item.replayed || {})}`;
  shell.appendChild(summary);
  parent.appendChild(shell);
}

function renderDecisionReplayResult(data) {
  const target = document.getElementById("decision-replay-result");
  target.replaceChildren();

  if (data.replay) {
    renderDecisionReplayItem(target, data.replay);
    return;
  }

  const summary = data.summary || {};
  const summaryCard = document.createElement("section");
  summaryCard.className = "sandbox-card sandbox-diff";
  appendText(summaryCard, "h4", "批量影响汇总");
  appendKeyValues(summaryCard, [
    ["回放报告数", summary.total_reports || 0],
    ["受影响报告", summary.impacted_reports || 0],
    ["高影响", summary.high_impact_reports || 0],
    ["中影响", summary.medium_impact_reports || 0],
    ["无影响", summary.no_impact_reports || 0]
  ]);
  target.appendChild(summaryCard);

  const items = data.items || [];
  if (!items.length) {
    appendText(target, "div", "暂无可回放的贷款初审报告", "summary-line");
    return;
  }
  items.forEach((item) => renderDecisionReplayItem(target, item));
}

async function loadDecisionReplayOptions() {
  const select = document.getElementById("decision-replay-report-select");
  const status = document.getElementById("decision-replay-status");
  select.replaceChildren();
  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = "加载中...";
  select.appendChild(placeholder);

  try {
    const response = await fetch("/api/reports?type=loan_review", {
      headers: authHeaders({ Accept: "application/json" })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }

    select.replaceChildren();
    const reports = data.reports || [];
    if (!reports.length) {
      const empty = document.createElement("option");
      empty.value = "";
      empty.textContent = "暂无贷款初审报告";
      select.appendChild(empty);
      status.textContent = "暂无可回放报告";
      return;
    }

    reports.forEach((report) => {
      const option = document.createElement("option");
      option.value = report.id;
      option.textContent = `${report.created_at || "-"} / ${maskSensitiveValue(report.customer_name, "customer_name") || "-"} / ${report.risk_level || "-"}`;
      select.appendChild(option);
    });
    status.textContent = `可回放 ${reports.length} 条贷款初审报告`;
  } catch (error) {
    select.replaceChildren();
    const failed = document.createElement("option");
    failed.value = "";
    failed.textContent = "报告加载失败";
    select.appendChild(failed);
    status.textContent = `报告加载失败：${error.message}`;
  }
}

async function runDecisionReplay() {
  const reportId = document.getElementById("decision-replay-report-select").value;
  const status = document.getElementById("decision-replay-status");
  const target = document.getElementById("decision-replay-result");
  const button = document.getElementById("run-decision-replay");
  if (!reportId) {
    status.textContent = "请先选择一条贷款初审报告";
    return;
  }

  button.disabled = true;
  status.textContent = "回放中...";
  try {
    const data = await submitJson("/api/decision-replay", { report_id: reportId });
    renderDecisionReplayResult(data);
    status.textContent = "单条决策回放完成，不会保存报告或生成待办";
  } catch (error) {
    target.textContent = "决策回放失败";
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

async function runDecisionReplayBatch() {
  const limit = Number(document.getElementById("decision-replay-limit").value || 10);
  const status = document.getElementById("decision-replay-status");
  const target = document.getElementById("decision-replay-result");
  const button = document.getElementById("run-decision-replay-batch");
  button.disabled = true;
  status.textContent = "批量评估中...";
  try {
    const data = await submitJson("/api/decision-replay", { limit });
    renderDecisionReplayResult(data);
    status.textContent = "批量影响评估完成，不会保存报告或生成待办";
  } catch (error) {
    target.textContent = "批量影响评估失败";
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

function validateRulesSandboxPayload(payload) {
  const loan = payload.loan || {};
  const credit = payload.credit_summary || {};
  const missing = [];
  if (!Number.isFinite(Number(loan.amount)) || Number(loan.amount) <= 0) missing.push("贷款金额");
  if (!Number.isFinite(Number(loan.term_months)) || Number(loan.term_months) <= 0) missing.push("贷款期限");
  if (!Number.isFinite(Number(loan.monthly_income)) || Number(loan.monthly_income) <= 0) missing.push("月收入");
  if (!Number.isFinite(Number(credit.score)) || Number(credit.score) <= 0) missing.push("征信评分");
  if (!String(payload.statement_csv || "").trim()) missing.push("银行流水 CSV");
  if (missing.length) {
    throw new Error(`请先填写贷款初审表单或点击填入示例：${missing.join("、")}`);
  }
}

async function runRulesSandbox() {
  const status = document.getElementById("rules-sandbox-status");
  const target = document.getElementById("rules-sandbox-result");
  const button = document.getElementById("run-rules-sandbox");
  const loanForm = document.getElementById("loan-review-form");
  button.disabled = true;
  status.textContent = "计算中...";

  try {
    const loanPayload = buildLoanPayload(loanForm);
    validateRulesSandboxPayload(loanPayload);
    const data = await submitJson("/api/rules-sandbox", {
      loan_review_payload: loanPayload,
      rules_config: buildRulesConfigFromForm()
    });
    renderRulesSandboxResult(data);
    status.textContent = "沙盒对比完成，不会保存报告或覆盖配置";
  } catch (error) {
    target.textContent = "尚未运行沙盒";
    status.textContent = `沙盒运行失败：${error.message}`;
  } finally {
    button.disabled = false;
  }
}

function taskTypeLabel(type) {
  if (type === "document_request") return "补充材料";
  if (type === "manual_review") return "人工复核";
  return type || "-";
}

  function taskStatusLabel(status) {
    if (status === "open") return "未处理";
    if (status === "overdue") return "已超时";
    if (status === "done") return "已处理";
    if (status === "rejected") return "已拒绝";
    return status || "-";
  }

function isActionableTask(task) {
  return task.status === "open" || task.status === "overdue";
}

function summarizeTask(task) {
  if (task.task_type === "document_request") {
    const documents = (task.requested_documents || []).map((item) => item.label || item.code).filter(Boolean);
    return documents.length ? `需补充：${documents.join("、")}` : task.next_action || "-";
  }

  const reasons = task.review_reasons || [];
  const summary = reasons.length ? reasons.join("；") : task.next_action || "-";
  return task.assignee_role ? `${task.assignee_role}｜${summary}` : summary;
}

async function completeAgentTask(taskId) {
  const status = document.getElementById("agent-tasks-status");
  status.textContent = "处理中...";
  try {
    await submitJson(
      `/api/agent-tasks/${encodeURIComponent(taskId)}`,
      { status: "done" },
      "PUT"
    );
    status.textContent = "待办已标记为已处理";
    loadAgentTasks();
    loadAgentDashboard();
    loadManagementDashboard();
    loadNotifications();
    loadApplications();
  } catch (error) {
    status.textContent = `处理失败：${error.message}`;
  }
}

async function remindAgentTask(taskId) {
  const status = document.getElementById("agent-tasks-status");
  status.textContent = "发送催办中...";
  try {
    requireCurrentReviewUser();
    await submitJson(`/api/agent-tasks/${encodeURIComponent(taskId)}/remind`, {
      comment: "请尽快处理超时待办"
    });
    status.textContent = "已发送催办，并写入审计日志";
    loadAgentTasks();
    loadAgentDashboard();
    loadManagementDashboard();
    loadNotifications();
    loadApplications();
  } catch (error) {
    status.textContent = `催办失败：${error.message}`;
  }
}

function selectedManualReviewDocuments(form) {
  return Array.from(form.querySelectorAll('input[name="manualReviewDocs"]:checked')).map((item) => item.value);
}

function manualReviewRoleLabel(role) {
  const match = manualReviewRoleOptions.find(([value]) => value === role);
  return match ? match[1] : role || "";
}

function formatCurrentUser(user) {
  if (!user) return "-";
  return [
    user.name || "-",
    user.role_label || manualReviewRoleLabel(user.role) || "-",
    user.department_name || "",
    user.branch_name || ""
  ].filter(Boolean).join(" / ");
}

function setAgentTaskScope(scope) {
  agentTaskScope = scope === "all" ? "all" : "mine";
  localStorage.setItem(agentTaskScopeStorageKey, agentTaskScope);
}

function shouldScopeAgentTasksToCurrentUser() {
  return agentTaskScope !== "all";
}

function bindAgentTaskScopeFilter() {
  const select = document.getElementById("agent-task-scope-filter");
  if (!select) return;
  select.value = agentTaskScope;
  select.addEventListener("change", () => {
    setAgentTaskScope(select.value);
    loadAgentTasks();
    loadAgentDashboard();
    loadManagementDashboard();
    loadNotifications();
    loadRuleChangeRequests();
    loadApplications();
  });
}

function permissionRoleConfig(role) {
  return ((currentPermissionMatrix || {}).roles || []).find((item) => item.role === role) || null;
}

function permissionActionLabel(action) {
  const match = ((currentPermissionMatrix || {}).actions || []).find((item) => item.code === action);
  return (match && match.label) || action;
}

function taskRequiredRole(task) {
  if (task.approval_role) return task.approval_role || "";
  const taskType = task.task_type || "";
  const roles = ((currentPermissionMatrix || {}).roles || []).filter((role) => {
    return permissionItemCodes(role.task_types).includes(taskType);
  });
  if (roles.length === 1) return roles[0].role;
  const assigneeRole = task.assignee_role || "";
  const labelMatch = roles.find((role) => {
    return role.label === assigneeRole || manualReviewRoleLabel(role.role) === assigneeRole;
  });
  return labelMatch ? labelMatch.role : "";
}

function canCurrentUserHandleTask(task, action = "complete_task") {
  if (task.status && !isActionableTask(task)) {
    return { allowed: false, reason: "该待办不是未处理状态" };
  }

  if (!currentPermissionMatrix) {
    return { allowed: false, reason: "权限矩阵尚未加载" };
  }

  if (!currentReviewUser) {
    return { allowed: false, reason: "请先选择当前登录用户" };
  }

  const roleConfig = permissionRoleConfig(currentReviewUser.role);
  if (!roleConfig) {
    return { allowed: false, reason: `当前岗位未配置权限：${manualReviewRoleLabel(currentReviewUser.role)}` };
  }

  const requiredRole = taskRequiredRole(task);
  if (requiredRole && currentReviewUser.role !== requiredRole) {
    return {
      allowed: false,
      reason: `当前岗位是 ${manualReviewRoleLabel(currentReviewUser.role)}，该待办需要 ${manualReviewRoleLabel(requiredRole)}`
    };
  }

  if (!permissionItemCodes(roleConfig.actions).includes(action)) {
    return {
      allowed: false,
      reason: `当前岗位无权执行该操作：${permissionActionLabel(action)}`
    };
  }

  if (task.task_type && !permissionItemCodes(roleConfig.task_types).includes(task.task_type)) {
    return {
      allowed: false,
      reason: `当前岗位无权处理该待办类型：${taskTypeLabel(task.task_type)}`
    };
  }

  if (requiredRole && !permissionItemCodes(roleConfig.approval_roles).includes(requiredRole)) {
    return {
      allowed: false,
      reason: `当前岗位无权处理该审批角色：${manualReviewRoleLabel(requiredRole)}`
    };
  }

  return { allowed: true, reason: "" };
}

function renderTaskPermissionHint(parent, permission) {
  if (!permission || permission.allowed || !permission.reason) return;
  appendText(parent, "div", permission.reason, "task-permission-hint");
}

function setCurrentReviewUser(user) {
  currentReviewUser = user || null;
  if (currentReviewUser) localStorage.setItem(currentUserStorageKey, currentReviewUser.id);
  const status = document.getElementById("current-user-status");
  if (status) {
    status.textContent = currentReviewUser
      ? `当前会话：${formatCurrentUser(currentReviewUser)}`
      : "未选择登录用户";
  }
}

function clearSession() {
  currentSessionToken = "";
  localStorage.removeItem(sessionTokenStorageKey);
  setCurrentReviewUser(null);
}

async function loginReviewUser(userId) {
  const selectedUser = currentUsers.find((user) => user.id === userId) || currentUsers[0] || null;
  if (!selectedUser) {
    clearSession();
    return null;
  }

  const status = document.getElementById("current-user-status");
  if (status) status.textContent = `登录中：${formatCurrentUser(selectedUser)}`;
  const response = await fetch("/api/session/login", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json"
    },
    body: JSON.stringify({ user_id: selectedUser.id })
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
  currentSessionToken = data.session_token || "";
  localStorage.setItem(sessionTokenStorageKey, currentSessionToken);
  setCurrentReviewUser(data.user || selectedUser);
  return currentReviewUser;
}

async function renderCurrentUserSelector(users) {
  currentUsers = users || [];
  const select = document.getElementById("current-user-select");
  select.replaceChildren();
  currentUsers.forEach((user) => {
    const option = document.createElement("option");
    option.value = user.id;
    option.textContent = formatCurrentUser(user);
    select.appendChild(option);
  });
  const savedUserId = localStorage.getItem(currentUserStorageKey);
  await loginReviewUser(savedUserId);
  if (currentReviewUser) select.value = currentReviewUser.id;
  select.addEventListener("change", async () => {
    try {
      await loginReviewUser(select.value);
    } catch (error) {
      clearSession();
      document.getElementById("current-user-status").textContent = `登录失败：${error.message}`;
      return;
    }
    loadAgentTasks();
    loadAgentDashboard();
    loadManagementDashboard();
    loadNotifications();
    loadRuleChangeRequests();
  });
}

async function loadUsers() {
  const status = document.getElementById("current-user-status");
  if (status) status.textContent = "登录用户加载中...";
  try {
    const response = await fetch("/api/users", { headers: authHeaders({ Accept: "application/json" }) });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `HTTP ${response.status}`);
    await renderCurrentUserSelector(data.users || []);
    loadAgentTasks();
    loadAgentDashboard();
    loadManagementDashboard();
    loadNotifications();
    loadApplications();
  } catch (error) {
    clearSession();
    if (status) status.textContent = `登录用户加载失败：${error.message}`;
  }
}

function requireCurrentReviewUser() {
  if (!currentReviewUser) {
    throw new Error("请先选择当前登录用户");
  }
  if (!currentSessionToken) {
    throw new Error("当前登录会话无效，请重新选择登录用户");
  }
  return currentReviewUser;
}

async function processManualReviewTask(task, payload) {
  const status = document.getElementById("agent-tasks-status");
  status.textContent = "保存人工复核中...";
  try {
    const data = await submitJson(`/api/agent-tasks/${encodeURIComponent(task.id)}/manual-review`, payload);
    renderManualReviewFlow(data);
    status.textContent = data.next_task
      ? `人工复核已保存，已生成新待办：${data.next_task.title}`
      : `人工复核已保存：${manualReviewDecisionLabel(data.review && data.review.decision)}`;
    loadAgentTasks();
    loadReports();
    loadAgentDashboard();
    loadManagementDashboard();
    loadNotifications();
    loadApplications();
  } catch (error) {
    const suffix = String(error.message || "").includes("提交岗位") || String(error.message || "").includes("审批角色不匹配")
      ? "。后端已拒绝本次提交，并写入申请单审计日志"
      : "";
    status.textContent = `人工复核失败：${error.message}${suffix}`;
    loadExceptionTasks();
    loadNotifications();
  }
}

function renderManualReviewForm(task, container) {
  document.querySelectorAll(".manual-review-form").forEach((form) => form.remove());

  const form = document.createElement("form");
  form.className = "manual-review-form";
  appendText(form, "strong", "人工复核处理", "document-completion-title");
  if (task.approval_step_id || task.assignee_role) {
    appendKeyValues(form, [
      ["当前审批节点", task.title || "-"],
      ["处理角色", task.assignee_role || "-"],
      ["角色代码", task.approval_role || "-"]
    ]);
  }

  const reviewerLabel = document.createElement("label");
  reviewerLabel.textContent = "复核岗位（由当前登录用户决定）";
  const reviewerRoleSelect = document.createElement("select");
  reviewerRoleSelect.name = "reviewer_role";
  reviewerRoleSelect.required = true;
  manualReviewRoleOptions.forEach(([value, label]) => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    option.selected = value === ((currentReviewUser || {}).role || task.approval_role);
    reviewerRoleSelect.appendChild(option);
  });
  reviewerRoleSelect.disabled = true;
  reviewerLabel.appendChild(reviewerRoleSelect);
  form.appendChild(reviewerLabel);

  const decisionLabel = document.createElement("label");
  decisionLabel.textContent = "处理结果";
  const decisionSelect = document.createElement("select");
  decisionSelect.name = "decision";
  [
    ["approved", "通过"],
    ["rejected", "拒绝"],
    ["request_documents", "退回补材料"]
  ].forEach(([value, label]) => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    decisionSelect.appendChild(option);
  });
  decisionLabel.appendChild(decisionSelect);
  form.appendChild(decisionLabel);

  const structuredBlock = document.createElement("fieldset");
  structuredBlock.className = "structured-review-grid";
  const structuredLegend = document.createElement("legend");
  structuredLegend.textContent = "结构化复核意见";
  structuredBlock.appendChild(structuredLegend);
  structuredReviewFields.forEach((field) => {
    const fieldLabel = document.createElement("label");
    fieldLabel.textContent = field.label;
    const select = document.createElement("select");
    select.name = `structured_${field.code}`;
    select.required = true;
    field.options.forEach(([value, label]) => {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label;
      select.appendChild(option);
    });
    fieldLabel.appendChild(select);
    structuredBlock.appendChild(fieldLabel);
  });
  form.appendChild(structuredBlock);

  const commentLabel = document.createElement("label");
  commentLabel.textContent = "复核意见";
  const commentInput = document.createElement("textarea");
  commentInput.name = "comment";
  commentInput.rows = 3;
  commentInput.required = true;
  commentInput.placeholder = "填写材料真实性、征信核对、政策判断等复核意见";
  commentLabel.appendChild(commentInput);
  form.appendChild(commentLabel);

  const docsBlock = document.createElement("fieldset");
  docsBlock.className = "manual-review-documents hidden";
  const legend = document.createElement("legend");
  legend.textContent = "退回补充材料";
  docsBlock.appendChild(legend);
  documentOptions.forEach(([code, label]) => {
    const item = document.createElement("label");
    item.className = "inline-check";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.name = "manualReviewDocs";
    checkbox.value = code;
    item.appendChild(checkbox);
    item.appendChild(document.createTextNode(label));
    docsBlock.appendChild(item);
  });
  form.appendChild(docsBlock);

  decisionSelect.addEventListener("change", () => {
    docsBlock.classList.toggle("hidden", decisionSelect.value !== "request_documents");
  });

  const actions = document.createElement("div");
  actions.className = "document-completion-actions";
  const submitButton = document.createElement("button");
  submitButton.type = "submit";
  submitButton.className = "compact";
  submitButton.textContent = "保存复核";
  actions.appendChild(submitButton);

  const cancelButton = document.createElement("button");
  cancelButton.type = "button";
  cancelButton.className = "secondary compact";
  cancelButton.textContent = "取消";
  cancelButton.addEventListener("click", () => form.remove());
  actions.appendChild(cancelButton);
  form.appendChild(actions);

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    try {
      requireCurrentReviewUser();
    } catch (error) {
      document.getElementById("agent-tasks-status").textContent = `人工复核失败：${error.message}`;
      return;
    }
    const payload = {
      decision: decisionSelect.value,
      structured_opinion: buildStructuredReviewOpinion(form),
      comment: commentInput.value.trim()
    };
    if (payload.decision === "request_documents") {
      payload.requested_documents = selectedManualReviewDocuments(form);
      if (!payload.requested_documents.length) {
        document.getElementById("agent-tasks-status").textContent = "请至少选择一项退回补充材料";
        return;
      }
    }
    submitButton.disabled = true;
    try {
      await processManualReviewTask(task, payload);
    } finally {
      submitButton.disabled = false;
    }
  });

  container.appendChild(form);
}

function fileToDocumentUpload(documentCode, file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.addEventListener("load", () => {
      const dataUrl = String(reader.result || "");
      const markerIndex = dataUrl.indexOf(",");
      resolve({
        document_code: documentCode,
        file_name: file.name,
        content_type: file.type || "application/octet-stream",
        content_base64: markerIndex >= 0 ? dataUrl.slice(markerIndex + 1) : dataUrl
      });
    });
    reader.addEventListener("error", () => reject(new Error(`读取文件失败：${file.name}`)));
    reader.readAsDataURL(file);
  });
}

async function selectedCompletionUploads(form) {
  const inputs = Array.from(form.querySelectorAll(".document-completion-file"));
  const uploads = [];
  for (const input of inputs) {
    const file = input.files && input.files[0];
    if (file) {
      uploads.push(await fileToDocumentUpload(input.dataset.documentCode, file));
    }
  }
  return uploads;
}

async function resubmitDocumentTask(task, documentUploads) {
  const status = document.getElementById("agent-tasks-status");
  const uploads = Array.isArray(documentUploads) ? documentUploads.filter(Boolean) : [];
  if (!uploads.length) {
    status.textContent = "请先选择已补充材料文件";
    return;
  }

  status.textContent = "重新初审中...";
  try {
    requireCurrentReviewUser();
    const data = await submitJson(`/api/agent-tasks/${encodeURIComponent(task.id)}/resubmit-documents`, {
      document_uploads: uploads
    });
    renderDocumentResubmissionFlow(data);
    if (!data.resubmitted) {
      status.textContent = `材料核验未通过：${documentVerificationSummary(data.document_verification)}`;
      loadAgentTasks();
      loadAgentDashboard();
      loadManagementDashboard();
      loadNotifications();
      loadApplications();
      return;
    }

    renderResult(loanFeatureConfig, data.result);
    const verificationText = documentVerificationSummary(data.document_verification);
    status.textContent = data.next_task
      ? `重新初审完成，${verificationText}，已生成新待办：${data.next_task.title}`
      : `重新初审完成，${verificationText}，当前申请无需新待办`;
    loadReports();
    loadAgentTasks();
    loadAgentDashboard();
    loadManagementDashboard();
    loadNotifications();
    loadApplications();
  } catch (error) {
    status.textContent = `重新初审失败：${error.message}`;
    loadExceptionTasks();
    loadNotifications();
  }
}

function renderDocumentCompletionForm(task, container) {
  const requested = (task.requested_documents || []).filter((item) => item.code);
  const status = document.getElementById("agent-tasks-status");
  if (!requested.length) {
    status.textContent = "没有可补充的材料";
    return;
  }

  document.querySelectorAll(".document-completion-form").forEach((form) => form.remove());

  const form = document.createElement("form");
  form.className = "document-completion-form";
  appendText(form, "strong", "上传已补充材料", "document-completion-title");

  const options = document.createElement("div");
  options.className = "document-completion-options";
  requested.forEach((documentItem) => {
    const label = document.createElement("label");
    label.className = "document-upload-field";
    appendText(label, "span", documentItem.label || documentItem.code);

    const input = document.createElement("input");
    input.type = "file";
    input.className = "document-completion-file";
    input.dataset.documentCode = documentItem.code;
    input.accept = ".pdf,.jpg,.jpeg,.png,.csv,application/pdf,image/jpeg,image/png,text/csv";
    label.appendChild(input);
    options.appendChild(label);
  });
  form.appendChild(options);

  const actions = document.createElement("div");
  actions.className = "document-completion-actions";

  const submitButton = document.createElement("button");
  submitButton.type = "submit";
  submitButton.className = "compact";
  submitButton.textContent = "确认上传并重审";
  actions.appendChild(submitButton);

  const cancelButton = document.createElement("button");
  cancelButton.type = "button";
  cancelButton.className = "secondary compact";
  cancelButton.textContent = "取消";
  cancelButton.addEventListener("click", () => form.remove());
  actions.appendChild(cancelButton);
  form.appendChild(actions);

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    submitButton.disabled = true;
    try {
      await resubmitDocumentTask(task, await selectedCompletionUploads(form));
    } finally {
      submitButton.disabled = false;
    }
  });

  container.appendChild(form);
}

function notificationStatusLabel(status) {
  if (status === "pending" || status === "unread") return "待处理";
  if (status === "read") return "已读";
  if (status === "reminded") return "已催办";
  if (status === "closed") return "已关闭";
  return status || "-";
}

function notificationTypeLabel(type) {
  const labels = {
    task_overdue: "待办超时",
    task_reminded: "待办催办",
    permission_denied: "权限拒绝",
    approval_role_mismatch: "审批角色不匹配",
    exception_created: "异常任务"
  };
  return labels[type] || type || "-";
}

function notificationSeverityLabel(severity) {
  if (severity === "critical") return "严重";
  if (severity === "high") return "高";
  if (severity === "warning") return "提醒";
  return severity || "普通";
}

async function markNotificationRead(notificationId) {
  const status = document.getElementById("notifications-status");
  status.textContent = "标记已读中...";
  try {
    requireCurrentReviewUser();
    await submitJson(`/api/notifications/${encodeURIComponent(notificationId)}/read`, {});
    status.textContent = "通知已标记为已读";
    loadNotifications();
  } catch (error) {
    status.textContent = `标记已读失败：${error.message}`;
  }
}

async function closeNotification(notificationId) {
  const status = document.getElementById("notifications-status");
  status.textContent = "关闭通知中...";
  try {
    requireCurrentReviewUser();
    await submitJson(`/api/notifications/${encodeURIComponent(notificationId)}/close`, {});
    status.textContent = "通知已关闭";
    loadNotifications();
  } catch (error) {
    status.textContent = `关闭通知失败：${error.message}`;
  }
}

function openNotificationTarget(notification) {
  if (notification.application_id) {
    loadApplicationDetail(notification.application_id);
    document.getElementById("applications-title").scrollIntoView({ behavior: "smooth", block: "start" });
    return;
  }
  if (notification.report_id) {
    loadReportDetail(notification.report_id);
    document.getElementById("reports-title").scrollIntoView({ behavior: "smooth", block: "start" });
    return;
  }
  if (notification.task_id) {
    document.getElementById("agent-tasks-title").scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

function renderNotifications(notifications) {
  const list = document.getElementById("notifications-list");
  list.replaceChildren();

  if (!notifications.length) {
    list.textContent = "暂无通知";
    return;
  }

  const table = document.createElement("table");
  table.innerHTML = `
    <thead>
      <tr>
        <th>时间</th>
        <th>类型</th>
        <th>级别</th>
        <th>状态</th>
        <th>处理岗位</th>
        <th>催办次数</th>
        <th>标题</th>
        <th>详情</th>
        <th>关联对象</th>
        <th>操作</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;

  const body = table.querySelector("tbody");
  notifications.forEach((notification) => {
    const row = document.createElement("tr");
    if (notification.status === "pending" || notification.status === "unread") row.className = "notification-unread";
    const reminderSummary = notification.reminder_count
      ? `${notification.reminder_count} 次｜${notification.last_reminded_by || "-"}`
      : "0 次";
    [
      notification.created_at,
      notificationTypeLabel(notification.type),
      notificationSeverityLabel(notification.severity),
      notificationStatusLabel(notification.status),
      notification.assignee_role || "-",
      reminderSummary
    ].forEach((value, index) => {
      const cell = document.createElement("td");
      if (index === 2) {
        appendText(cell, "span", value || "-", `notification-severity severity-${notification.severity || "normal"}`);
      } else {
        cell.textContent = value || "-";
      }
      row.appendChild(cell);
    });
    appendText(row, "td", notification.title || "-");
    appendText(row, "td", notification.detail || "-");
    appendText(
      row,
      "td",
      [notification.application_id, notification.report_id, notification.task_id].filter(Boolean).join(" / ") || "-"
    );

    const actionCell = document.createElement("td");
    actionCell.className = "task-actions";
    if (notification.application_id || notification.report_id || notification.task_id) {
      const openButton = document.createElement("button");
      openButton.type = "button";
      openButton.className = "secondary compact";
      openButton.textContent = "查看";
      openButton.addEventListener("click", () => openNotificationTarget(notification));
      actionCell.appendChild(openButton);
    }
    if (notification.status === "pending" || notification.status === "unread") {
      const readButton = document.createElement("button");
      readButton.type = "button";
      readButton.className = "secondary compact";
      readButton.textContent = "标记已读";
      readButton.addEventListener("click", () => markNotificationRead(notification.id));
      actionCell.appendChild(readButton);
    }
    if (notification.status !== "closed") {
      const closeButton = document.createElement("button");
      closeButton.type = "button";
      closeButton.className = "secondary compact";
      closeButton.textContent = "关闭";
      closeButton.addEventListener("click", () => closeNotification(notification.id));
      actionCell.appendChild(closeButton);
    }
    row.appendChild(actionCell);
    body.appendChild(row);
  });

  list.appendChild(table);
}

async function loadNotifications() {
  const list = document.getElementById("notifications-list");
  const status = document.getElementById("notifications-status");
  const filter = document.getElementById("notification-status-filter").value;
  list.textContent = "通知加载中...";
  status.textContent = "";
  const params = new URLSearchParams();
  if (filter) params.set("status", filter);
  if (currentReviewUser && currentReviewUser.role) {
    params.set("reviewer_role", currentReviewUser.role);
  }
  try {
    const response = await fetch(`/api/notifications?${params.toString()}`, {
      headers: authHeaders({ Accept: "application/json" })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    renderNotifications(data.notifications || []);
    status.textContent = `共 ${data.notifications.length} 条`;
  } catch (error) {
    list.textContent = "通知加载失败";
    status.textContent = error.message;
  }
}

function exceptionTaskStatusLabel(status) {
  if (status === "open") return "未处理";
  if (status === "retried") return "已重试";
  if (status === "ignored") return "已忽略";
  if (status === "escalated") return "已转人工";
  return status || "-";
}

function exceptionTaskTypeLabel(type) {
  const labels = {
    csv_parse_failed: "CSV 解析失败",
    material_parse_failed: "材料解析失败",
    ollama_failed: "Ollama 调用失败",
    rule_config_error: "规则配置错误",
    review_submit_failed: "复核提交失败",
    loan_review_failed: "贷款初审失败",
    post_loan_monitor_failed: "贷后监控失败"
  };
  return labels[type] || type || "-";
}

async function handleExceptionTask(task, action) {
  const status = document.getElementById("exception-tasks-status");
  try {
    requireCurrentReviewUser();
  } catch (error) {
    status.textContent = `异常任务处理失败：${error.message}`;
    return;
  }

  const actionLabel = action === "retry" ? "重试" : action === "ignore" ? "忽略" : "转人工";
  status.textContent = `${actionLabel}异常任务中...`;
  try {
    await submitJson(`/api/exception-tasks/${encodeURIComponent(task.id)}/${action}`, {
      comment: `${actionLabel}：${task.title || task.exception_type || "-"}`
    });
    status.textContent = `异常任务已${actionLabel}`;
    loadExceptionTasks();
    loadNotifications();
  } catch (error) {
    status.textContent = `异常任务处理失败：${error.message}`;
  }
}

function renderExceptionTasks(tasks) {
  const list = document.getElementById("exception-tasks-list");
  list.replaceChildren();

  if (!tasks.length) {
    list.textContent = "暂无异常任务";
    return;
  }

  const table = document.createElement("table");
  table.innerHTML = `
    <thead>
      <tr>
        <th>发生时间</th>
        <th>异常类型</th>
        <th>来源</th>
        <th>状态</th>
        <th>报告/待办</th>
        <th>失败原因</th>
        <th>处理记录</th>
        <th>操作</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;

  const body = table.querySelector("tbody");
  tasks.forEach((task) => {
    const row = document.createElement("tr");
    [
      task.created_at,
      exceptionTaskTypeLabel(task.exception_type),
      task.source,
      exceptionTaskStatusLabel(task.status),
      [task.report_id, task.related_task_id].filter(Boolean).join(" / ") || "-",
      task.detail,
      task.last_action && task.last_action.action
        ? `${exceptionTaskStatusLabel(task.last_action.action)}｜${task.last_action.actor || "-"}｜${task.last_action.comment || "-"}`
        : "-"
    ].forEach((value) => appendText(row, "td", value || "-"));

    const actionCell = document.createElement("td");
    actionCell.className = "task-actions";
    if (task.status === "open") {
      [
        ["retry", "重试"],
        ["ignore", "忽略"],
        ["escalate", "转人工"]
      ].forEach(([action, label]) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = action === "ignore" ? "secondary compact" : "compact";
        button.textContent = label;
        if (action === "retry" && task.retryable === false) {
          button.disabled = true;
          button.classList.add("task-action-disabled");
          button.title = "该异常不可重试";
        } else {
          button.addEventListener("click", () => handleExceptionTask(task, action));
        }
        actionCell.appendChild(button);
      });
    } else {
      appendText(actionCell, "span", "已处理");
    }
    row.appendChild(actionCell);
    body.appendChild(row);
  });
  list.appendChild(table);
}

async function loadExceptionTasks() {
  const list = document.getElementById("exception-tasks-list");
  const status = document.getElementById("exception-tasks-status");
  const filter = document.getElementById("exception-task-status-filter").value;
  list.textContent = "异常任务加载中...";
  status.textContent = "";
  const params = new URLSearchParams();
  if (filter) params.set("status", filter);
  try {
    const response = await fetch(`/api/exception-tasks?${params.toString()}`, {
      headers: authHeaders({ Accept: "application/json" })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    renderExceptionTasks(data.exception_tasks || []);
  } catch (error) {
    list.textContent = `异常任务加载失败：${error.message}`;
  }
}

function renderAgentTasks(tasks) {
  const list = document.getElementById("agent-tasks-list");
  list.replaceChildren();

  if (!tasks.length) {
    list.textContent = "暂无待办";
    return;
  }

  const table = document.createElement("table");
  table.innerHTML = `
    <thead>
      <tr>
        <th>生成时间</th>
        <th>截止时间</th>
        <th>客户</th>
        <th>待办类型</th>
        <th>处理状态</th>
        <th>申请状态</th>
        <th>风险等级</th>
        <th>处理要求</th>
        <th>派发原因</th>
        <th>操作</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;

  const body = table.querySelector("tbody");
  tasks.forEach((task) => {
    const row = document.createElement("tr");
    if (task.status === "overdue") row.className = "task-overdue";
    const actionPermissions = [];
    [
      task.created_at,
      task.due_at,
      maskSensitiveValue(task.customer_name, "customer_name"),
      taskTypeLabel(task.task_type),
      taskStatusLabel(task.status),
      task.status_label || task.application_status
    ].forEach((value) => appendText(row, "td", value || "-"));

    const riskCell = document.createElement("td");
    appendText(riskCell, "span", task.risk_level || "-", `risk-badge ${riskClass(task.risk_level)}`);
    row.appendChild(riskCell);

    appendText(row, "td", summarizeTask(task));
    appendText(row, "td", task.dispatch_reason || (task.dispatch_explanation || {}).summary || "-");

    const actionCell = document.createElement("td");
    actionCell.className = "task-actions";
    const detailButton = document.createElement("button");
    detailButton.type = "button";
    detailButton.className = "secondary compact";
    detailButton.textContent = "查看报告";
    detailButton.addEventListener("click", () => {
      loadReportDetail(task.report_id);
      document.getElementById("reports-title").scrollIntoView({ behavior: "smooth", block: "start" });
    });
    actionCell.appendChild(detailButton);

    if (isActionableTask(task) && task.task_type === "document_request") {
      const permission = canCurrentUserHandleTask(task, "resubmit_documents");
      actionPermissions.push(permission);
      const resubmitButton = document.createElement("button");
      resubmitButton.type = "button";
      resubmitButton.className = "secondary compact";
      resubmitButton.textContent = "补充材料";
      resubmitButton.disabled = !permission.allowed;
      if (permission.allowed) {
        resubmitButton.addEventListener("click", () => renderDocumentCompletionForm(task, actionCell));
      } else {
        resubmitButton.classList.add("task-action-disabled");
        resubmitButton.title = permission.reason;
      }
      actionCell.appendChild(resubmitButton);
    }

    if (isActionableTask(task) && task.task_type === "manual_review") {
      const permission = canCurrentUserHandleTask(task, "manual_review");
      actionPermissions.push(permission);
      const reviewButton = document.createElement("button");
      reviewButton.type = "button";
      reviewButton.className = "secondary compact";
      reviewButton.textContent = "人工复核";
      reviewButton.disabled = !permission.allowed;
      if (permission.allowed) {
        reviewButton.addEventListener("click", () => renderManualReviewForm(task, actionCell));
      } else {
        reviewButton.classList.add("task-action-disabled");
        reviewButton.title = permission.reason;
      }
      actionCell.appendChild(reviewButton);
    }

    if (task.status === "overdue") {
      const permission = canCurrentUserHandleTask(task, "remind_task");
      actionPermissions.push(permission);
      const remindButton = document.createElement("button");
      remindButton.type = "button";
      remindButton.className = "secondary compact";
      remindButton.textContent = "发送催办";
      remindButton.disabled = !permission.allowed;
      if (permission.allowed) {
        remindButton.addEventListener("click", () => remindAgentTask(task.id));
      } else {
        remindButton.classList.add("task-action-disabled");
        remindButton.title = permission.reason;
      }
      actionCell.appendChild(remindButton);
    }

    const permission = canCurrentUserHandleTask(task, "complete_task");
    actionPermissions.push(permission);
    const completeButton = document.createElement("button");
    completeButton.type = "button";
    completeButton.className = "secondary compact";
    completeButton.textContent = task.status === "done" ? "已处理" : "标记已处理";
    completeButton.disabled = task.status === "done" || !permission.allowed;
    if (!completeButton.disabled) {
      completeButton.addEventListener("click", () => completeAgentTask(task.id));
    } else if (task.status !== "done" && !permission.allowed) {
      completeButton.classList.add("task-action-disabled");
      completeButton.title = permission.reason;
    }
    actionCell.appendChild(completeButton);
    if (isActionableTask(task)) renderTaskPermissionHint(actionCell, actionPermissions.find((item) => !item.allowed));
    row.appendChild(actionCell);
    body.appendChild(row);
  });

  list.appendChild(table);
}

async function loadAgentTasks() {
  const statusFilter = document.getElementById("agent-task-status-filter").value;
  const status = document.getElementById("agent-tasks-status");
  const list = document.getElementById("agent-tasks-list");
  const params = new URLSearchParams();
  if (statusFilter) params.set("status", statusFilter);
  if (shouldScopeAgentTasksToCurrentUser() && currentReviewUser && currentReviewUser.role) {
    params.set("reviewer_role", currentReviewUser.role);
  }

  status.textContent = "加载中...";
  try {
    if (!currentPermissionMatrix) {
      await loadPermissionMatrix(true);
    }
    const response = await fetch(`/api/agent-tasks?${params.toString()}`, {
      headers: authHeaders({ Accept: "application/json" })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    renderAgentTasks(data.tasks || []);
    const scopeLabel = shouldScopeAgentTasksToCurrentUser() ? "我的待办" : "全部待办";
    status.textContent = currentReviewUser
      ? `${scopeLabel}｜${formatCurrentUser(currentReviewUser)}｜共 ${data.tasks.length} 条`
      : `${scopeLabel}｜共 ${data.tasks.length} 条`;
  } catch (error) {
    list.textContent = "待办加载失败";
    status.textContent = error.message;
  }
}

function reportTypeLabel(type) {
  if (type === "loan_review") return "贷款初审";
  if (type === "post_loan_monitor") return "贷后监控";
  return type || "";
}

async function loadReports() {
  const type = document.getElementById("report-type-filter").value;
  const riskLevel = document.getElementById("report-risk-filter").value;
  const status = document.getElementById("reports-status");
  const list = document.getElementById("reports-list");

  const params = new URLSearchParams();
  if (type) params.set("type", type);
  if (riskLevel) params.set("risk_level", riskLevel);

  status.textContent = "加载中...";
  try {
    const response = await fetch(`/api/reports?${params.toString()}`, {
      headers: authHeaders({ Accept: "application/json" })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    renderReports(data.reports || []);
    status.textContent = `共 ${data.reports.length} 条`;
  } catch (error) {
    list.textContent = "报告记录加载失败";
    status.textContent = error.message;
  }
}

function renderReports(reports) {
  const list = document.getElementById("reports-list");
  list.replaceChildren();

  if (!reports.length) {
    list.textContent = "暂无报告记录";
    return;
  }

  const table = document.createElement("table");
  table.innerHTML = `
    <thead>
      <tr>
        <th>时间</th>
        <th>类型</th>
        <th>客户</th>
        <th>风险等级</th>
        <th>建议</th>
        <th>操作</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;

  const body = table.querySelector("tbody");
  reports.forEach((report) => {
    const row = document.createElement("tr");
    [report.created_at, reportTypeLabel(report.type), maskSensitiveValue(report.customer_name, "customer_name"), report.risk_level, report.recommendation].forEach((value) => {
      const cell = document.createElement("td");
      cell.textContent = maskSensitiveText(value || "");
      row.appendChild(cell);
    });

    const actionCell = document.createElement("td");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "secondary compact";
    button.textContent = "查看";
    button.addEventListener("click", () => loadReportDetail(report.id));
    actionCell.appendChild(button);
    row.appendChild(actionCell);
    body.appendChild(row);
  });

  list.appendChild(table);
}

function renderDocumentUploadRecords(container, uploads) {
  container.replaceChildren();
  if (!uploads.length) {
    container.textContent = "暂无上传记录";
    return;
  }

  const table = document.createElement("table");
  table.innerHTML = `
    <thead>
      <tr>
        <th>上传时间</th>
        <th>材料代码</th>
        <th>文件名</th>
        <th>大小</th>
        <th>任务编号</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;

  const body = table.querySelector("tbody");
  uploads.forEach((upload) => {
    const row = document.createElement("tr");
    [
      upload.created_at,
      upload.document_code,
      upload.file_name,
      formatFileSize(upload.size_bytes),
      upload.task_id
    ].forEach((value) => appendText(row, "td", value || "-"));
    body.appendChild(row);
  });
  container.appendChild(table);
}

async function loadReportDocumentUploads(record, container) {
  const input = record.input || {};
  const reportId = input.source_report_id || record.id;
  try {
    const response = await fetch(`/api/document-uploads?report_id=${encodeURIComponent(reportId)}`, {
      headers: authHeaders({ Accept: "application/json" })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    renderDocumentUploadRecords(container, data.uploads || []);
  } catch (error) {
    container.textContent = `材料上传记录加载失败：${error.message}`;
  }
}

function renderManualReviewRecords(container, reviews) {
  container.replaceChildren();
  if (!reviews.length) {
    container.textContent = "暂无人工复核记录";
    return;
  }

  const table = document.createElement("table");
  table.innerHTML = `
    <thead>
      <tr>
        <th>复核时间</th>
        <th>审批节点</th>
        <th>复核人</th>
        <th>结论</th>
        <th>结构化复核</th>
        <th>意见</th>
        <th>退回材料</th>
      </tr>
    </thead>
    <tbody></tbody>
  `;

  const body = table.querySelector("tbody");
  reviews.forEach((review) => {
    const row = document.createElement("tr");
    [
      review.created_at,
      review.approval_role_label || review.approval_step_id
        ? `${review.approval_role_label || "-"} / ${review.approval_role || review.approval_step_id || "-"}`
        : "-",
      review.reviewer,
      manualReviewDecisionLabel(review.decision),
    ].forEach((value) => appendText(row, "td", value || "-"));
    const structuredCell = document.createElement("td");
    renderStructuredReviewOpinion(structuredCell, review.structured_opinion || {});
    row.appendChild(structuredCell);
    [
      review.comment,
      (review.requested_documents || []).join("、")
    ].forEach((value) => appendText(row, "td", value || "-"));
    body.appendChild(row);
  });
  container.appendChild(table);
}

async function loadReportManualReviews(record, container) {
  try {
    const response = await fetch(`/api/manual-reviews?report_id=${encodeURIComponent(record.id)}`, {
      headers: authHeaders({ Accept: "application/json" })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    renderManualReviewRecords(container, data.reviews || []);
  } catch (error) {
    container.textContent = `人工复核记录加载失败：${error.message}`;
  }
}

function timelineEventTypeLabel(type) {
  if (type === "report_created") return "报告";
  if (type === "task_created") return "待办";
  if (type === "task_done") return "完成";
  if (type === "document_uploaded") return "材料";
  if (type === "manual_review") return "复核";
  return type || "事件";
}

function renderApplicationTimeline(container, data) {
  const timeline = data.timeline || [];
  const application = data.application || {};
  container.replaceChildren();

  const shell = document.createElement("div");
  shell.className = "application-timeline";
  appendKeyValues(shell, [
    ["根申请报告", application.root_report_id],
    ["当前报告", application.current_report_id],
    ["当前状态", application.current_status_label || application.current_status],
    ["当前风险", application.current_risk_level],
    ["报告数量", (data.reports || []).length],
    ["待办数量", (data.tasks || []).length]
  ]);

  const list = document.createElement("ol");
  list.className = "timeline-list";
  if (!timeline.length) {
    appendText(list, "li", "暂无申请流转记录", "timeline-item");
  } else {
    timeline.forEach((event) => {
      const item = document.createElement("li");
      item.className = `timeline-item timeline-${event.event_type || "event"}`;

      const meta = document.createElement("div");
      meta.className = "timeline-item-meta";
      appendText(meta, "strong", event.title || timelineEventTypeLabel(event.event_type));
      appendText(meta, "span", event.time || "-");
      item.appendChild(meta);

      appendText(item, "div", event.detail || "-", "timeline-item-detail");

      const tags = document.createElement("div");
      tags.className = "timeline-tags";
      appendText(tags, "span", timelineEventTypeLabel(event.event_type), "timeline-tag");
      if (event.status) appendText(tags, "span", event.status, "timeline-tag");
      if (event.report_id) appendText(tags, "span", `报告 ${event.report_id}`, "timeline-tag");
      if (event.task_id) appendText(tags, "span", `待办 ${event.task_id}`, "timeline-tag");
      item.appendChild(tags);
      list.appendChild(item);
    });
  }

  shell.appendChild(list);
  container.appendChild(shell);
}

async function loadApplicationTimeline(reportId, container) {
  try {
    const response = await fetch(`/api/applications/${encodeURIComponent(reportId)}/timeline`, {
      headers: authHeaders({ Accept: "application/json" })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    renderApplicationTimeline(container, data);
  } catch (error) {
    container.textContent = `申请时间线加载失败：${error.message}`;
  }
}

function renderBusinessReportDetail(record) {
  const target = document.getElementById("report-detail");
  const raw = document.getElementById("report-raw-json");
  const result = record.result || {};
  const risk = result.risk_result || {};
  const decision = result.agent_decision || {};
  const agentConfidence = result.agent_confidence || risk.agent_confidence || {};
  const locked = result.locked_conclusion || record.locked_conclusion || {};
  const statement = result.statement_summary || {};
  const loan = result.loan_metrics || {};
  const credit = result.credit_summary || {};
  const repayment = result.repayment_summary || {};
  const auditTrail = Array.isArray(result.audit_trail) ? result.audit_trail : [];
  const documentVerification = result.document_verification || {};
  const ruleVersion = result.rule_version || record.rule_version || {
    id: record.rule_version_id,
    version_number: record.rule_version_number
  };
  const approvalPolicyVersion = result.approval_policy_version || record.approval_policy_version || {
    id: record.approval_policy_version_id,
    version_number: record.approval_policy_version_number
  };
  const approvalFlow = decision.approval_flow || (decision.review_task || {}).approval_flow || {};

  target.replaceChildren();
  raw.textContent = JSON.stringify(maskSensitiveObject(record), null, 2);
  raw.classList.add("hidden");
  document.getElementById("toggle-report-json").textContent = "查看 JSON";

  const metaCard = createDetailCard("基本信息");
  appendKeyValues(metaCard, [
    ["报告编号", record.id],
    ["报告类型", reportTypeLabel(record.type)],
    ["生成时间", record.created_at],
    ["客户姓名", maskSensitiveValue(record.customer_name || (result.customer || {}).name, "customer_name")],
    ["风险等级", record.risk_level],
    ["处理建议", record.recommendation],
    ["规则版本", formatRuleVersionLabel(ruleVersion)],
    ["审批策略版本", formatRuleVersionLabel(approvalPolicyVersion)]
  ]);
  target.appendChild(metaCard);

  const conclusionCard = createDetailCard("核心结论");
  const badge = appendText(conclusionCard, "strong", locked.risk_level || record.risk_level || "未评定", `risk-badge ${riskClass(locked.risk_level || record.risk_level)}`);
  badge.classList.add("detail-risk");
  appendKeyValues(conclusionCard, [
    ["申请状态", decision.status_label || decision.application_status || "-"],
    ["风险总分", formatRiskScore(risk.risk_score)],
    ["处理建议", locked.recommendation || record.recommendation]
  ]);
  if (decision.next_action) {
    appendText(conclusionCard, "div", `下一步：${decision.next_action}`, "agent-next-action");
  }
  appendAgentConfidence(conclusionCard, agentConfidence);
  if ((decision.requested_documents || []).length) {
    appendText(conclusionCard, "div", "需补充材料", "detail-subtitle");
    appendList(conclusionCard, decision.requested_documents.map((item) => item.label || item.code));
  }
  if (decision.review_task) {
    appendText(conclusionCard, "div", "人工复核待办", "detail-subtitle");
    appendKeyValues(conclusionCard, [
      ["处理人", decision.review_task.assignee_role],
      ["期限", `${decision.review_task.due_in_business_days || 0} 个工作日`],
      ["优先级", decision.review_task.priority]
    ]);
  }
  appendText(conclusionCard, "div", "触发规则", "detail-subtitle");
  appendList(conclusionCard, locked.triggered_rules || risk.triggered_rules || []);
  renderApprovalFlow(conclusionCard, approvalFlow);
  target.appendChild(conclusionCard);

  if (Array.isArray(documentVerification.items) && documentVerification.items.length) {
    const verificationCard = createDetailCard("材料规格核验");
    renderDocumentVerification(verificationCard, documentVerification, false);
    target.appendChild(verificationCard);
  }

  if (record.type === "loan_review") {
    const timelineCard = createDetailCard("申请时间线");
    const timelineBox = document.createElement("div");
    timelineBox.className = "application-timeline-box";
    timelineBox.textContent = "加载中...";
    timelineCard.appendChild(timelineBox);
    target.appendChild(timelineCard);
    loadApplicationTimeline(record.id, timelineBox);

    const uploadCard = createDetailCard("材料上传记录");
    const uploadBox = document.createElement("div");
    uploadBox.className = "upload-record-table";
    uploadBox.textContent = "加载中...";
    uploadCard.appendChild(uploadBox);
    target.appendChild(uploadCard);
    loadReportDocumentUploads(record, uploadBox);

    const reviewCard = createDetailCard("人工复核记录");
    const reviewBox = document.createElement("div");
    reviewBox.className = "manual-review-table";
    reviewBox.textContent = "加载中...";
    reviewCard.appendChild(reviewBox);
    target.appendChild(reviewCard);
    loadReportManualReviews(record, reviewBox);
  }

  if (auditTrail.length) {
    const auditCard = createDetailCard("Agent 执行轨迹");
    const auditBox = document.createElement("div");
    auditBox.className = "audit-trail";
    renderAuditTrail(auditBox, auditTrail);
    auditCard.appendChild(auditBox);
    target.appendChild(auditCard);
  }

  const dataCard = createDetailCard("数据摘要");
  const dataItems = [
    ["流水交易笔数", statement.transactions_count || 0],
    ["覆盖月份", statement.months_count || 0],
    ["月均收入", `${formatMoney(statement.avg_monthly_income)} 元`],
    ["月均支出", `${formatMoney(statement.avg_monthly_expense)} 元`],
    ["月均结余", `${formatMoney(statement.avg_monthly_balance)} 元`]
  ];
  if (record.type === "loan_review") {
    dataItems.push(
      ["预计月供", `${formatMoney(loan.monthly_payment)} 元`],
      ["月供收入比", formatPercent(loan.payment_to_income_ratio)],
      ["负债收入比", formatPercent(loan.debt_to_income_ratio)],
      ["总利息", `${formatMoney(loan.total_interest)} 元`],
      ["征信评分", `${credit.score || 0} 分`],
      ["近 24 个月逾期", `${credit.overdue_count_24m || 0} 次`],
      ["当前贷款笔数", `${credit.active_loan_count || 0} 笔`],
      ["信用卡使用率", formatPercent(credit.credit_card_utilization)],
      ["近 3 个月查询", `${credit.inquiry_count_3m || 0} 次`],
      ["司法执行记录", credit.has_enforcement_record ? "有" : "无"]
    );
  } else {
    dataItems.push(
      ["最大逾期天数", `${repayment.max_overdue_days || 0} 天`],
      ["逾期次数", `${repayment.overdue_count || 0} 次`],
      ["借贷/还款类交易", `${statement.lending_related_count || 0} 笔`],
      ["收入下降比例", formatPercent(statement.income_decline_ratio)]
    );
  }
  appendKeyValues(dataCard, dataItems);
  target.appendChild(dataCard);

  const ruleCard = createDetailCard("规则解释");
  const ruleTable = document.createElement("div");
  ruleTable.className = "rule-table";
  renderRuleEvaluations(ruleTable, risk.rule_evaluations || []);
  ruleCard.appendChild(ruleTable);
  target.appendChild(ruleCard);

  const traceabilityCard = createDetailCard("风险追溯");
  const traceabilityTable = document.createElement("div");
  traceabilityTable.className = "risk-traceability";
  renderRiskTraceability(traceabilityTable, risk.risk_traceability || [], ruleVersion);
  traceabilityCard.appendChild(traceabilityTable);
  target.appendChild(traceabilityCard);

  const reportCard = createDetailCard("报告正文");
  const reportText = document.createElement("pre");
  reportText.className = "report-text detail-report-text";
  reportText.textContent = maskSensitiveText(result.report || "暂无报告正文");
  reportCard.appendChild(reportText);
  target.appendChild(reportCard);
}

async function loadReportDetail(reportId) {
  const detail = document.getElementById("report-detail");
  const raw = document.getElementById("report-raw-json");
  const downloadButton = document.getElementById("download-report");
  const toggleButton = document.getElementById("toggle-report-json");
  detail.textContent = "加载中...";
  raw.textContent = "";
  raw.classList.add("hidden");
  downloadButton.disabled = true;
  toggleButton.disabled = true;
  selectedReport = null;

  try {
    const response = await fetch(`/api/reports/${encodeURIComponent(reportId)}`, {
      headers: authHeaders({ Accept: "application/json" })
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || `HTTP ${response.status}`);
    }
    selectedReport = data;
    renderBusinessReportDetail(data);
    downloadButton.disabled = false;
    toggleButton.disabled = false;
  } catch (error) {
    detail.textContent = `报告详情加载失败：${error.message}`;
  }
}

function toggleReportJson() {
  const raw = document.getElementById("report-raw-json");
  const button = document.getElementById("toggle-report-json");
  raw.classList.toggle("hidden");
  button.textContent = raw.classList.contains("hidden") ? "查看 JSON" : "隐藏 JSON";
}

function downloadSelectedReport() {
  if (!selectedReport) return;

  const blob = new Blob([JSON.stringify(maskSensitiveObject(selectedReport), null, 2)], {
    type: "application/json;charset=utf-8"
  });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${selectedReport.id}.json`;
  link.click();
  URL.revokeObjectURL(url);
}

function bindFeature(config) {
  const form = document.getElementById(config.formId);
  const sampleButton = document.getElementById(config.sampleButtonId);
  const status = document.getElementById(config.statusId);

  sampleButton.addEventListener("click", () => {
    fillForm(form, config.sample);
    if (config.afterFillSample) config.afterFillSample();
    status.textContent = "已填入示例数据";
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const submitButton = form.querySelector('button[type="submit"]');

    submitButton.disabled = true;
    status.textContent = "提交中...";

    try {
      const payload = config.buildPayload(form);
      const data = await submitJson(config.endpoint, payload);
      renderResult(config, data);
      status.textContent = data.report_record
        ? `提交成功，已保存：${data.report_record.id}`
        : "提交成功";
      if (data.llm_error) {
        status.textContent += "；Ollama 未连接，已使用模板报告";
      }
      loadReports();
      loadDecisionReplayOptions();
      loadAgentTasks();
      loadAgentDashboard();
      loadManagementDashboard();
      loadNotifications();
      loadApplications();
    } catch (error) {
      status.textContent = `提交失败：${error.message}`;
      loadExceptionTasks();
      loadNotifications();
    } finally {
      submitButton.disabled = false;
    }
  });
}

const loanFeatureConfig = {
  formId: "loan-review-form",
  sampleButtonId: "fill-loan-sample",
  statusId: "loan-status",
  riskId: "loan-risk-level",
  scoreId: "loan-risk-score",
  confidenceId: "loan-agent-confidence",
  decisionId: "loan-agent-decision",
  auditId: "loan-audit-trail",
  summaryId: "loan-statement-summary",
  metricsId: "loan-metrics-summary",
  rulesId: "loan-triggered-rules",
  evaluationsId: "loan-rule-evaluations",
  traceabilityId: "loan-risk-traceability",
  reportId: "loan-report-text",
  endpoint: "/api/loan-review",
  sample: loanSample,
  buildPayload: buildLoanPayload
};

bindFeature(loanFeatureConfig);

bindFeature({
  formId: "post-loan-monitor-form",
  sampleButtonId: "fill-monitor-sample",
  statusId: "monitor-status",
  riskId: "monitor-risk-level",
  scoreId: "monitor-risk-score",
  summaryId: "monitor-statement-summary",
  rulesId: "monitor-triggered-rules",
  evaluationsId: "monitor-rule-evaluations",
  reportId: "monitor-report-text",
  endpoint: "/api/post-loan-monitor",
  sample: monitorSample,
  afterFillSample: fillWarningRepayments,
  buildPayload: buildMonitorPayload
});

document.getElementById("refresh-reports").addEventListener("click", loadReports);
document.getElementById("report-type-filter").addEventListener("change", loadReports);
document.getElementById("report-risk-filter").addEventListener("change", loadReports);
document.getElementById("refresh-decision-replay-options").addEventListener("click", loadDecisionReplayOptions);
document.getElementById("run-decision-replay").addEventListener("click", runDecisionReplay);
document.getElementById("run-decision-replay-batch").addEventListener("click", runDecisionReplayBatch);
document.getElementById("refresh-agent-dashboard").addEventListener("click", loadAgentDashboard);
document.getElementById("refresh-management-dashboard").addEventListener("click", loadManagementDashboard);
document.getElementById("refresh-storage-status").addEventListener("click", loadStorageStatus);
document.getElementById("refresh-applications").addEventListener("click", loadApplications);
document.getElementById("application-status-filter").addEventListener("change", loadApplications);
document.getElementById("refresh-notifications").addEventListener("click", loadNotifications);
document.getElementById("notification-status-filter").addEventListener("change", loadNotifications);
document.getElementById("refresh-agent-tasks").addEventListener("click", loadAgentTasks);
document.getElementById("agent-task-status-filter").addEventListener("change", loadAgentTasks);
document.getElementById("refresh-exception-tasks").addEventListener("click", loadExceptionTasks);
document.getElementById("exception-task-status-filter").addEventListener("change", loadExceptionTasks);
document.getElementById("refresh-permission-matrix").addEventListener("click", () => loadPermissionMatrix());
document.getElementById("save-permission-matrix").addEventListener("click", savePermissionMatrix);
document.getElementById("refresh-permission-matrix-versions").addEventListener("click", loadPermissionMatrixVersions);
document.getElementById("download-report").addEventListener("click", downloadSelectedReport);
document.getElementById("toggle-report-json").addEventListener("click", toggleReportJson);
document.getElementById("load-rules-config").addEventListener("click", loadRulesConfig);
document.getElementById("create-rule-change-request").addEventListener("click", createRuleChangeRequest);
document.getElementById("refresh-rule-versions").addEventListener("click", loadRuleVersions);
document.getElementById("refresh-rule-change-requests").addEventListener("click", loadRuleChangeRequests);
document.getElementById("load-approval-policy").addEventListener("click", loadApprovalPolicy);
document.getElementById("save-approval-policy").addEventListener("click", saveApprovalPolicy);
document.getElementById("refresh-approval-policy-versions").addEventListener("click", loadApprovalPolicyVersions);
document.getElementById("run-rules-sandbox").addEventListener("click", runRulesSandbox);
document.getElementById("add-repayment-row").addEventListener("click", () => addRepaymentRow());
document.getElementById("fill-normal-repayments").addEventListener("click", fillNormalRepayments);
document.getElementById("fill-warning-repayments").addEventListener("click", fillWarningRepayments);
bindStatementUpload("loan-review-form", "loan-statement-file", "parse-loan-statement", "loan-statement-preview");
bindStatementUpload("post-loan-monitor-form", "monitor-statement-file", "parse-monitor-statement", "monitor-statement-preview");
bindAgentTaskScopeFilter();
fillWarningRepayments();
loadPermissionMatrix();
loadManagementDashboard();
loadStorageStatus();
loadNotifications();
loadUsers();
loadExceptionTasks();
loadReports();
loadDecisionReplayOptions();
loadRulesConfig();
loadRuleChangeRequests();
loadApprovalPolicy();

