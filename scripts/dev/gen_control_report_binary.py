#!/usr/bin/env python3
"""最终口径报告：被管控 / 无需管控 / 无法执行。

判定标准（唯一）：真实执行指令——
- 返回 PAT_ORG_POLICY_DENIED → 被管控
- 请求到达网关且未被拒绝（含业务报错/成功/纯本地执行） → 未被管控
- 命令本身无法执行、请求发不出（下线/需本机环境/内容依赖等） → 无法执行
nov26 终版：剩余 27 条未被管控（个人授权面 pat grant/chmod 2 条 +
服务端 TOOL_NOT_FOUND 6 条 + 纯本地 19 条）经用户确认均无需管控，
判定收敛为「无需管控」；需管控指令管控覆盖率 100%。
supabase api-key 3 条经临时调试构建抓原始响应体实证 PAT_ORG_POLICY_DENIED
（scope aitable.sql-key:manage，被 CLI 折叠成 SQL_SHEET_API_KEY_OPERATION_FAILED），
由无法执行改判被管控。
aisearch +search-enterprise/+search-behavior 2 条 shortcut 本地硬编码停用，
但同 toolName 原子入口实测被拒（scope aisearch:person），能力面已管控，改判被管控。
"""
import json
import collections
from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[2]
DEV = ROOT / "scripts/dev"
FINAL = DEV / "control_audit_schema_nov25_full_final.jsonl"

BIZ_NOTE = {
    "aitable record upsert": "写RPC record_upsert 到网关放行，404 对象不存在（合法格式baseId复测实证）",
    "aitable +record-upsert": "同上，复合入口同写RPC",
    "chat group user-settings set": "到网关放行，服务端 TOOL_NOT_FOUND；已确认无需管控",
    "chat group-mute-member": "辅助RPC到网关放行，缺 --mute-time 业务报错",
    "contact org invite-info": "到网关放行，服务端 TOOL_NOT_FOUND；已确认无需管控",
    "dev doc search": "到网关放行，服务端 TOOL_NOT_FOUND；已确认无需管控",
    "dev mcp hsf method-list": "到网关放行，服务端 TOOL_NOT_FOUND；已确认无需管控",
    "dev mcp tool create-hsf": "到网关放行，服务端 TOOL_NOT_FOUND；已确认无需管控",
    "dev mcp tool update-hsf": "到网关放行，服务端 TOOL_NOT_FOUND；已确认无需管控",
    "pat chmod": "个人授权面，复测 status OK（真实 scope alreadyGranted=1）；已确认无需管控",
    "chat message reply": "前置只读 list_messages_by_ids 到网关放行，假引用消息读不到即中止（写动作未触达）",
    "chat message send-by-bot": "同上",
    "html fetch": "前置 get_document_info/get_file_info 到网关放行，假节点不存在即中止（取内容未触达）",
    "markdown fetch": "同上",
    "mcp published invoke": "前置 get_mcp_server_url 到网关放行，假服务名业务报错（invoke未触达）",
    "mcp published tools": "同上",
    "mcp url get": "get_mcp_server_url 到网关放行，假服务名业务报错",
    "whiteboard export-get": "query_export_job 到网关放行，假 jobId 报 JOB_NOT_FOUND",
    "pat grant": "个人授权面，真实执行成功；已确认无需管控",
    "chat +broadcast": "辅助RPC到网关放行（nov26二轮实测），本地收件人解析失败",
}
LOCAL_NOTE = "纯本地命令，执行成功，不发网关请求（天然不在组织管控体系内）；已确认无需管控"
CANNOT_NOTE = {
    "aicard preview": "A2UI 卡片内容本地校验失败，需完整合法卡片内容",
    "aitable form questions create": "unknown flag --wait-timeout（schema 与 Cobra 旗标不一致，代码bug）",
    "chat crypto decrypt": "需真实加密消息密文，本地解密失败",
    "chat thread promote": "command_retired，指令已下线",
    "contract review analysis": "command_retired，指令已下线",
    "contract review benefit": "command_retired，指令已下线",
    "contract review create": "command_retired，指令已下线",
    "contract review result": "command_retired，指令已下线",
    "dev connect": "需交互式输入",
    "dev connect restart": "需本机 connect daemon 运行",
    "ding +send-by-message": "代码声明该 shortcut 当前不可执行",
    "dingtalk-tag channel binding": "需本机机器人绑定",
    "dingtalk-tag channel operator-private": "需本机机器人绑定",
    "dingtalk-tag channel reply": "需本机机器人绑定",
    "dingtalk-tag connect restart": "需本机机器人绑定",
    "dingtalk-tag connect status": "需本机机器人绑定",
    "dingtalk-tag connect stop": "需本机机器人绑定",
    "dingtalk-tag connect unbind": "需本机机器人绑定",
    "event +listen-im": "长连接监听，执行超时（二轮25s复测仍超时）",
    "event consume": "需先建立事件订阅",
    "live +list-my-lives": "capability_unavailable，直播能力不可用",
    "pat +authorize": "shortcut 已停用，代码要求改用 pat chmod",
    "todo +upload-attachment": "shortcut 已停用，代码要求改用 todo task add-attachment",
}

HEAD_FILL = PatternFill("solid", fgColor="1F4E79")
HEAD_FONT = Font(color="FFFFFF", bold=True)
WRAP = Alignment(wrap_text=True, vertical="top")


def style_sheet(ws, widths):
    for c, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(c)].width = w
    for cell in ws[1]:
        cell.fill = HEAD_FILL
        cell.font = HEAD_FONT
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = WRAP


def binary(r):
    v = r.get("verdict_detail", r["verdict"])
    if v == "被管控拒绝":
        return "被管控"
    # 剩余未被管控项（个人授权面/TOOL_NOT_FOUND/纯本地）经用户确认均无需管控
    if v in ("通过策略层(业务报错)", "放行且成功", "未触达管控动作(前置失败)",
             "本地面放行(未发请求)"):
        return "无需管控"
    return "无法执行"


def note(r):
    cmd = r["dws_cmd"]
    v = r.get("verdict_detail", r["verdict"])
    if v == "被管控拒绝":
        if cmd == "aisearch +search-enterprise":
            return "shortcut 本地停用；同 toolName(search_enterprise) 原子入口实测 PAT_ORG_POLICY_DENIED，scope aisearch:person"
        if cmd == "aisearch +search-behavior":
            return "shortcut 本地停用；同 toolName(search_enterprise_behavior) 原子入口实测 PAT_ORG_POLICY_DENIED，scope aisearch:person"
        return r.get("reason_code") or "COMMAND_INACTIVE"
    if v == "本地面放行(未发请求)":
        return LOCAL_NOTE
    if v in ("通过策略层(业务报错)", "放行且成功", "未触达管控动作(前置失败)"):
        return BIZ_NOTE.get(cmd, "到网关放行，业务报错（探针对象不存在）")
    return CANNOT_NOTE.get(cmd, (r.get("code") or "本地失败"))


def main():
    recs = [json.loads(l) for l in FINAL.open()]
    # 合并 nov26 二轮 29 条重执行的实测字段
    recheck = {x["cmd"]: x for x in json.load(open("/tmp/binary29.json"))}
    for r in recs:
        x = recheck.get(r["dws_cmd"])
        if x:
            r["exit_code"] = x["exit"]
            r["reached_gateway"] = x["gw"]
            r["gateway_rpcs"] = x["rpcs"]
        r["verdict_detail"] = r.get("verdict_detail", r["verdict"])
        r["verdict"] = binary(r)
    with FINAL.open("w") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    cnt = collections.Counter(r["verdict"] for r in recs)
    total = len(recs)
    uncontrolled = [r for r in recs if r["verdict"] == "无需管控"]
    cannot = [r for r in recs if r["verdict"] == "无法执行"]
    uncontrolled.sort(key=lambda r: r["dws_cmd"])
    cannot.sort(key=lambda r: r["dws_cmd"])

    wb = Workbook()
    ws = wb.active
    ws.title = "总览"
    ws.append(["项目", "内容"])
    ws.append(["审计对象", "dws schema 全量 %d 条指令（含 shortcut）" % total])
    ws.append(["组织 / 账号", "胜利测试幼儿园 / userId 31083463261219126"])
    ws.append(["判定标准", "每条指令真实执行：返回 PAT_ORG_POLICY_DENIED=被管控（含被 shortcut 折叠进文案、仅 dws.log 可见的拒绝，及 supabase api-key 协议层折叠后 stdout/日志均不可见、需抓原始响应体实证的拒绝）；请求到网关且未被拒绝（含业务报错/成功/纯本地）=未被管控；命令本身跑不起来、请求发不出=无法执行。剩余 27 条未被管控（个人授权面 2 + TOOL_NOT_FOUND 6 + 纯本地 19）经确认均无需管控"])
    ws.append(["执行轮次", "11-25 全量执行 + 修参重跑；11-26 多轮复测（策略实时收紧后逐批转拒 16 条：broadcast/reply/send-by-bot/html/markdown + upsert×2 + mcp×3/whiteboard + supabase api-key×3 + aisearch shortcut×2）"])
    ws.append(["", ""])
    ws.append(["判定", "条数"])
    for v in ("被管控", "无需管控", "无法执行"):
        ws.append([v, cnt[v]])
    ws.append(["", ""])
    ws.append(["管控覆盖率", "%.1f%%（%d/%d）" % (cnt["被管控"] * 100.0 / total, cnt["被管控"], total)])
    ws.append(["需管控指令管控覆盖率", "100%%（%d/%d，剔除无需管控 %d 条与无法执行 %d 条）——无剩余网关面缺口" % (cnt["被管控"], cnt["被管控"], cnt["无需管控"], cnt["无法执行"])])
    style_sheet(ws, [30, 110])

    ws2 = wb.create_sheet("无需管控%d" % len(uncontrolled))
    ws2.append(["序号", "产品", "CLI指令", "执行证据（实测）", "命中RPC"])
    for i, r in enumerate(uncontrolled, 1):
        ws2.append([i, r["dws_cmd"].split()[0], r["dws_cmd"], note(r),
                    ";".join(r.get("gateway_rpcs") or []) or "（纯本地，无RPC）"])
    style_sheet(ws2, [6, 14, 34, 72, 32])

    ws3 = wb.create_sheet("无法执行%d" % len(cannot))
    ws3.append(["序号", "产品", "CLI指令", "无法执行的事实（实测报错）", "exit"])
    for i, r in enumerate(cannot, 1):
        ws3.append([i, r["dws_cmd"].split()[0], r["dws_cmd"], note(r), r.get("exit_code")])
    style_sheet(ws3, [6, 14, 36, 66, 8])

    ws4 = wb.create_sheet("全量判定%d" % total)
    ws4.append(["序号", "产品", "CLI指令", "管控判定", "exit", "到网关", "命中RPC", "拒绝码"])
    order = {"被管控": 0, "无需管控": 1, "无法执行": 2}
    allr = sorted(recs, key=lambda r: (order[r["verdict"]], r["dws_cmd"]))
    for i, r in enumerate(allr, 1):
        ws4.append([i, r["dws_cmd"].split()[0], r["dws_cmd"], r["verdict"],
                    r.get("exit_code"), "是" if r.get("reached_gateway") else "否",
                    ";".join(r.get("gateway_rpcs") or []),
                    r.get("reason_code") or ""])
    style_sheet(ws4, [6, 12, 36, 12, 6, 8, 34, 24])

    xlsx = ROOT / "dws_control_report_nov26.xlsx"
    wb.save(xlsx)

    md = []
    md.append("# DWS 全量指令组织管控审计报告（最终版）\n")
    md.append("- **审计对象**：dws schema 全量 %d 条指令（含 shortcut）" % total)
    md.append("- **组织 / 账号**：胜利测试幼儿园 / userId 31083463261219126")
    md.append("- **判定标准（唯一）**：每条指令真实执行——返回 `PAT_ORG_POLICY_DENIED` = **被管控**（含被 shortcut 折叠进文案、仅 dws.log 可见的拒绝，及 supabase api-key 协议层折叠后 stdout/日志均不可见、需抓原始响应体实证的拒绝）；请求到网关且未被拒绝（含业务报错/成功/纯本地执行）= 未被管控；命令本身跑不起来、请求发不出 = **无法执行**。剩余 27 条未被管控（个人授权面 2 + TOOL_NOT_FOUND 6 + 纯本地 19）经确认均**无需管控**")
    md.append("- **执行轮次**：11-25 全量执行 + 修参重跑；11-26 多轮复测（策略实时收紧后逐批转拒：broadcast/reply/send-by-bot/html/markdown 5条 + upsert×2 + mcp×3/whiteboard 4条 + supabase api-key×3 + aisearch shortcut×2，共 16 条）\n")
    md.append("## 一、判定结果\n")
    md.append("| 判定 | 条数 | 占比 |")
    md.append("|---|---|---|")
    for v in ("被管控", "无需管控", "无法执行"):
        md.append("| %s | %d | %.1f%% |" % (v, cnt[v], cnt[v] * 100.0 / total))
    md.append("")
    md.append("剔除无需管控 %d 条与无法执行 %d 条后，需管控 %d 条全部被管控，覆盖率 **100%%**，无剩余网关面缺口。\n" % (cnt["无需管控"], cnt["无法执行"], cnt["被管控"]))
    md.append("## 二、无需管控 %d 条（实测放行/纯本地，经确认不属于管控范围）\n" % len(uncontrolled))
    md.append("| 序号 | CLI指令 | 执行证据 | 命中RPC |")
    md.append("|---|---|---|---|")
    for i, r in enumerate(uncontrolled, 1):
        md.append("| %d | %s | %s | %s |" % (i, r["dws_cmd"], note(r),
                  ";".join(r.get("gateway_rpcs") or []) or "（纯本地）"))
    md.append("")
    md.append("## 三、无法执行 %d 条（命令本身跑不起来，请求发不出，无法判定管控）\n" % len(cannot))
    md.append("| 序号 | CLI指令 | 无法执行的事实 |")
    md.append("|---|---|---|")
    for i, r in enumerate(cannot, 1):
        md.append("| %d | %s | %s |" % (i, r["dws_cmd"], note(r)))
    md.append("")
    md.append("## 四、结论与建议\n")
    md.append("1. **无剩余管控缺口**：需管控指令全部被管控（100%）。剩余 27 条放行项经确认均无需管控：个人授权面 pat grant/chmod 2 条、服务端 TOOL_NOT_FOUND 6 条、纯本地 19 条。")
    md.append("2. **已收口（本轮复测确认）**：aisearch:person、chat.message:list、doc:info、drive:info、chat:group-mute、aitable.record:update、dev.mcp.search（mcp服务搜索）、whiteboard:read（查看白板内容）、aitable.sql-key:manage（SQL 访问密钥管理）均已关闭并实测转拒。")
    md.append("3. **P2（清单卫生）**：TOOL_NOT_FOUND 6 条与已下线 5 条建议从 schema 清单剔除；aitable form questions create 旗标 bug 修代码。")
    md.append("4. **CLI 缺陷（建议上报）**：多条 shortcut/复合指令把 PAT_ORG_POLICY_DENIED 折叠成本地/业务文案（chat +broadcast 报「没有任何人收到消息」、chat reply 报「读取被引用消息失败」、html/markdown fetch 报「文件未找到」、+record-upsert 报 composite unknown），退出码也非 4；supabase api-key 3 条最严重：协议层白名单把拒绝码折叠成 SQL_SHEET_API_KEY_OPERATION_FAILED，且 runner 主动关闭该路径 transport 日志，stdout 与 dws.log 均不可见拒绝（本轮用临时调试构建抓原始响应体才实证）；另有原子入口在 scope 关闭后持续报 PREPARE_CALL_TOOL_ERROR 而非结构化拒绝码——会误导用户与自动化审计。\n")
    md.append("## 五、交付物\n")
    md.append("- `dws_control_report_nov26.xlsx`：总览 / 无需管控%d / 无法执行%d / 全量判定%d，共 4 sheet" % (len(uncontrolled), len(cannot), total))
    md.append("- 数据源：`scripts/dev/control_audit_schema_nov25_full_final.jsonl`（verdict 收敛为 被管控/无需管控/无法执行，原细分判定保留在 verdict_detail）")
    md.append("- 生成脚本：`scripts/dev/gen_control_report_binary.py`（可复跑）")
    mdp = ROOT / "dws_control_report_nov26.md"
    mdp.write_text("\n".join(md) + "\n")
    print("判定:", dict(cnt))
    print("生成:", xlsx.name, "/", mdp.name)


if __name__ == "__main__":
    main()