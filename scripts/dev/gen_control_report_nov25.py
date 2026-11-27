#!/usr/bin/env python3
"""Generate the full 1502-command org-control test report (xlsx + markdown).

Sheets: 报告总览 / 全量明细 / 被管控拒绝 / 未被管控明细 / 产品分布 / 权限点归并.
Every non-denied command carries an explicit "未管控原因" explanation.
"""
import json
import collections
from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[2]
DEV = ROOT / "scripts/dev"
RECS = [json.loads(l) for l in (DEV / "control_audit_schema_nov25_full_final.jsonl").open()]

# 17 条"通过策略层(业务报错)"的逐条业务失败子原因（已读完整输出核实）
BIZ_REASON = {
    "chat group user-settings set": "服务端工具未注册 TOOL_NOT_FOUND（im），换数据也无法成功",
    "contact org invite-info": "服务端工具未注册 TOOL_NOT_FOUND（contact），换数据也无法成功",
    "dev doc search": "服务端工具未注册 TOOL_NOT_FOUND（doc），换数据也无法成功",
    "dev mcp hsf method-list": "服务端工具未注册 TOOL_NOT_FOUND（mcpdev），换数据也无法成功",
    "dev mcp tool create-hsf": "服务端工具未注册 TOOL_NOT_FOUND（mcpdev），换数据也无法成功",
    "dev mcp tool update-hsf": "服务端工具未注册 TOOL_NOT_FOUND（mcpdev），换数据也无法成功",
    "aitable record upsert": "探针 baseId 非法/不存在（INVALID_BASE_ID），换真实 base 可成功",
    "aitable +record-upsert": "复合 upsert 执行失败（探针 base/table 不存在），换真实数据可成功",
    "chat message reply": "被引用消息读不到（探针消息 ID 假），换真实消息可成功",
    "chat message send-by-bot": "被引用消息读不到（探针消息 ID 假），换真实消息可成功",
    "html fetch": "探针 node-smoke 不存在，换真实文档节点可成功",
    "markdown fetch": "探针 node-smoke 不存在，换真实文档节点可成功",
    "mcp published tools": "探针 MCP 服务名不存在，换真实已发布服务可成功",
    "mcp published invoke": "探针 MCP 服务名不存在，换真实已发布服务可成功",
    "mcp url get": "探针 MCP 服务名不存在，换真实已发布服务可成功",
    "pat chmod": "PatAuthService 调用失败（PAT_AUTH_CALL_FAILED），需真实 scope/session",
    "chat group-mute-member": "实为本地缺 --mute-time 参数（辅助 RPC 已发），补参数后可继续",
    "whiteboard export-get": "策略开放；探针 jobId 不存在，换真实导出任务可成功",
}


def reason(r):
    v = r["verdict"]
    cmd = r["dws_cmd"]
    if v == "被管控拒绝":
        sc = r.get("scope") or ""
        sn = r.get("scope_name") or ""
        rc = r.get("reason_code") or "COMMAND_INACTIVE"
        scope_txt = f"{sc}（{sn}）" if sn else (sc or "对应权限点")
        return f"组织策略已关闭权限点 {scope_txt}，reasonCode={rc}（指令未启用）"
    if v == "通过策略层(业务报错)":
        return "策略开放（未管控）；" + BIZ_REASON.get(cmd, "探针数据/业务原因失败")
    if v == "放行且成功":
        return "策略开放（未管控）；真实执行成功，权限点仍开放，属配置缺口"
    if v == "本地面放行(未发请求)":
        return "纯本地命令，不发网关请求，天然不在组织管控体系内（无需管控）"
    if v == "本地校验拦截":
        b = r.get("blocker") or "需真实结构化数据"
        return f"参数未过本地校验，请求未发出，无法判定管控；blocker={b}"
    if v == "未发请求(待甄别)":
        b = r.get("blocker") or "需本机环境/真实数据"
        return f"请求未发出，无法判定管控；blocker={b}"
    if v == "超时":
        return "请求超时，未能判定管控状态"
    return v


def product(r):
    return r["dws_cmd"].split()[0]


def style_header(ws, widths):
    fill = PatternFill("solid", fgColor="1F4E79")
    font = Font(color="FFFFFF", bold=True)
    for c, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(c)].width = w
    for cell in ws[1]:
        cell.fill = fill
        cell.font = font
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")


HEADERS = ["序号", "产品", "CLI指令", "canonical_path", "读写", "管控判定",
           "退出码", "拒绝码", "权限点scope", "实测toolName", "是否到网关",
           "blocker", "管控/未管控原因", "执行argv"]


def row(i, r):
    return [i, product(r), r["dws_cmd"], r.get("canonical_path", ""),
            r.get("effect", ""), r["verdict"], r.get("exit_code", ""),
            r.get("reason_code", ""), r.get("scope", ""),
            ";".join(r.get("gateway_rpcs") or []),
            "是" if r.get("reached_gateway") else "否",
            r.get("blocker", ""), reason(r), " ".join(r.get("argv") or [])]


WIDTHS = [6, 12, 32, 34, 8, 20, 7, 20, 26, 34, 9, 24, 52, 50]


def add_sheet(wb, title, rows):
    ws = wb.create_sheet(title)
    ws.append(HEADERS)
    for i, r in enumerate(rows, 1):
        ws.append(row(i, r))
    style_header(ws, WIDTHS)
    return ws


def main():
    cnt = collections.Counter(r["verdict"] for r in RECS)
    total = len(RECS)
    denied = cnt["被管控拒绝"]
    wb = Workbook()

    # 1. 总览
    ws = wb.active
    ws.title = "报告总览"
    ws.append(["DWS 全量指令组织管控测试报告"])
    ws["A1"].font = Font(bold=True, size=14)
    meta = [
        ("测试组织", "胜利测试幼儿园（userId 31083463261219126）"),
        ("指令总数", total),
        ("测试时点", "2026-11-25（nov25 快照，策略持续收紧中）"),
        ("被管控拒绝", f"{denied}（{denied/total*100:.1f}%）"),
        ("未被管控/不可判定", total - denied),
        ("判定口径", "只看网关第③关是否返回 PAT_ORG_POLICY_DENIED；与业务成败无关"),
    ]
    ws.append([])
    for k, v in meta:
        ws.append([k, v])
    ws.append([])
    ws.append(["管控判定", "条数", "占比", "含义"])
    order = ["被管控拒绝", "通过策略层(业务报错)", "放行且成功", "本地面放行(未发请求)",
             "本地校验拦截", "未发请求(待甄别)", "超时"]
    meaning = {
        "被管控拒绝": "组织策略关闭权限点，网关返回 PAT_ORG_POLICY_DENIED",
        "通过策略层(业务报错)": "策略开放，请求到网关但业务失败（探针假ID/工具未注册）",
        "放行且成功": "策略开放且真实执行成功（配置缺口）",
        "本地面放行(未发请求)": "纯本地命令，不发请求，天然不受管控",
        "本地校验拦截": "参数未过本地校验，请求未发出，需真实数据才能判定",
        "未发请求(待甄别)": "需本机环境/密文/daemon 或错误折叠，请求未发出",
        "超时": "请求超时，未能判定",
    }
    for v in order:
        ws.append([v, cnt[v], f"{cnt[v]/total*100:.1f}%", meaning[v]])
    for c, w in enumerate([26, 50, 12, 60], 1):
        ws.column_dimensions[get_column_letter(c)].width = w
    for row_ in ws.iter_rows():
        for cell in row_:
            cell.alignment = Alignment(wrap_text=True, vertical="top")

    # 2-4. 明细 sheets
    add_sheet(wb, "全量明细", sorted(RECS, key=lambda r: r["dws_cmd"]))
    add_sheet(wb, "被管控拒绝", sorted([r for r in RECS if r["verdict"] == "被管控拒绝"], key=lambda r: r["dws_cmd"]))
    add_sheet(wb, "未被管控明细", sorted([r for r in RECS if r["verdict"] != "被管控拒绝"], key=lambda r: (r["verdict"], r["dws_cmd"])))

    # 5. 产品分布
    ws = wb.create_sheet("产品分布")
    ws.append(["产品", "总数", "被管控", "未管控/不可判定", "管控率"])
    prod = collections.defaultdict(lambda: [0, 0])
    for r in RECS:
        p = product(r)
        prod[p][0] += 1
        if r["verdict"] == "被管控拒绝":
            prod[p][1] += 1
    for p, (t, d) in sorted(prod.items(), key=lambda x: -x[1][0]):
        ws.append([p, t, d, t - d, f"{d/t*100:.0f}%"])
    style_header(ws, [16, 8, 10, 18, 10])

    # 6. 权限点归并（被管控的 scope）
    ws = wb.create_sheet("权限点归并")
    ws.append(["权限点scope", "权限名称", "被管控指令数", "涉及产品", "示例指令"])
    scope_map = collections.defaultdict(list)
    for r in RECS:
        if r["verdict"] == "被管控拒绝" and r.get("scope"):
            scope_map[r["scope"]].append(r)
    for sc, rs in sorted(scope_map.items(), key=lambda x: -len(x[1])):
        sn = next((x.get("scope_name") for x in rs if x.get("scope_name")), "")
        prods = ";".join(sorted({product(x) for x in rs}))
        ws.append([sc, sn, len(rs), prods, rs[0]["dws_cmd"]])
    style_header(ws, [30, 24, 14, 24, 32])

    out = ROOT / "dws_control_report_nov25.xlsx"
    wb.save(out)

    # Markdown 报告
    md = ["# DWS 全量指令组织管控测试报告", "",
          f"- 测试组织：胜利测试幼儿园（userId 31083463261219126）",
          f"- 指令总数：**{total}**",
          f"- 测试时点：2026-11-25（nov25 快照，组织策略持续收紧中）",
          f"- 判定口径：只看网关第③关是否返回 `PAT_ORG_POLICY_DENIED`，与业务成败无关", "",
          "## 一、总体结论", "",
          f"**被管控拒绝 {denied} 条，管控覆盖率 {denied/total*100:.1f}%。** 其余 {total-denied} 条未被管控或不可判定。", "",
          "| 管控判定 | 条数 | 占比 | 含义 |", "|---|---|---|---|"]
    for v in order:
        md.append(f"| {v} | {cnt[v]} | {cnt[v]/total*100:.1f}% | {meaning[v]} |")
    md += ["", "## 二、未被管控的原因分类", "",
           f"### 1. 策略开放但业务报错（{cnt['通过策略层(业务报错)']} 条）——权限点仍开放，属配置缺口",
           "请求到了网关、组织策略放行，只因探针假 ID / 对象不存在 / 服务端工具未注册而业务失败：",
           "- **服务端工具未注册 TOOL_NOT_FOUND（6 条）**：chat group user-settings set、contact org invite-info、dev doc search、dev mcp hsf method-list / tool create-hsf / tool update-hsf。换数据也无法成功。",
           "- **探针假 ID / 对象不存在**：aitable record upsert / +record-upsert、chat message reply / send-by-bot、html fetch / markdown fetch、mcp published tools / invoke / url get、whiteboard export-get。换真实数据可成功。",
           "- **业务服务调用失败（1 条）**：pat chmod（PAT_AUTH_CALL_FAILED）。", "",
           f"### 2. 策略开放且真实成功（{cnt['放行且成功']} 条）——最明确的配置缺口",
           "- `pat grant`（toolName `pat.grant`; `个人授权`）：个人授权 scope 仍开放，真实授权成功。", "",
           f"### 3. 本地面放行（{cnt['本地面放行(未发请求)']} 条）——天然不在管控体系内",
           "纯本地命令（读审计日志、本地校验/解析、本机 daemon/订阅管理、本地策略、whiteboard render 本地渲染），不发网关请求，组织管控对其无效，无需管控。", "",
           f"### 4. 本地校验拦截（{cnt['本地校验拦截']} 条）+ 未发请求待甄别（{cnt['未发请求(待甄别)']} 条）——不可自动判定",
           "请求未发出，无法判定管控。需真实结构化数据 / 本机绑定 / daemon / 真实密文 / 交互，或指令已下线（5 条 command_retired）/ 错误折叠（3 条 supabase）/ shortcut 已停用改用原子命令（pat +authorize、todo +upload-attachment）。", "",
           "### 5. 超时（1 条）", "",
           "## 三、被管控的拒绝原因", "",
           f"全部 {denied} 条均为网关返回 `PAT_ORG_POLICY_DENIED`：",
           f"- `COMMAND_INACTIVE`（指令未启用，管理员关闭对应 scope）：{sum(1 for r in RECS if r.get('reason_code')=='COMMAND_INACTIVE')} 条",
           f"- `COMMAND_NOT_INCLUDED`（指令未纳入授权范围）：{sum(1 for r in RECS if r.get('reason_code')=='COMMAND_NOT_INCLUDED')} 条",
           "- 其余为 shortcut 包装的策略拒绝（errors[] 内嵌 PAT 码）。", "",
           "## 四、交付物", "",
           "- Excel：`dws_control_report_nov25.xlsx`（6 sheet：报告总览 / 全量明细 / 被管控拒绝 / 未被管控明细 / 产品分布 / 权限点归并）",
           "- 逐条数据：`scripts/dev/control_audit_schema_nov25_full_final.csv`", ""]
    (ROOT / "dws_control_report_nov25.md").write_text("\n".join(md))
    print("报告生成:", out.name, "+ dws_control_report_nov25.md")
    print("口径:", dict(cnt))
    print("被管控 scope 数:", len(scope_map))


if __name__ == "__main__":
    main()