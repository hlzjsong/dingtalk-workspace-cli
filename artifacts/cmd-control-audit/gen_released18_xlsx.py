#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 R10 轮 18 条真实放行指令的 toolName + 使用场景 Excel。

toolName 来源：schema interface_ref.rpc_name（3 条）+ 代码调用点兜底（15 条，
shortcut/attendance/unpinned adapter 的 rpc 不在 schema pin 内）。
使用场景来源：schema 声明的 use_when[0]（缺省回退 agent_summary）。
"""
import json
import os

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = os.path.dirname(os.path.abspath(__file__))
WS = os.path.dirname(os.path.dirname(ROOT))

# (cli_path, 实测完整指令, toolName, 服务, 本轮结果)
ROWS = [
    ("aitable form list",
     'dws aitable form list --base-id R1zknDm0WR3e9YpECdkKkvpQVBQEx5rG --table-id hERWDMS',
     "list_form_views", "aitable-helper", "rc=0 放行（只读）"),
    ("aitable entity search",
     'dws aitable entity search --entity-type PERSON --keyword 秦磊',
     "search_entities", "aitable", "rc=0 放行（只读）"),
    ("attendance +get-approve-template",
     'dws attendance +get-approve-template --type leave',
     "query_at_approve_template", "attendance-wukong", "rc=0 放行（只读，返回真实审批模板）"),
    ("attendance +get-complex-overtime-setting",
     'dws attendance +get-complex-overtime-setting --users userId1,userId2 --work-date 2026-08-31',
     "get_complex_overtime_setting", "attendance-wukong", "rc=0 放行（只读，返回真实加班规则）"),
    ("attendance approve supply-plans",
     'dws attendance approve supply-plans --time "2026-08-05 04:00"',
     "match_plans_for_supply", "attendance-wukong", "rc=0 放行（只读）"),
    ("attendance overtime get",
     'dws attendance overtime get --overtime-id 12345',
     "get_overtime_rule_detail", "attendance-wukong", "rc=0 放行（只读）"),
    ("calendar +book-search",
     'dws calendar +book-search --query "项目"',
     "search_calendar", "calendar", "rc=0 放行（只读）"),
    ("calendar +room-search",
     'dws calendar +room-search --room-name 永澄亭',
     "search_rooms", "calendar", "rc=0 放行（只读）"),
    ("chat category batch-info",
     'dws chat category batch-info --category-ids 123,456',
     "get_conv_categories_info", "im", "rc=0 放行（只读）"),
    ("chat category create-smart",
     'dws chat category create-smart --name "项目群" --keywords "项目,交付" --yes',
     "create_smart_conv_category", "im", "rc=0 写操作真实落地：categoryId=1795056645107；CLI delete 被组织策略拒绝"),
    ("chat category list-by-conv",
     'dws chat category list-by-conv --conversation-id cid5ciqoOtl+1RwWHI7b0MEog==',
     "list_conv_categories_by_conv", "im", "rc=0 放行（只读）"),
    ("contract import batch-result",
     'dws contract import batch-result --task-id DWFAKE0000000000000000000000 --format json',
     "getBatchImportContractResult", "contract", "rc=0 放行（只读）"),
    ("contract project import-result",
     'dws contract project import-result --task-id DWFAKE0000000000000000000000 --format json',
     "getImportProjectResult", "contract", "rc=0 放行（只读）"),
    ("contract subject detect-risk",
     'dws contract subject detect-risk --subject-name "北京示例科技有限公司" --format json',
     "detectSubjectRisk", "contract", "rc=0 放行（只读）"),
    ("contract subject import-result",
     'dws contract subject import-result --task-id DWFAKE0000000000000000000000 --format json',
     "getImportSubjectResult", "contract", "rc=0 放行（只读）"),
    ("contract subject list",
     'dws contract subject list --current-page 1 --page-size 20 --format json',
     "querySubjects", "contract", "rc=0 放行（只读）"),
    ("mail user batch-get",
     'dws mail user batch-get --org-emails alice@example.com,bob@example.com',
     "batch_get_users_by_org_emails", "mail", "rc=0 放行（只读）"),
    ("mail user get",
     'dws mail user get --org-email zhangsan@example.com',
     "get_user_by_org_email", "mail", "rc=0 放行（只读）"),
]

schema = json.load(open(os.path.join(ROOT, "schema_all.json"), encoding="utf-8"))
tools = {}


def walk(o):
    if isinstance(o, dict):
        if "cli_path" in o and "canonical_path" in o:
            tools[o["cli_path"]] = o
        for v in o.values():
            walk(v)
    elif isinstance(o, list):
        for v in o:
            walk(v)


walk(schema)

wb = Workbook()
ws = wb.active
ws.title = "R10真实放行18条"
headers = ["序号", "产品", "CLI 指令（实测参数）", "toolName（服务端 rpc）", "服务",
           "使用场景", "读写", "本轮实测结果"]
ws.append(headers)
for i, (path, cmd, rpc, service, result) in enumerate(ROWS, 1):
    t = tools.get(path, {})
    uw = t.get("use_when") or []
    scene = uw[0] if uw else (t.get("agent_summary") or t.get("description") or "")
    summary = t.get("agent_summary") or ""
    if summary and summary not in scene:
        scene = summary + "；" + scene
    ws.append([i, path.split(" ")[0], cmd, rpc, service, scene,
               t.get("effect", "read"), result])

head_fill = PatternFill("solid", fgColor="1F4E79")
head_font = Font(color="FFFFFF", bold=True)
for c in ws[1]:
    c.fill = head_fill
    c.font = head_font
    c.alignment = Alignment(vertical="center", wrap_text=True)
band = PatternFill("solid", fgColor="DDEBF7")
for r in range(2, ws.max_row + 1):
    for c in ws[r]:
        c.alignment = Alignment(vertical="top", wrap_text=True)
        if r % 2 == 0:
            c.fill = band
widths = [6, 12, 62, 32, 18, 70, 8, 46]
for i, w in enumerate(widths, 1):
    ws.column_dimensions[get_column_letter(i)].width = w
ws.freeze_panes = "A2"
ws.auto_filter.ref = "A1:H%d" % ws.max_row

out = os.path.join(WS, "dws_r10_released18_toolname.xlsx")
wb.save(out)
print("saved", out, "rows=", ws.max_row - 1)