# -*- coding: utf-8 -*-
"""合成 指令 × tool_name × 权限点 三元组表（执行结果20 + 执行结果23 + 代码核实映射）。"""
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

# 指令, tool_name, scope, 权限名称, 模块, mcp_id/server, 备注
ROWS = [
    ("dws minutes upload create", "create_upload_session", "minutes.upload:create", "创建文件上传会话", "AI听记", "9383 / minutes", "返回 presignedUrl + STS（360s）；与 complete/cancel 配对"),
    ("dws minutes upload cancel", "cancel_upload_session", "minutes.upload:cancel", "取消文件上传会话", "AI听记", "9383 / minutes", "按 sessionId 取消未完成会话"),
    ("dws minutes +download", "query_minutes_audio_url", "minutes.get:info", "获取听记基础信息", "AI听记", "9383 / minutes", "每个 taskUuid 调一次取 OSS 地址；下载为本地 HTTP GET，不走 MCP"),
    ("dws minutes get audio", "query_minutes_audio_url", "minutes.get:info", "获取听记基础信息", "AI听记", "9383 / minutes", "与 +download 归一同一 rpc、同一权限点"),
    ("dws chat group rename", "update_group_name", "chat.group:rename", "修改群名称", "会话与群聊", "9665 / chat", "写操作；巡检同名复测不产生可见变更"),
    ("dws aitable app page create", "create_app_page", "aitable.dashboard:create", "仪表盘管理", "AI表格", "9555 / aitable", "应用模式页面创建；无 App 时服务端先幂等建默认 App"),
    ("dws aitable app page delete", "delete_app_page", "aitable.dashboard:create", "仪表盘管理", "AI表格", "9555 / aitable", "删除与创建共用同一权限点，未单列 destructive scope；级联删 Widget"),
    ("dws aitable form create", "create_form_view", "aitable.view:create", "视图管理", "AI表格", "9555 / aitable", "表单专用接口；view create FormDesigner 走 create_view 为另一 rpc"),
    ("dws aitable form delete", "delete_form_view", "aitable.view:create", "视图管理", "AI表格", "10282 / aitable-helper 与 9555 / aitable 双注册", "实际走 aitable-helper 适配器；两 mcp_id 挂同一权限点"),
    ("dws chat message download-media", "get_resource_download_url", "chat.message:list", "拉取会话消息内容", "会话与群聊", "9998 / im", "取临时 URL + 本地 HTTP GET；仅支持消息 mediaId"),
    ("dws chat +messages-resource-download", "get_resource_download_url", "chat.message:list", "拉取会话消息内容", "会话与群聊", "9998 / im", "mediaId 分支；与 download-media 归一同一 rpc、同一权限点"),
    ("dws dev mcp credential get", "mcp_credential_get", "dev.mcp.develop", "开放平台mcp开发", "开放平台", "10487 / mcpdev", "凭证账号详情查询"),
    ("dws dev mcp credential list", "mcp_credential_list", "dev.mcp.develop", "开放平台mcp开发", "开放平台", "10487 / mcpdev", "凭证账号列表查询"),
    ("dws aitable supabase api-key list", "list_sql_sheet_api_keys", "aitable.base.manager", "AI表格基础管理", "AI表格", "9555 / aitable", "仅返回凭据元数据（0/1 条），不含完整密钥；旧路径 aitable api-key list 为隐藏别名"),
]

HEADERS = ["指令", "tool_name", "权限点（scope）", "权限名称", "模块", "mcp_id / server", "备注"]
WIDTHS = [46, 30, 28, 22, 16, 34, 60]

wb = Workbook()
ws = wb.active
ws.title = "指令-toolName-权限点"

head_fill = PatternFill("solid", fgColor="1F3864")
head_font = Font(name="Microsoft YaHei", bold=True, color="FFFFFF", size=11)
body_font = Font(name="Microsoft YaHei", size=10)
thin = Side(style="thin", color="BFBFBF")
border = Border(left=thin, right=thin, top=thin, bottom=thin)
wrap = Alignment(wrap_text=True, vertical="top")

# 模块隔行底色
MODULE_TINT = {
    "AI听记": "E6F4F1",
    "会话与群聊": "E8F0FE",
    "AI表格": "F3E8FD",
    "开放平台": "FFF4DE",
}

for c, h in enumerate(HEADERS, 1):
    cell = ws.cell(row=1, column=c, value=h)
    cell.fill = head_fill
    cell.font = head_font
    cell.alignment = Alignment(vertical="center", wrap_text=True)
    cell.border = border
ws.row_dimensions[1].height = 26

for r, row in enumerate(ROWS, 2):
    tint = MODULE_TINT.get(row[4], "FFFFFF")
    for c, v in enumerate(row, 1):
        cell = ws.cell(row=r, column=c, value=v)
        cell.font = body_font
        cell.alignment = wrap
        cell.border = border
        cell.fill = PatternFill("solid", fgColor=tint)
        if c in (2, 3):
            cell.font = Font(name="Menlo", size=10)
    ws.row_dimensions[r].height = 42

for i, w in enumerate(WIDTHS, 1):
    ws.column_dimensions[get_column_letter(i)].width = w
ws.freeze_panes = "A2"
ws.auto_filter.ref = f"A1:G{len(ROWS) + 1}"

out = "/Users/muling.cs/IdeaProjects/dingtalk-workspace-cli/dws_cmd_toolname_scope.xlsx"
wb.save(out)
print(f"saved {out}: {len(ROWS)} rows x {len(HEADERS)} cols")