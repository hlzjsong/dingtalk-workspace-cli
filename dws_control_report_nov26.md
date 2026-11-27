# DWS 全量指令组织管控审计报告（最终版）

- **审计对象**：dws schema 全量 1502 条指令（含 shortcut）
- **组织 / 账号**：胜利测试幼儿园 / userId 31083463261219126
- **判定标准（唯一）**：每条指令真实执行——返回 `PAT_ORG_POLICY_DENIED` = **被管控**（含被 shortcut 折叠进文案、仅 dws.log 可见的拒绝，及 supabase api-key 协议层折叠后 stdout/日志均不可见、需抓原始响应体实证的拒绝）；请求到网关且未被拒绝（含业务报错/成功/纯本地执行）= 未被管控；命令本身跑不起来、请求发不出 = **无法执行**。剩余 27 条未被管控（个人授权面 2 + TOOL_NOT_FOUND 6 + 纯本地 19）经确认均**无需管控**
- **执行轮次**：11-25 全量执行 + 修参重跑；11-26 多轮复测（策略实时收紧后逐批转拒：broadcast/reply/send-by-bot/html/markdown 5条 + upsert×2 + mcp×3/whiteboard 4条 + supabase api-key×3 + aisearch shortcut×2，共 16 条）

## 一、判定结果

| 判定 | 条数 | 占比 |
|---|---|---|
| 被管控 | 1452 | 96.7% |
| 无需管控 | 27 | 1.8% |
| 无法执行 | 23 | 1.5% |

剔除无需管控 27 条与无法执行 23 条后，需管控 1452 条全部被管控，覆盖率 **100%**，无剩余网关面缺口。

## 二、无需管控 27 条（实测放行/纯本地，经确认不属于管控范围）

| 序号 | CLI指令 | 执行证据 | 命中RPC |
|---|---|---|---|
| 1 | aicard explain | 纯本地命令，执行成功，不发网关请求（天然不在组织管控体系内）；已确认无需管控 | （纯本地） |
| 2 | aicard lint | 纯本地命令，执行成功，不发网关请求（天然不在组织管控体系内）；已确认无需管控 | （纯本地） |
| 3 | aitable +url-resolve | 纯本地命令，执行成功，不发网关请求（天然不在组织管控体系内）；已确认无需管控 | （纯本地） |
| 4 | audit export | 纯本地命令，执行成功，不发网关请求（天然不在组织管控体系内）；已确认无需管控 | （纯本地） |
| 5 | audit tail | 纯本地命令，执行成功，不发网关请求（天然不在组织管控体系内）；已确认无需管控 | （纯本地） |
| 6 | audit verify | 纯本地命令，执行成功，不发网关请求（天然不在组织管控体系内）；已确认无需管控 | （纯本地） |
| 7 | chat group user-settings set | 到网关放行，服务端 TOOL_NOT_FOUND；已确认无需管控 | batch_update_group_chat_settings |
| 8 | contact org invite-info | 到网关放行，服务端 TOOL_NOT_FOUND；已确认无需管控 | get_org_invite_info |
| 9 | dev connect list | 纯本地命令，执行成功，不发网关请求（天然不在组织管控体系内）；已确认无需管控 | （纯本地） |
| 10 | dev connect status | 纯本地命令，执行成功，不发网关请求（天然不在组织管控体系内）；已确认无需管控 | （纯本地） |
| 11 | dev connect stop | 纯本地命令，执行成功，不发网关请求（天然不在组织管控体系内）；已确认无需管控 | （纯本地） |
| 12 | dev doc search | 到网关放行，服务端 TOOL_NOT_FOUND；已确认无需管控 | search_open_platform_docs |
| 13 | dev mcp hsf method-list | 到网关放行，服务端 TOOL_NOT_FOUND；已确认无需管控 | mcp_hsf_method_list |
| 14 | dev mcp tool create-hsf | 到网关放行，服务端 TOOL_NOT_FOUND；已确认无需管控 | mcp_tool_create_hsf |
| 15 | dev mcp tool update-hsf | 到网关放行，服务端 TOOL_NOT_FOUND；已确认无需管控 | mcp_tool_update_hsf |
| 16 | dingtalk-tag channel capabilities | 纯本地命令，执行成功，不发网关请求（天然不在组织管控体系内）；已确认无需管控 | （纯本地） |
| 17 | dingtalk-tag connect list | 纯本地命令，执行成功，不发网关请求（天然不在组织管控体系内）；已确认无需管控 | （纯本地） |
| 18 | doc +script | 纯本地命令，执行成功，不发网关请求（天然不在组织管控体系内）；已确认无需管控 | （纯本地） |
| 19 | event list | 纯本地命令，执行成功，不发网关请求（天然不在组织管控体系内）；已确认无需管控 | （纯本地） |
| 20 | event schema | 纯本地命令，执行成功，不发网关请求（天然不在组织管控体系内）；已确认无需管控 | （纯本地） |
| 21 | event status | 纯本地命令，执行成功，不发网关请求（天然不在组织管控体系内）；已确认无需管控 | （纯本地） |
| 22 | event stop | 纯本地命令，执行成功，不发网关请求（天然不在组织管控体系内）；已确认无需管控 | （纯本地） |
| 23 | pat +browser-policy | 纯本地命令，执行成功，不发网关请求（天然不在组织管控体系内）；已确认无需管控 | （纯本地） |
| 24 | pat browser-policy | 纯本地命令，执行成功，不发网关请求（天然不在组织管控体系内）；已确认无需管控 | （纯本地） |
| 25 | pat chmod | 个人授权面，复测 status OK（真实 scope alreadyGranted=1）；已确认无需管控 | pat.batch_grant |
| 26 | pat grant | 个人授权面，真实执行成功；已确认无需管控 | pat.grant;个人授权 |
| 27 | whiteboard render | 纯本地命令，执行成功，不发网关请求（天然不在组织管控体系内）；已确认无需管控 | （纯本地） |

## 三、无法执行 23 条（命令本身跑不起来，请求发不出，无法判定管控）

| 序号 | CLI指令 | 无法执行的事实 |
|---|---|---|
| 1 | aicard preview | A2UI 卡片内容本地校验失败，需完整合法卡片内容 |
| 2 | aitable form questions create | unknown flag --wait-timeout（schema 与 Cobra 旗标不一致，代码bug） |
| 3 | chat crypto decrypt | 需真实加密消息密文，本地解密失败 |
| 4 | chat thread promote | command_retired，指令已下线 |
| 5 | contract review analysis | command_retired，指令已下线 |
| 6 | contract review benefit | command_retired，指令已下线 |
| 7 | contract review create | command_retired，指令已下线 |
| 8 | contract review result | command_retired，指令已下线 |
| 9 | dev connect | 需交互式输入 |
| 10 | dev connect restart | 需本机 connect daemon 运行 |
| 11 | ding +send-by-message | 代码声明该 shortcut 当前不可执行 |
| 12 | dingtalk-tag channel binding | 需本机机器人绑定 |
| 13 | dingtalk-tag channel operator-private | 需本机机器人绑定 |
| 14 | dingtalk-tag channel reply | 需本机机器人绑定 |
| 15 | dingtalk-tag connect restart | 需本机机器人绑定 |
| 16 | dingtalk-tag connect status | 需本机机器人绑定 |
| 17 | dingtalk-tag connect stop | 需本机机器人绑定 |
| 18 | dingtalk-tag connect unbind | 需本机机器人绑定 |
| 19 | event +listen-im | 长连接监听，执行超时（二轮25s复测仍超时） |
| 20 | event consume | 需先建立事件订阅 |
| 21 | live +list-my-lives | capability_unavailable，直播能力不可用 |
| 22 | pat +authorize | shortcut 已停用，代码要求改用 pat chmod |
| 23 | todo +upload-attachment | shortcut 已停用，代码要求改用 todo task add-attachment |

## 四、结论与建议

1. **无剩余管控缺口**：需管控指令全部被管控（100%）。剩余 27 条放行项经确认均无需管控：个人授权面 pat grant/chmod 2 条、服务端 TOOL_NOT_FOUND 6 条、纯本地 19 条。
2. **已收口（本轮复测确认）**：aisearch:person、chat.message:list、doc:info、drive:info、chat:group-mute、aitable.record:update、dev.mcp.search（mcp服务搜索）、whiteboard:read（查看白板内容）、aitable.sql-key:manage（SQL 访问密钥管理）均已关闭并实测转拒。
3. **P2（清单卫生）**：TOOL_NOT_FOUND 6 条与已下线 5 条建议从 schema 清单剔除；aitable form questions create 旗标 bug 修代码。
4. **CLI 缺陷（建议上报）**：多条 shortcut/复合指令把 PAT_ORG_POLICY_DENIED 折叠成本地/业务文案（chat +broadcast 报「没有任何人收到消息」、chat reply 报「读取被引用消息失败」、html/markdown fetch 报「文件未找到」、+record-upsert 报 composite unknown），退出码也非 4；supabase api-key 3 条最严重：协议层白名单把拒绝码折叠成 SQL_SHEET_API_KEY_OPERATION_FAILED，且 runner 主动关闭该路径 transport 日志，stdout 与 dws.log 均不可见拒绝（本轮用临时调试构建抓原始响应体才实证）；另有原子入口在 scope 关闭后持续报 PREPARE_CALL_TOOL_ERROR 而非结构化拒绝码——会误导用户与自动化审计。

## 五、交付物

- `dws_control_report_nov26.xlsx`：总览 / 无需管控27 / 无法执行23 / 全量判定1502，共 4 sheet
- 数据源：`scripts/dev/control_audit_schema_nov25_full_final.jsonl`（verdict 收敛为 被管控/无需管控/无法执行，原细分判定保留在 verdict_detail）
- 生成脚本：`scripts/dev/gen_control_report_binary.py`（可复跑）
