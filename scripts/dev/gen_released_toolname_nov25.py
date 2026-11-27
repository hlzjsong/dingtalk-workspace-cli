#!/usr/bin/env python3
"""梳理当前时点（nov25）所有策略放行指令并解析 toolName，交付 xlsx + csv。

放行口径：verdict ∈ {通过策略层(业务报错), 放行且成功}（请求真实到达网关且组织策略未拒绝）。
toolName 双源：实测网关 RPC（dws.log 归因，权威）+ schema 声明 interface_ref.rpc_name。
本地面放行（未发请求）单列第二张表，无网关 toolName。
"""
import csv
import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[2]
RECS = ROOT / "scripts/dev/control_audit_schema_nov25_full_final.jsonl"
IFACE = Path("/tmp/schema_iface_map.json")
OUT_XLSX = ROOT / "dws_released_toolname_nov25.xlsx"
OUT_CSV = ROOT / "dws_released_toolname_nov25.csv"

MINUTES_RECORD = {"minutes record start", "minutes record pause", "minutes record resume",
                  "minutes record stop", "minutes +record-start", "minutes +record-pause",
                  "minutes +record-resume", "minutes +record-stop", "minutes +record-wrap-up"}


def note_for(r, iface):
    cmd = r["dws_cmd"]
    rpcs = r.get("gateway_rpcs") or []
    decl = (iface.get(cmd) or {}).get("rpc")
    notes = []
    if cmd in MINUTES_RECORD:
        notes.append("共用中文 toolName「执行听记指令-发起AI听记录音」，靠 cmd 入参分派动作")
    if decl and decl not in rpcs:
        notes.append("主 RPC %s 未发出，实测为前置辅助调用" % decl)
    if (iface.get(cmd) or {}).get("mode") == "composite" and cmd not in MINUTES_RECORD:
        notes.append("复合流程，多 RPC 组合")
    if r["verdict"] == "放行且成功" and not r.get("yes_run") and r.get("effect") != "read":
        notes.append("沿用 11-24 执行结果（本轮未重跑，避免重复落地）")
    if cmd == "minutes +record-start":
        notes.append("accepted=true 但 bound=false，未绑定真实录音任务")
    return "；".join(notes)


def main():
    recs = [json.loads(l) for l in open(RECS)]
    iface = json.load(open(IFACE))
    passed = [r for r in recs if r["verdict"] in ("通过策略层(业务报错)", "放行且成功")]
    passed.sort(key=lambda r: r["dws_cmd"])
    local = [r for r in recs if r["verdict"] == "本地面放行(未发请求)"]
    local.sort(key=lambda r: r["dws_cmd"])

    rows = []
    for i, r in enumerate(passed, 1):
        cmd = r["dws_cmd"]
        info = iface.get(cmd) or {}
        rows.append([
            i, cmd.split()[0], cmd, r.get("canonical_path", ""),
            r.get("effect", ""), r["verdict"],
            ";".join(r.get("gateway_rpcs") or []),
            info.get("rpc") or "(composite/未声明)",
            info.get("product_id") or "",
            note_for(r, iface),
        ])
    headers = ["序号", "产品", "CLI指令", "canonical_path", "读写", "管控判定",
               "实测网关RPC(toolName)", "声明toolName", "服务", "备注"]
    with open(OUT_CSV, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(headers)
        w.writerows(rows)

    wb = Workbook()
    head_fill = PatternFill("solid", fgColor="1F4E79")
    head_font = Font(color="FFFFFF", bold=True)
    wrap = Alignment(wrap_text=True, vertical="top")

    def style_sheet(ws, widths):
        for c, width in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(c)].width = width
        for cell in ws[1]:
            cell.fill = head_fill
            cell.font = head_font
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = wrap

    ws = wb.active
    ws.title = "策略放行指令×toolName"
    ws.append(headers)
    for row in rows:
        ws.append(row)
    style_sheet(ws, [6, 12, 30, 34, 10, 18, 40, 30, 14, 50])

    ws2 = wb.create_sheet("本地面放行(无网关toolName)")
    ws2.append(["序号", "产品", "CLI指令", "判定", "说明"])
    for i, r in enumerate(local, 1):
        ws2.append([i, r["dws_cmd"].split()[0], r["dws_cmd"], r["verdict"],
                    "本机功能，设计上不走 MCP 网关，无服务端 toolName"])
    style_sheet(ws2, [6, 14, 32, 22, 50])
    wb.save(OUT_XLSX)

    uniq = sorted({x for r in passed for x in (r.get("gateway_rpcs") or [])})
    print("策略放行 %d 条指令，实测唯一 RPC %d 个；本地面 %d 条" % (len(passed), len(uniq), len(local)))
    print("交付:", OUT_XLSX.name, "/", OUT_CSV.name)


if __name__ == "__main__":
    main()