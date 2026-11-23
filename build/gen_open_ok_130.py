#!/usr/bin/env python3
# 从 DWS测试结果1113.xlsx「开放项测试」sheet 抽取 130 条 ✅ 可获取信息记录，
# 保留原表头，追加「指令（规范化）」「tool_name（补齐）」「补齐来源」三列。
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment

SRC = '/Users/muling.cs/Downloads/DWS测试结果1113.xlsx'
DST = '/Users/muling.cs/Downloads/DWS开放项测试-可获取信息130条.xlsx'

# 表内 toolName 为「未知（需审计关联）」的行，按 # 补齐（schema 声明面 / 代码实现面）
SUPPLEMENT = {
    15:  ('export_data', 'schema 声明（interface_ref.rpc_name）'),
    111: ('update_group_settings', '表内 #197 审计确认 + schema 声明'),
    124: ('list_bases', 'schema 声明'),
    125: ('get_base', 'schema 声明'),
    126: ('search_bases', 'schema 声明'),
    127: ('search_templates', 'schema 声明'),
    128: ('list_calendars', 'schema 声明'),
    130: ('get_calendar_detail', 'schema 声明'),
    131: ('list_calendar_events', 'schema 声明'),
    132: ('get_calendar_participants', 'schema 声明'),
    133: ('list_meeting_room_groups', 'schema 声明'),
    135: ('search_groups', '代码实现 internal/shortcut/chat/chat_group.go（im 服务）'),
    136: ('search_my_robots', 'schema 声明'),
    137: ('get_group_members + list_group_bots', '代码实现 internal/shortcut/smart/group_members.go（chat + bot 服务）'),
    139: ('search_messages', '代码实现 internal/shortcut/smart/search_msg.go（im 服务，回退 list_conversation_message_v2）'),
    141: ('get_current_user_profile', 'schema 声明'),
    142: ('search_open_platform_docs', 'schema 声明'),
    143: ('list_ding_messages', '代码实现 internal/shortcut/ding/ding.go（im 服务）'),
    146: ('search_documents', '代码实现 internal/shortcut/doc/doc.go'),
    147: ('list_files', '代码实现 internal/shortcut/drive/drive.go（drive 服务）'),
    148: ('get_dentry_info', '表内 #238 确认'),
    149: ('star_list', '表内 #246 确认'),
    151: ('list_permission', 'schema 声明（表内 #248 审计记为 list_permissions）'),
    152: ('list_by_keyword_and_time_range', '代码实现 internal/shortcut/minutes/minutes.go'),
    153: ('list_by_keyword_and_time_range', '代码实现 internal/shortcut/minutes/minutes.go（同 rpc，入参区分范围）'),
    154: ('list_audio_memos', 'schema 声明'),
    155: ('get_minutes_basic_info', '代码实现 minutes +detail --artifacts basic'),
    156: ('get_minutes_ai_summary', '代码实现 minutes +detail --artifacts summary'),
    158: ('list_minutes_todos', '代码实现 minutes +detail --artifacts todos'),
    159: ('get_minutes_transcription', '代码实现 minutes +detail --artifacts transcript'),
    160: ('get_minutes_basic_info', '代码实现 minutes +detail --ids 批量 basic（×2）'),
    161: ('list_user_visible_process', '代码实现 internal/shortcut/oa/oa.go'),
    162: ('get_submitted_instances', '代码实现 internal/shortcut/oa/smart.go'),
    166: ('get_available_report_templates', 'schema 声明'),
    168: ('get_received_report_list', 'schema 声明'),
    169: ('get_send_report_list', 'schema 声明'),
    173: ('get_user_todos_in_current_org', '代码实现 internal/shortcut/todo/todo.go'),
    174: ('get_todo_detail', 'schema 声明'),
    175: ('query_whiteboard', '表内 #281 确认'),
    176: ('list_wikiSpaces', '代码实现 internal/helpers/wiki.go（默认 orgWikiSpace；--type orgSpace/mySpace 路由 drive/list_spaces）'),
    178: ('query_busy_status', 'schema 声明'),
    179: ('query_available_meeting_room', 'schema 声明'),
    180: ('list_conversation_message_v2', '代码实现 internal/shortcut/smart/chat_messages.go'),
    181: ('get_todo_tasks', 'schema 声明'),
    184: ('get_template_details_by_name', 'schema 声明'),
    185: ('list_member', '代码实现 internal/shortcut/wiki/wiki.go（wiki 服务）'),
    196: ('—', '匿名 OSS 直连，无 MCP tools/call'),
    290: ('—', '长连接建连（event ready/connected），非 tools/call'),
    291: ('—', '本地授权操作，无 MCP tools/call'),
}


def normalize_cmd(cmd: str) -> str:
    """截取到第一个 flag 之前的命令路径；curl 等非 dws 行保留原样。"""
    if not cmd.startswith('dws '):
        return cmd
    out = []
    for tok in cmd.split():
        if tok.startswith('-'):
            break
        out.append(tok)
    return ' '.join(out)


wb = openpyxl.load_workbook(SRC, read_only=True, data_only=True)
ws = wb['开放项测试']
rows = list(ws.iter_rows(values_only=True))
header = list(rows[0])
ok = [r for r in rows[1:] if r[6] and '✅' in str(r[6])]
assert len(ok) == 130, f'expect 130, got {len(ok)}'

out = openpyxl.Workbook()
ows = out.active
ows.title = '可获取信息130条'
new_header = header + ['指令（规范化）', 'tool_name（补齐）', '补齐来源']
ows.append(new_header)

header_fill = PatternFill('solid', fgColor='DDEBF7')
supp_fill = PatternFill('solid', fgColor='FFF2CC')
for c in ows[1]:
    c.font = Font(bold=True)
    c.fill = header_fill
    c.alignment = Alignment(vertical='center')

for r in ok:
    num = r[0]
    cmd = str(r[5] or '')
    orig_tool = r[9]
    if orig_tool and str(orig_tool).strip() not in ('', '—', 'None'):
        tool_name = str(orig_tool)
        source = '表内调用链路原值'
    elif num in SUPPLEMENT:
        tool_name, source = SUPPLEMENT[num]
    else:
        tool_name, source = '未知（需审计关联）', '未补齐'
    row = list(r) + [normalize_cmd(cmd), tool_name, source]
    ows.append(row)
    if source not in ('表内调用链路原值',):
        for idx in (len(header) + 2, len(header) + 3):
            ows.cell(row=ows.max_row, column=idx).fill = supp_fill

# 列宽
widths = {1: 6, 2: 30, 3: 10, 4: 18, 5: 26, 6: 60, 7: 18, 8: 24, 9: 26,
          10: 30, 11: 70, 12: 34, 13: 8, 14: 60, 15: 50, 16: 24,
          17: 34, 18: 36, 19: 56}
for idx, w in widths.items():
    ows.column_dimensions[openpyxl.utils.get_column_letter(idx)].width = w
ows.freeze_panes = 'A2'
ows.auto_filter.ref = ows.dimensions

out.save(DST)
print('saved:', DST, 'rows:', ows.max_row - 1)