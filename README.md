# 银行信贷智能 Agent MVP

这是一个本地可运行的最初版本，包含两个主要功能：

- 贷款初审
- 贷后风险监控

实现原则：

- 风险等级由 Python 规则引擎计算
- 风险阈值和评分来自 `config/rules.json`
- 月供、负债率、流水统计由工具函数计算
- 征信摘要由规则引擎参与贷款初审
- `qwen3:1.7b` 只负责报告生成，可选启用
- 不依赖外部 Python 包，直接使用标准库运行

## 启动

推荐使用虚拟环境，环境名为 `agent1`：

```powershell
python -m venv agent1
.\agent1\Scripts\Activate.ps1
python -m bank_agent.server --host 127.0.0.1 --port 8000
```

如果 PowerShell 禁止激活脚本，可以直接用虚拟环境里的 Python：

```powershell
.\agent1\Scripts\python.exe -m bank_agent.server --host 127.0.0.1 --port 8000
```

然后打开：

```text
http://127.0.0.1:8000
```

退出虚拟环境：

```powershell
deactivate
```

## 直接启动

```powershell
python -m bank_agent.server --host 127.0.0.1 --port 8000
```

然后打开：

```text
http://127.0.0.1:8000
```

## 使用 Ollama

如果本机 Ollama 已启动，并且已有模型：

```powershell
ollama list
ollama run qwen3:1.7b
```

页面里勾选“使用本地 Ollama qwen3:1.7b 生成报告”即可。

如果不勾选，系统会使用内置模板生成报告。

## API

贷款初审：

```text
POST /api/loan-review
POST /api/decision-replay
```

贷款初审请求需要包含 `credit_summary`：

```json
{
  "score": 720,
  "overdue_count_24m": 0,
  "active_loan_count": 1,
  "credit_card_utilization": 0.3,
  "inquiry_count_3m": 1,
  "has_enforcement_record": false
}
```

贷后风险监控：

```text
POST /api/post-loan-monitor
```

健康检查：

```text
GET /api/health
GET /api/storage/status
```

规则配置：

```text
GET /api/rules-config
POST /api/rules-sandbox
GET /api/rule-change-requests
POST /api/rule-change-requests                       # 需要 X-Session-Token
POST /api/rule-change-requests/{request_id}/approve  # 需要风险经理或合规复核 X-Session-Token
POST /api/rule-change-requests/{request_id}/reject   # 需要风险经理或合规复核 X-Session-Token
```

`PUT /api/rules-config` 已禁用直接发布，正式规则只能通过规则变更申请审批后发布。

登录会话：

```text
POST /api/session/login
GET /api/session/current
```

前端选择当前登录用户后会调用 `POST /api/session/login`，后端返回 `session_token`。人工复核、补材料、标记已处理等敏感操作必须带：

```text
X-Session-Token: <session_token>
```

用户、角色、部门和分行配置在：

```text
config/users.json
```

`GET /api/users` 会返回 `users`、`roles`、`departments`、`branches`。当前支持的数据权限：

```text
own       只能看自己名下申请
assigned  只能看分配给当前岗位的复核申请
branch    只能看本分行申请
all       可看全部申请
```

Agent 待办：

```text
GET /api/agent-dashboard
GET /api/management-dashboard
GET /api/applications
GET /api/applications?status=xxx
GET /api/applications/{application_id}
GET /api/applications/{application_id}/timeline
GET /api/notifications
GET /api/notifications?status=pending
GET /api/notifications?status=read
GET /api/notifications?status=reminded
GET /api/notifications?status=closed
POST /api/notifications/{notification_id}/read      # 需要 X-Session-Token
POST /api/notifications/{notification_id}/close     # 需要 X-Session-Token
GET /api/permission-matrix
GET /api/permission-matrix-versions
GET /api/permission-matrix-versions/{version_id}
PUT /api/permission-matrix                         # 需要 X-Session-Token
GET /api/agent-tasks
GET /api/agent-tasks?status=open
PUT /api/agent-tasks/{task_id}                       # 需要 X-Session-Token
POST /api/agent-tasks/{task_id}/resubmit-documents   # 需要 X-Session-Token
POST /api/agent-tasks/{task_id}/manual-review        # 需要 X-Session-Token
POST /api/agent-tasks/{task_id}/remind               # 需要 X-Session-Token
GET /api/exception-tasks
GET /api/exception-tasks?status=open
POST /api/exception-tasks/{exception_task_id}/retry     # 需要 X-Session-Token
POST /api/exception-tasks/{exception_task_id}/ignore    # 需要 X-Session-Token
POST /api/exception-tasks/{exception_task_id}/escalate  # 需要 X-Session-Token
GET /api/document-uploads?report_id=xxx
GET /api/document-uploads?task_id=xxx
GET /api/manual-reviews?report_id=xxx
GET /api/manual-reviews?task_id=xxx
GET /api/approval-packages/{application_id}
GET /api/approval-packages/{application_id}/html
GET /api/approval-packages/{application_id}/pdf
```

决策回放：

```text
POST /api/decision-replay
```

单条历史报告回放：

```json
{
  "report_id": "loan-review-xxxx"
}
```

批量影响评估：

```json
{
  "limit": 10
}
```

决策回放只读取历史贷款初审报告的原始输入，用当前规则和审批策略重新计算结果；不会保存新报告、不会生成待办、不会改变申请单状态。

权限矩阵配置在：

```text
config/permission_matrix.json
```

权限矩阵版本记录保存在：

```text
data/permission_matrix_versions.json
```

前端 `Agent 待办工作台` 下方会展示 `岗位职责与触发条件` 和 `权限矩阵`。岗位职责说明用于解释什么事务会派给什么岗位，例如补材料派给客户经理、高风险派给风险经理、大额贷款派给分行主管、司法执行或合规关注派给合规复核。待办列表会显示 `派发原因`，说明该待办为什么派给当前岗位。

`权限矩阵` 可以勾选岗位允许的待办类型、审批角色、动作权限和查看范围，保存时会生成 `permission-matrix-version-xxxxxx` 版本并写入 `permission_matrix_updated` 审计事件。待办操作会按矩阵校验当前登录用户岗位、待办类型、审批角色和动作权限；无权限时按钮禁用，后端仍会再次拒绝并写入 `task_permission_denied` 审计事件。待办完成、催办和权限拒绝审计会记录本次使用的权限矩阵版本。

`申请单列表`、`申请单详情`、`申请时间线` 和 `审批包导出` 会在请求携带 `X-Session-Token` 时按当前用户的数据权限过滤。贷款初审请求如果携带登录会话，会把当前用户写入申请单归属字段：

```text
owner_user_id
owner_name
department_id
department_name
branch_id
branch_name
```

## 验证

```powershell
python -m unittest discover -s tests
node frontend\smoke-test.js
```

## 说明

本项目只做辅助分析和报告生成，不构成最终授信决策。真实银行业务必须结合征信、客户材料、内部政策和人工审批。

风险等级、触发规则、还款测算、流水解析摘要都由后端规则引擎计算；Ollama 只用于生成报告文本。测试规则时建议先不要勾选 Ollama，避免小模型改写报告时产生不准确表述。

当前结果页会展示：

- Agent 总览仪表盘
- 经营驾驶舱：今日新增、待补材料、待人工复核、超时待办、高风险申请、低置信度转人工、岗位积压、7 天趋势和 SLA 超时排行
- 通知中心：超时待办、催办、权限拒绝和异常任务通知，支持待处理、已读、已催办、已关闭状态
- 申请单当前工作流、派发原因和快捷处理入口
- 申请单审批包归档与 JSON / HTML / PDF 导出
- 规则变更申请：规则修改先提交申请，风险经理或合规复核审批通过后才发布正式规则版本
- 决策回放与规则影响评估
- 流水解析摘要
- 还款测算摘要
- 征信摘要和征信规则
- Agent 申请状态
- Agent 决策置信度
- Agent 执行轨迹
- 缺失资料追问
- 补材料闭环可视化
- 材料上传记录
- 人工复核待办
- 人工复核记录
- 风险总分
- 评分明细
- 触发规则
- 规则解释表
- 风险追溯链
- 规则引擎锁定结论

`规则引擎锁定结论` 会固定写入报告开头，即使启用 Ollama，也不会让模型修改风险等级、处理建议和触发规则。

贷款初审结果会包含 `risk_result.risk_traceability`，用于追溯每条风险结论对应的规则、字段来源、当前值、阈值、规则快照、触发说明和本次报告使用的规则版本。前端当前结果区和历史报告详情都会展示这组追溯信息。

贷款初审结果还会包含 `agent_confidence`，用于说明 Agent 对本次结论的数据置信度：

- `score`：0-100 分
- `level`：`high`、`medium`、`low`
- `reasons`：扣分原因
- `factors`：参与置信度判断的输入因素和证据

当材料齐全、风险等级为低风险，但 `agent_confidence.level` 为 `low` 时，系统不会自动通过，会转为 `manual_review_required`，由客户经理人工确认流水覆盖、收入真实性、材料和征信一致性。

## Agent 状态流转

贷款初审结果会包含 `agent_decision`：

```text
waiting_documents
auto_pass
manual_review_required
```

状态规则：

- 缺少必需材料：`waiting_documents`
- 材料齐全且低风险：`auto_pass`
- 材料齐全且低风险但 Agent 置信度低：`manual_review_required`
- 材料齐全但中风险或高风险：`manual_review_required`

当状态为 `waiting_documents` 时，系统会返回：

- 缺失材料代码
- 缺失材料中文名称
- 追问提示

当状态为 `manual_review_required` 时，系统会返回人工复核待办：

```text
待办类型：manual_review
处理人：客户经理
期限：3 个工作日
原因：触发规则列表或 Agent 低置信度原因
```

贷款初审结果还会包含 `audit_trail`，用于记录 Agent 主要执行步骤：

```json
[
  {
    "step": "parse_statement",
    "title": "解析银行流水",
    "detail": "识别 6 笔交易，覆盖 3 个月",
    "status": "completed"
  }
]
```

前端贷款初审结果区和历史报告详情都会展示这组轨迹；报告正文也会包含 `Agent 执行轨迹` 章节。

## Agent 待办工作台

贷款初审保存报告后，如果 `agent_decision.application_status` 是下面两种状态，系统会自动生成一条待办：

- `waiting_documents`：补充申请材料
- `manual_review_required`：人工复核

状态为 `auto_pass` 时不会生成待办。

前端的 `Agent 待办工作台` 支持：

- 在 `Agent 总览` 查看未处理待办、补材料待办、人工复核待办、今日处理、贷款初审报告数量
- 在 `经营驾驶舱` 查看管理口径指标、各岗位待办积压、最近 7 天申请趋势、风险等级分布、SLA 超时排行和低置信度转人工清单
- 在 `通知中心` 查看当前岗位相关通知，并可跳转到申请单、报告或待办；通知支持 `待处理`、`已读`、`已催办`、`已关闭`
- 查看最近 Agent 动作、最近人工复核结果和风险分布
- 查看未处理、已超时、已处理或全部待办
- 在 `我的待办` 和 `全部待办` 间切换；全部待办中非当前登录岗位的操作会禁用，并显示需要的处理岗位
- `人工复核`、`补充材料` 和 `标记已处理` 会通过 `X-Session-Token` 让后端识别当前用户；岗位不匹配时后端拒绝处理，并写入 `task_permission_denied` 审计事件
- 每个待办会按 `due_in_business_days` 自动计算 `due_at`；超过截止时间后自动标记为 `overdue`，并写入 `task_overdue` 审计事件
- 超时待办仍可处理，并支持点击 `发送催办`；发送后对应超时通知会进入 `已催办`，记录催办次数、最近催办时间、催办人，并写入 `task_reminded` 和 `notification_reminded` 审计事件
- 查看客户姓名、风险等级、申请状态和处理要求
- 跳转查看对应历史报告
- 在申请单详情中导出审批包；审批包会汇总申请信息、报告链、待办、材料上传、人工复核、审计日志、风险追溯和时间线
- 对补充材料待办点击 `补充材料`，为已补充材料选择文件后执行 `确认上传并重审`
- 补材料后展示闭环：原待办状态、上传材料、规格核验、新报告、新待办、剩余缺失材料
- 对人工复核待办点击 `人工复核`，选择结构化复核结论，填写复核意见，并选择 `通过`、`拒绝` 或 `退回补材料`
- 人工复核后展示闭环：原待办状态、结构化复核、复核结论、复核人、复核意见、新待办、最终状态
- 标记待办为已处理

待办数据保存在：

```text
data/agent_tasks.json
data/manual_reviews.json
data/sessions.json
data/notifications.json
```

通知状态：

```text
pending   待处理
read      已读
reminded  已催办
closed    已关闭
```

通知中心已预留外部触达通道字段：

```text
sms
email
wecom
```

这是本地运行时数据，不需要手动编辑。

待办状态支持：

```text
open
overdue
done
```

人工复核接口示例：

```text
X-Session-Token: <session_token>
```

```json
{
  "decision": "request_documents",
  "structured_opinion": {
    "income_authenticity": "concern",
    "credit_consistency": "passed",
    "document_completeness": "needs_supplement",
    "loan_purpose_reasonableness": "reasonable"
  },
  "comment": "收入证明有效期不足，请补充近期开具版本。",
  "requested_documents": ["income_proof"]
}
```

人工复核必须提交 `structured_opinion`，包含收入真实性、征信一致性、材料完整性、贷款用途合理性四项结构化结论；前端人工复核表单会用下拉框生成这些字段。

`decision` 支持：

```text
approved
rejected
request_documents
```

- `approved`：关闭人工复核待办，不再生成新待办
- `rejected`：关闭人工复核待办，不再生成新待办
- `request_documents`：关闭人工复核待办，并生成新的补材料待办
- 报告详情会展示人工复核记录

补充材料重审接口示例：

```text
X-Session-Token: <session_token>
```

```json
{
  "document_uploads": [
    {
      "document_code": "income_proof",
      "file_name": "income_proof.pdf",
      "content_type": "application/pdf",
      "content_base64": "..."
    }
  ]
}
```

系统会保存上传文件，读取原贷款初审报告的输入，根据成功上传的材料代码重新执行贷款初审，并保存一份新报告。支持的材料文件类型：

```text
.pdf, .jpg, .jpeg, .png, .csv
```

上传文件和上传索引保存在：

```text
data/documents/
data/document_uploads.json
```

- 上传后 Agent 会先做材料规格核验，再决定是否重审
- PDF、PNG、JPG 会校验基础文件头
- CSV 会校验是否能解析为交易数据
- 核验未通过的材料不会合并进 `submitted_documents`
- 如果本次上传没有任何材料核验通过，旧待办保持未处理，不生成新报告
- 如果材料补齐且规格核验通过，会生成 `材料核验后人工复核` 待办，由客户经理继续审核材料真实性与业务合规性
- 如果重审后仍然缺材料，会生成新的补充材料待办
- 如果只上传了一部分材料，系统只会合并核验通过的材料，剩余缺失材料会继续进入新的补充材料待办
- 如果重审后材料齐全，会生成新的人工复核待办
- 如果上传材料全部核验失败，旧待办保持未处理，用户需要重新上传合规材料
- 报告详情会展示材料上传记录；重审生成的新报告会关联原报告的上传材料

## 异常任务队列

前端 `异常任务队列` 面板会展示后端记录的失败任务，支持按状态筛选，并对未处理异常执行 `重试`、`忽略`、`转人工`。处理动作需要 `X-Session-Token`，并会写入审计日志。

异常任务保存位置：

```text
data/exception_tasks.json
```

当前状态：

```text
open
retried
ignored
escalated
```

当前已自动记录的异常包括：CSV 解析失败、贷款初审失败、贷后监控失败、规则沙盒失败、补材料重审失败、人工复核提交失败。审计事件包括 `exception_created`、`exception_retried`、`exception_ignored`、`exception_escalated`。

## 数据脱敏

系统会对页面展示和审计日志中的敏感信息做脱敏处理。当前覆盖：

- 客户姓名：`张三` -> `张*`
- 手机号：`13812345678` -> `138****5678`
- 身份证号：`110101199001011234` -> `110***********1234`
- 银行卡号：`6222020202020202123` -> `6222 **** **** 2123`
- 客户编号：`CUST-10086` -> `CUST****086`

后端审计日志会在写入前清洗 `detail` 和 `metadata`，避免保存原始手机号、身份证、银行卡号等敏感字段。前端的申请单、报告、待办、异常队列、审计日志、历史报告详情、报告正文和下载 JSON 会使用脱敏后的展示值。

## 规则配置

贷款初审规则阈值和分值在：

```text
config/rules.json
```

规则变更申请保存在：

```text
data/rule_change_requests.json
```

前端底部的 `规则配置` 面板支持：

- 查看当前规则阈值和分值
- 修改数字配置并提交 `规则变更申请`，不直接覆盖正式规则
- 查看规则变更申请列表
- 风险经理或合规复核审批通过后发布正式规则版本
- 驳回不合适的规则变更申请
- 恢复当前配置

页面里百分比按百分数填写，例如 `80` 表示 80%；保存到配置文件时会转换成 `0.8`。

常用字段：

```json
{
  "credit_score": {
    "high_risk_below": 600,
    "high_score": 45
  },
  "credit_card_utilization": {
    "medium_above": 0.8,
    "medium_score": 15
  },
  "debt_to_income": {
    "medium_min": 0.4,
    "high_above": 0.6,
    "medium_score": 20,
    "high_score": 40
  }
}
```

规则变更申请审批通过并发布后，重新生成报告即可生效；已经生成的历史报告不会自动重算。

如果直接手动编辑 `config/rules.json`，服务下一次生成报告时会重新读取配置。

## 企业级迭代顺序

后续企业级能力按这个顺序继续做：

1. 案件归档与审批包导出
2. 通知与催办中心
3. 真实用户与权限体系
4. 数据库持久化
5. 材料 OCR 与内容抽取
6. 规则版本发布流程增强
7. 模型治理
8. 批量任务能力

## 规则调参沙盒

前端底部的 `规则调参沙盒` 面板会使用：

- 当前贷款初审表单数据
- 当前规则配置表里正在编辑的临时值

调用：

```text
POST /api/rules-sandbox
```

返回：

- 当前配置结果
- 临时配置结果
- 风险等级变化
- 风险总分变化
- 新增触发规则
- 移除触发规则

沙盒只计算对比，不保存报告，也不会覆盖 `config/rules.json`。

## 历史报告

每次调用贷款初审或贷后监控接口都会保存一份报告。默认运行时报告落到 SQLite；显式传入报告目录时仍保存为 JSON 文件：

```text
data/reports/
```

前端底部的 `报告记录` 区域支持：

- 查看历史报告列表
- 按报告类型筛选
- 按风险等级筛选
- 查看完整 JSON 详情
- 下载 JSON 报告

相关接口：

```text
GET /api/reports
GET /api/reports?type=loan_review
GET /api/reports?risk_level=中风险
GET /api/reports/{report_id}
```

## CSV 上传和解析预览

贷款初审和贷后监控都支持：

- 选择本地 CSV 文件
- 自动填入流水文本框
- 调用 `POST /api/parse-statement` 做解析预览
- 展示交易笔数、月份数、月均收入、月均支出、月均结余和前 5 行交易

CSV 必须包含这些字段：

```text
date,description,amount,type
```

可上传样例放在：

```text
samples/csv-upload/
```

贷款初审样例：

```text
loan-low-risk-stable-income.csv
loan-medium-risk-income-volatility.csv
loan-high-risk-negative-balance.csv
```

征信摘要样例：

```text
samples/credit-summary-low-risk.json
samples/credit-summary-medium-risk.json
samples/credit-summary-high-risk.json
samples/credit-summary-examples.csv
```

前端页面中信用卡使用率按百分比填写，例如 `30` 表示 30%；API 中 `credit_card_utilization` 使用小数，例如 `0.3`。

贷后监控样例：

```text
post-loan-normal.csv
post-loan-warning.csv
```

贷后监控页面的还款记录已改为表格录入：

```text
添加一期
正常示例
逾期示例
```

表格提交后会自动生成后端需要的 `repayments` 数组，不需要手填 JSON。旧的 JSON 样例文件仍保留在 `samples/`，只用于查看数据结构或直接调 API。

## 数据库持久化

默认运行时会使用 SQLite：

```text
data/agent1.sqlite3
```

已落库的数据：

```text
applications
audit_events
notifications
sessions
agent_tasks
manual_reviews
document_uploads
exception_tasks
reports
```

如果已有旧 JSON 数据，首次读取默认数据库时会从这些文件导入一次：

```text
data/applications.json
data/audit_events.json
data/notifications.json
data/sessions.json
data/agent_tasks.json
data/manual_reviews.json
data/document_uploads.json
data/exception_tasks.json
data/reports/
```

前端顶部的 `系统存储状态` 面板会调用：

```text
GET /api/storage/status
```

用于查看当前存储模式、数据库路径、各表记录数和旧 JSON 数据迁移状态。

测试或临时隔离仍可以显式传入 `.json` 路径；显式传入 `.sqlite3`、`.sqlite` 或 `.db` 路径时会使用 SQLite。也可以用环境变量指定默认数据库：

```powershell
$env:BANK_AGENT_DB_FILE="C:\Users\admin\Documents\Agent1\data\agent1.sqlite3"
```
