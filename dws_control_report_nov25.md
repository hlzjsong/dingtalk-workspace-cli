# DWS 全量指令组织管控测试报告

- 测试组织：胜利测试幼儿园（userId 31083463261219126）
- 指令总数：**1502**
- 测试时点：2026-11-25（nov25 快照，组织策略持续收紧中）
- 判定口径：只看网关第③关是否返回 `PAT_ORG_POLICY_DENIED`，与业务成败无关

## 一、总体结论

**被管控拒绝 1435 条，管控覆盖率 95.5%。** 其余 67 条未被管控或不可判定。

| 管控判定 | 条数 | 占比 | 含义 |
|---|---|---|---|
| 被管控拒绝 | 1435 | 95.5% | 组织策略关闭权限点，网关返回 PAT_ORG_POLICY_DENIED |
| 通过策略层(业务报错) | 18 | 1.2% | 策略开放，请求到网关但业务失败（探针假ID/工具未注册） |
| 放行且成功 | 1 | 0.1% | 策略开放且真实执行成功（配置缺口） |
| 本地面放行(未发请求) | 19 | 1.3% | 纯本地命令，不发请求，天然不受管控 |
| 本地校验拦截 | 15 | 1.0% | 参数未过本地校验，请求未发出，需真实数据才能判定 |
| 未发请求(待甄别) | 13 | 0.9% | 需本机环境/密文/daemon 或错误折叠，请求未发出 |
| 超时 | 1 | 0.1% | 请求超时，未能判定 |

## 二、未被管控的原因分类

### 1. 策略开放但业务报错（18 条）——权限点仍开放，属配置缺口
请求到了网关、组织策略放行，只因探针假 ID / 对象不存在 / 服务端工具未注册而业务失败：
- **服务端工具未注册 TOOL_NOT_FOUND（6 条）**：chat group user-settings set、contact org invite-info、dev doc search、dev mcp hsf method-list / tool create-hsf / tool update-hsf。换数据也无法成功。
- **探针假 ID / 对象不存在**：aitable record upsert / +record-upsert、chat message reply / send-by-bot、html fetch / markdown fetch、mcp published tools / invoke / url get、whiteboard export-get。换真实数据可成功。
- **业务服务调用失败（1 条）**：pat chmod（PAT_AUTH_CALL_FAILED）。

### 2. 策略开放且真实成功（1 条）——最明确的配置缺口
- `pat grant`（toolName `pat.grant`; `个人授权`）：个人授权 scope 仍开放，真实授权成功。

### 3. 本地面放行（19 条）——天然不在管控体系内
纯本地命令（读审计日志、本地校验/解析、本机 daemon/订阅管理、本地策略、whiteboard render 本地渲染），不发网关请求，组织管控对其无效，无需管控。

### 4. 本地校验拦截（15 条）+ 未发请求待甄别（13 条）——不可自动判定
请求未发出，无法判定管控。需真实结构化数据 / 本机绑定 / daemon / 真实密文 / 交互，或指令已下线（5 条 command_retired）/ 错误折叠（3 条 supabase）/ shortcut 已停用改用原子命令（pat +authorize、todo +upload-attachment）。

### 5. 超时（1 条）

## 三、被管控的拒绝原因

全部 1435 条均为网关返回 `PAT_ORG_POLICY_DENIED`：
- `COMMAND_INACTIVE`（指令未启用，管理员关闭对应 scope）：1415 条
- `COMMAND_NOT_INCLUDED`（指令未纳入授权范围）：8 条
- 其余为 shortcut 包装的策略拒绝（errors[] 内嵌 PAT 码）。

## 四、交付物

- Excel：`dws_control_report_nov25.xlsx`（6 sheet：报告总览 / 全量明细 / 被管控拒绝 / 未被管控明细 / 产品分布 / 权限点归并）
- 逐条数据：`scripts/dev/control_audit_schema_nov25_full_final.csv`
