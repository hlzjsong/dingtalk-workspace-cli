#!/usr/bin/env python3
"""nov26 最终报告：合并 10 条探针指令复测修正后的全量管控审计报告。

修正口径（基于逐条真实响应体复测）：
- 8 条 composite/前置只读指令：探针假 ID 在前置只读 RPC 即业务失败中止，
  写动作从未触达 → 由「通过策略层(业务报错)」改判「未触达管控动作(前置失败)」。
- 2 条 aitable record upsert：合法格式 baseId 复测，写 RPC record_upsert
  已触达且策略放行（404 对象不存在，非管控拒绝）→ 维持「通过策略层」，
  根因指向 (scope, mcp_id) 双注册不同步。
产出：dws_control_report_nov26.md + dws_control_report_nov26.xlsx（5 sheet）。
"""
import json
import collections
import shutil
from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import gen_uncontrolled_reasons as ur

ROOT = Path(__file__).resolve().parents[2]
DEV = ROOT / "scripts/dev"
FINAL = DEV / "control_audit_schema_nov25_full_final.jsonl"

NEW_VERDICT = "未触达管控动作(前置失败)"

# 10 条复测专项：指令 -> (命中RPC, 真实报错, 是否触达写动作, 根因)
RECHECK = {
    "chat message reply": ("list_messages_by_ids",
        "读取被引用消息失败，无法确认其是否属于话题圈，已阻止发送 (topic_quote_guard_unavailable)",
        "否", "前置只读守卫失败即中止，写 send_personal_message 从未发出；所关写 scope 未被触发"),
    "chat message send-by-bot": ("list_messages_by_ids",
        "同上：引用消息读不到即中止",
        "否", "同上；真正写动作未触达"),
    "html fetch": ("get_document_info;get_file_info",
        "文件 node-smoke 在钉盘和知识库中均未找到",
        "否", "前置节点解析失败即中止，取内容动作未触达"),
    "markdown fetch": ("get_document_info;get_file_info",
        "同上：节点不存在",
        "否", "同上"),
    "mcp published invoke": ("get_mcp_server_url",
        "获取 MCP 服务地址: business error: success=false (server_key=mcp-meta)",
        "否", "前置取服务地址失败即中止，invoke 未触达"),
    "mcp published tools": ("get_mcp_server_url",
        "同上：服务名不存在",
        "否", "同上"),
    "mcp url get": ("get_mcp_server_url",
        "同上：服务名不存在",
        "否", "命中 RPC 即只读本体，其 scope 在命中 mcp_id 上开放"),
    "whiteboard export-get": ("query_export_job",
        "B_EXPORT_DOCUMENT_JOB_NOT_FOUND (jobId=job1)",
        "否", "命中 RPC 即只读查询本体，其 scope 在命中 mcp_id 上开放"),
    "aitable record upsert": ("record_upsert",
        "合法格式 baseId 复测 → getDentryDTO returns null (code: 404)，非管控拒绝",
        "是", "写 RPC 已触达且策略放行；record_upsert 在 9555/aitable 与 10282/aitable-helper 双注册，疑似所关 mcp_id 与命中 mcp_id 不一致"),
    "aitable +record-upsert": ("record_upsert",
        "同上",
        "是", "同上"),
}
RECLASSIFY = {c for c, v in RECHECK.items() if v[2] == "否"}


def apply_corrections():
    recs = [json.loads(l) for l in FINAL.open()]
    shutil.copy(FINAL, FINAL.with_suffix(".jsonl.bak_nov26"))
    for r in recs:
        cmd = r["dws_cmd"]
        if cmd in RECHECK:
            rpc, err, reached, cause = RECHECK[cmd]
            r["recheck_nov26"] = {"hit_rpc": rpc, "raw_error": err,
                                  "reached_write": reached == "是", "root_cause": cause}
            if cmd in RECLASSIFY:
                r["prev_verdict_nov26"] = r["verdict"]
                r["verdict"] = NEW_VERDICT
    with FINAL.open("w") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return recs


# 覆盖原因映射：8 条改判项 + 2 条 upsert 证据更新
ur.LOCAL.update({
    "chat message reply": ("未触达管控动作", "前置只读守卫 list_messages_by_ids 读不到假引用消息即中止，写动作从未发出；所关写 scope 未被触发", "是(需真实对象)", "需真实消息 ID 让前置通过，或关前置只读 scope chat.message:list"),
    "chat message send-by-bot": ("未触达管控动作", "同上：引用消息读不到即中止，send_personal_message 未触达", "是(需真实对象)", "同上"),
    "html fetch": ("未触达管控动作", "前置 get_document_info/get_file_info 解析假节点失败即中止，取内容动作未触达", "是(需真实对象)", "需真实节点 ID，或关前置只读 scope doc:info / drive:info"),
    "markdown fetch": ("未触达管控动作", "同上", "是(需真实对象)", "同上"),
    "mcp published invoke": ("未触达管控动作", "前置 get_mcp_server_url 取假服务地址失败即中止，invoke 未触达", "是(需真实对象)", "需真实已发布 MCP 服务名，或关 mcp-meta 前置 scope"),
    "mcp published tools": ("未触达管控动作", "同上", "是(需真实对象)", "同上"),
    "mcp url get": ("未触达管控动作", "命中只读 RPC get_mcp_server_url 本体，假服务名业务报错；该只读 scope 在命中 mcp_id 上开放", "是(需真实对象)", "关 get_mcp_server_url 所绑 scope（核对 mcp_id）"),
    "whiteboard export-get": ("未触达管控动作", "命中只读查询 query_export_job 本体，假 jobId 报 JOB_NOT_FOUND；该 scope 在命中 mcp_id 上开放", "是(需真实对象)", "关 query_export_job 双绑定 drive.node:download(9629) 与 doc.export:data(9704)"),
})
ur.BIZ["aitable record upsert"] = ("策略放行(写RPC已触达)", "合法格式 baseId 复测：record_upsert 到达工具返回 404 getDentryDTO null，非管控拒绝 → 命中 mcp_id 上 aitable.record:update 仍开放", "是(需真实对象)", "按 (scope,mcp_id) 核对双注册：9555/aitable 与 10282/aitable-helper 两侧同 scope 都需关闭")
ur.BIZ["aitable +record-upsert"] = ur.BIZ["aitable record upsert"]

ORDER = {"通过策略层(业务报错)": 0, "放行且成功": 1, NEW_VERDICT: 2,
         "本地校验拦截": 3, "未发请求(待甄别)": 4, "本地面放行(未发请求)": 5, "超时": 6}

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


def main():
    recs = apply_corrections()
    cnt = collections.Counter(r["verdict"] for r in recs)
    total = len(recs)
    denied = cnt["被管控拒绝"]
    open_confirmed = cnt["通过策略层(业务报错)"] + cnt["放行且成功"]
    undetermined = cnt[NEW_VERDICT] + cnt["本地校验拦截"] + cnt["未发请求(待甄别)"] + cnt["超时"]
    local_face = cnt["本地面放行(未发请求)"]

    wb = Workbook()
    # ---- Sheet1 审计总览 ----
    ws = wb.active
    ws.title = "审计总览"
    ws.append(["项目", "内容"])
    meta = [
        ("审计对象", "dws schema 全量指令（含 shortcut），共 %d 条" % total),
        ("组织 / 账号", "胜利测试幼儿园 / userId 31083463261219126"),
        ("审计日期", "2026-11-25 全量执行；2026-11-26 修参重跑 + 10 条探针指令复测修正"),
        ("判定方法", "四道关模型：①本地参数校验 → ②确认门槛(--yes) → ③组织策略管控(网关前置) → ④真实业务服务。「被管控」只认第③关结构化拒绝码 PAT_ORG_POLICY_DENIED（reasonCode=COMMAND_INACTIVE 等），与业务成败无关"),
        ("探针口径修正(nov26)", "composite 指令执行顺序为「先前置只读校验对象 → 再发写动作」。探针假 ID 在前置只读步骤即失败中止时，不能据此判定写 scope 开放；8 条由「通过策略层」改判「未触达管控动作(前置失败)」"),
        ("", ""),
        ("判定分布", "条数"),
    ]
    for k, v in meta:
        ws.append([k, v])
    for v, n in sorted(cnt.items(), key=lambda x: ORDER.get(x[0], 9)):
        ws.append([v, n])
    ws.append(["", ""])
    ws.append(["确认被管控", "%d 条（%.1f%%）" % (denied, denied * 100.0 / total)])
    ws.append(["确认策略开放", "%d 条（业务报错 %d + 真实成功 %d）" % (open_confirmed, cnt["通过策略层(业务报错)"], cnt["放行且成功"])])
    ws.append(["未触达/不可判定", "%d 条（前置失败 %d + 本地校验 %d + 待甄别 %d + 超时 %d）" % (undetermined, cnt[NEW_VERDICT], cnt["本地校验拦截"], cnt["未发请求(待甄别)"], cnt["超时"])])
    ws.append(["纯本地(天然不在管控体系)", "%d 条" % local_face])
    style_sheet(ws, [30, 110])

    # ---- Sheet2 10条复测专项 ----
    ws2 = wb.create_sheet("10条复测专项")
    ws2.append(["序号", "CLI指令", "实际命中RPC", "真实报错(响应体)", "是否触达写动作", "修正后判定", "根因"])
    for i, (cmd, (rpc, err, reached, cause)) in enumerate(RECHECK.items(), 1):
        verdict = NEW_VERDICT if cmd in RECLASSIFY else "通过策略层(业务报错)"
        ws2.append([i, cmd, rpc, err, reached, verdict, cause])
    style_sheet(ws2, [6, 30, 30, 56, 14, 26, 60])

    # ---- Sheet3 未管控明细与原因 ----
    nd = [r for r in recs if r["verdict"] != "被管控拒绝"]
    nd.sort(key=lambda r: (ORDER.get(r["verdict"], 9), r["dws_cmd"]))
    ws3 = wb.create_sheet("未管控明细与原因")
    ws3.append(["序号", "产品", "CLI指令", "管控判定", "原因类别",
                "不能执行用例的具体原因", "是否参数问题", "修参处理结果", "实测toolName"])
    cats = collections.Counter()
    for i, r in enumerate(nd, 1):
        cat, why, isparam, fix = ur.detail(r)
        cats[cat] += 1
        ws3.append([i, r["dws_cmd"].split()[0], r["dws_cmd"], r["verdict"], cat,
                    why, isparam, fix, ";".join(r.get("gateway_rpcs") or [])])
    style_sheet(ws3, [6, 12, 32, 26, 18, 60, 14, 44, 30])

    # ---- Sheet4 全量判定 ----
    ws4 = wb.create_sheet("全量判定1502")
    ws4.append(["序号", "产品", "CLI指令", "管控判定", "exit", "到网关", "命中RPC", "拒绝码/原因"])
    allr = sorted(recs, key=lambda r: (ORDER.get(r["verdict"], -1), r["dws_cmd"]))
    for i, r in enumerate(allr, 1):
        ws4.append([i, r["dws_cmd"].split()[0], r["dws_cmd"], r["verdict"],
                    r.get("exit_code"), "是" if r.get("reached_gateway") else "否",
                    ";".join(r.get("gateway_rpcs") or []),
                    r.get("reason_code") or r.get("code") or ""])
    style_sheet(ws4, [6, 12, 36, 26, 6, 8, 34, 26])

    # ---- Sheet5 收口建议 ----
    ws5 = wb.create_sheet("收口建议")
    ws5.append(["优先级", "问题", "涉及指令/RPC", "建议动作"])
    actions = [
        ("P0", "写 RPC 已触达但策略放行：(scope,mcp_id) 双注册不同步",
         "aitable record upsert / +record-upsert → record_upsert (aitable.record:update)",
         "按 (scope,mcp_id) 二元组核对：9555/aitable 与 10282/aitable-helper 两侧同一 scope 都关闭；只关一侧即形成绕过面"),
        ("P0", "个人授权 scope 仍开放且真实执行成功",
         "pat grant（放行且成功 1 条）",
         "关闭对应个人授权 scope；这是最明确的配置缺口"),
        ("P1", "composite 指令前置只读 RPC 放行，写动作未触达",
         "chat reply/send-by-bot → list_messages_by_ids (chat.message:list@9998/im)；html/markdown fetch → get_document_info/get_file_info (doc:info / drive:info)",
         "两条路线：①关前置只读 scope，在只读步骤直接拦下；②用真实对象 ID 复测写 scope 是否生效。仅关写 scope 无法在前置步骤拦截"),
        ("P1", "只读本体 RPC 的 scope 在命中 mcp_id 上开放",
         "mcp url get / published invoke / published tools → get_mcp_server_url (mcp-meta)；whiteboard export-get → query_export_job",
         "query_export_job 双绑定 drive.node:download(9629) 与 doc.export:data(9704) 需同时关闭；get_mcp_server_url 核对 mcp-meta 侧 scope 配置"),
        ("P2", "服务端工具未注册（TOOL_NOT_FOUND）",
         "chat group user-settings set、contact org invite-info、dev doc search、dev mcp hsf method-list / create-hsf / update-hsf（6 条）",
         "任何参数都无法成功，无管控风险；建议服务端补齐注册或从指令清单剔除"),
        ("P2", "指令已下线 / shortcut 已停用",
         "chat thread promote、contract review ×4（下线 5 条）；pat +authorize、todo +upload-attachment、ding +send-by-message（停用 3 条）",
         "从清单剔除或改用替代原子命令"),
        ("P2", "CLI 旗标与 schema 不一致 bug",
         "aitable form questions create（schema 声明了 Cobra 不存在的 --wait-timeout）",
         "修代码对齐旗标，非参数问题"),
        ("P3", "纯本地命令天然不在管控体系",
         "audit ×3、event 本地 ×4、dev connect 本地 ×3 等 19 条",
         "不发网关请求，无需管控；如需限制应走本机策略"),
        ("P3", "需本机环境/真实内容才能判定",
         "本机绑定 7、交互/daemon/订阅 3、能力不可用 3、错误折叠 3、真实内容/收件人/密文 3、本地校验 15、待甄别 13、超时 1",
         "逐条配环境或造真实数据后复测；当前不可判定不等于未被管控"),
    ]
    for a in actions:
        ws5.append(list(a))
    style_sheet(ws5, [8, 44, 60, 70])

    xlsx = ROOT / "dws_control_report_nov26.xlsx"
    wb.save(xlsx)

    # ---- Markdown 报告 ----
    md = []
    md.append("# DWS 全量指令组织管控审计报告（nov26 最终版）\n")
    md.append("- **审计对象**：dws schema 全量 %d 条指令（含 shortcut）" % total)
    md.append("- **组织 / 账号**：胜利测试幼儿园 / userId 31083463261219126")
    md.append("- **时间**：2026-11-25 全量执行；11-26 修参重跑 + 10 条探针指令复测修正")
    md.append("- **判定方法**：四道关模型（本地校验 → 确认门槛 → 组织策略管控 → 业务服务），「被管控」只认第③关结构化拒绝码 `PAT_ORG_POLICY_DENIED`，与业务成败无关\n")
    md.append("## 一、判定分布\n")
    md.append("| 判定 | 条数 | 占比 |")
    md.append("|---|---|---|")
    for v, n in sorted(cnt.items(), key=lambda x: ORDER.get(x[0], 9)):
        md.append("| %s | %d | %.1f%% |" % (v, n, n * 100.0 / total))
    md.append("")
    md.append("- **确认被管控：%d 条（%.1f%%）**" % (denied, denied * 100.0 / total))
    md.append("- **确认策略开放：%d 条**（业务报错 %d + 真实成功 %d）" % (open_confirmed, cnt["通过策略层(业务报错)"], cnt["放行且成功"]))
    md.append("- **未触达/不可判定：%d 条**（前置失败 %d + 本地校验 %d + 待甄别 %d + 超时 %d）" % (undetermined, cnt[NEW_VERDICT], cnt["本地校验拦截"], cnt["未发请求(待甄别)"], cnt["超时"]))
    md.append("- **纯本地（天然不在管控体系）：%d 条**\n" % local_face)
    md.append("## 二、nov26 关键修正：10 条探针指令复测\n")
    md.append("背景：管理后台确认相关 scope 均已关闭，但此前审计将这 10 条标为「通过策略层(业务报错)=策略开放」。逐条抓取真实响应体复测后修正：\n")
    md.append("| 指令 | 命中RPC | 真实报错 | 触达写动作 | 修正后判定 |")
    md.append("|---|---|---|---|---|")
    for cmd, (rpc, err, reached, _cause) in RECHECK.items():
        verdict = NEW_VERDICT if cmd in RECLASSIFY else "通过策略层(业务报错)"
        md.append("| %s | %s | %s | %s | %s |" % (cmd, rpc, err, reached, verdict))
    md.append("")
    md.append("**两类根因**：\n")
    md.append("1. **前 8 条（composite/前置只读）**：探针假 ID 在前置只读 RPC 即业务失败中止，写动作从未发出，所关写 scope 根本没被触发。此前「策略开放」属误判，改判「未触达管控动作(前置失败)」。")
    md.append("2. **后 2 条（aitable upsert）**：合法格式 baseId 复测，写 RPC `record_upsert` 已触达且策略放行（404 对象不存在，非管控拒绝）→ 命中 mcp_id 上 `aitable.record:update` 仍开放；该 RPC 在 9555/aitable 与 10282/aitable-helper 双注册，疑似所关 mcp_id 与命中 mcp_id 不一致。\n")
    md.append("**共同点**：CLI 实际命中 RPC 所绑定的 `(scope, mcp_id)` 在网关侧仍开放，与后台关闭的那条不是同一条。管控收口必须按二元组核对，不能只看 scope 名。\n")
    md.append("## 三、未管控 %d 条原因分类\n" % len(nd))
    md.append("| 原因类别 | 条数 |")
    md.append("|---|---|")
    for c, n in cats.most_common():
        md.append("| %s | %d |" % (c, n))
    md.append("")
    md.append("## 四、收口建议（按优先级）\n")
    md.append("| 优先级 | 问题 | 建议动作 |")
    md.append("|---|---|---|")
    for p, prob, _cmds, act in actions:
        md.append("| %s | %s | %s |" % (p, prob, act))
    md.append("")
    md.append("## 五、交付物\n")
    md.append("- `dws_control_report_nov26.xlsx`：审计总览 / 10条复测专项 / 未管控明细与原因(%d) / 全量判定1502 / 收口建议，共 5 sheet" % len(nd))
    md.append("- `dws_control_report_nov26.md`：本报告")
    md.append("- 数据源：`scripts/dev/control_audit_schema_nov25_full_final.jsonl`（已写入 recheck_nov26 修正，修正前备份 `.bak_nov26`）")
    md.append("- 生成脚本：`scripts/dev/gen_control_report_nov26.py`（可复跑）")
    mdp = ROOT / "dws_control_report_nov26.md"
    mdp.write_text("\n".join(md) + "\n")

    print("判定分布:", dict(cnt))
    print("未管控:", len(nd), "原因分类:", dict(cats))
    print("生成:", xlsx.name, "/", mdp.name)


if __name__ == "__main__":
    main()