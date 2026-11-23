#!/usr/bin/env python3
"""Final consolidation: toolName -> dws CLI command reverse-mapping deliverable."""
import json, os, re, subprocess
from collections import defaultdict

AUD = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(AUD))
names = [l.strip() for l in open(os.path.join(AUD, 'toolnames_r19.txt')) if l.strip()]
s1 = json.load(open(os.path.join(AUD, 'reverse_r19_stage1.json')))
s2 = json.load(open(os.path.join(AUD, 'reverse_r19_stage2.json')))
schema = json.load(open(os.path.join(AUD, 'schema_all.json')))

# ---------- A: schema rpc direct matches ----------
A = {}
for n, es in s1['matched'].items():
    A[n] = {
        'cmds': sorted({e['cli_path'] for e in es}),
        'product': es[0]['product'],
        'service': es[0].get('service') or '',
        'effect': es[0].get('effect') or '',
        'basis': 'schema interface_ref（rpc 名直接命中）',
        'note': '',
    }

# shortcut equivalents / internal reuse for A (grep literals in internal/shortcut)
hits = defaultdict(list)
nl = list(A.keys())
for i in range(0, len(nl), 40):
    chunk = nl[i:i+40]
    pat = '|'.join(re.escape(n) for n in chunk)
    r = subprocess.run(['grep', '-rn', '-E', pat, os.path.join(ROOT, 'internal/shortcut')],
                       capture_output=True, text=True)
    for line in r.stdout.splitlines():
        if '_test.go:' in line:
            continue
        m = re.match(r'^(.*?):(\d+):(.*)$', line)
        if not m:
            continue
        p, ln, content = m.group(1), int(m.group(2)), m.group(3)
        for n in chunk:
            if re.search(r'["`]' + re.escape(n) + r'["`]', content):
                hits[n].append((p, ln))
fc = {}
def lines(p):
    if p not in fc:
        fc[p] = open(p, encoding='utf-8', errors='replace').read().splitlines()
    return fc[p]
for n, ls in hits.items():
    cmds = set()
    for p, ln in ls:
        L = lines(p)
        for i in range(ln - 1, -1, -1):
            m = re.search(r'^\s*Command:\s*"([^"]+)"', L[i])
            if m:
                svc = None
                for j in range(i, max(-1, i - 8), -1):
                    mm = re.search(r'^\s*Service:\s*"([^"]+)"', L[j])
                    if mm:
                        svc = mm.group(1); break
                if svc:
                    cmds.add(f'{svc} {m.group(1)}')
                break
    A[n]['shortcuts'] = sorted(cmds)

# ---------- B: identity-name (market name) matches ----------
B_EXTRA_SHORTCUT = {
    'edit_message': ['chat +messages-edit'],
    'list_files': ['drive +list（另被 drive status/latest、+recycle-restore 内部复用）'],
    'get_employee_career': ['hrbrain +profile-career'],
    'get_profile_metadata': ['hrbrain +profile-metadata'],
    'query_profile_data': ['hrbrain +query-profile'],
    'search_employees': ['hrbrain +search-employees', 'hrbrain +search-employees-structured'],
    'get_search_fields': ['hrbrain +search-fields'],
    'send_personal_emotion': [],
    'favorite_personal_emotion': ['本地图片走 --file-path 时前置 upload_media'],
}
B_NOTE = {
    'list_pending_approvals': '市场名；实际发出 rpc 为 get_todo_tasks',
    'get_employee_career': 'hrbrain shortcut 下游可用性标记 unavailable',
    'get_profile_metadata': 'hrbrain shortcut 下游可用性标记 unavailable',
    'query_profile_data': 'hrbrain shortcut 下游可用性标记 unavailable',
    'search_employees': 'hrbrain shortcut 下游可用性标记 unavailable',
    'get_search_fields': 'hrbrain shortcut 下游可用性标记 unavailable',
    'favorite_personal_emotion': '--file-path 传本地图片时先经 dingtalk-file/upload_media 上传',
}
B = {}
for n, es in s2['resolved'].items():
    rpcs = sorted({e.get('rpc') or '—' for e in es})
    note = B_NOTE.get(n, '')
    if rpcs and rpcs != ['—'] and rpcs != [n]:
        note = (note + '；' if note else '') + '实际 rpc: ' + '/'.join(rpcs)
    B[n] = {
        'cmds': sorted({e['cli_path'] for e in es}),
        'shortcuts': B_EXTRA_SHORTCUT.get(n, []),
        'product': es[0]['product'],
        'service': '',
        'effect': es[0].get('effect') or '',
        'basis': 'schema 身份名（清单名=工具身份名，非 rpc 名）',
        'note': note,
    }

# ---------- C: code call-site resolved (manually verified) ----------
def c(cmds, shortcuts, product, service, effect, note=''):
    return {'cmds': cmds, 'shortcuts': shortcuts, 'product': product,
            'service': service, 'effect': effect,
            'basis': '代码调用点回溯（callMCP* 字面量）', 'note': note}

C = {
 'get_message_crypto_policy': c([], ['chat message list / list-all / search-advanced', 'chat +messages-list', 'chat +chat-messages', 'chat +search-msg', 'chat +at-me'], 'chat', 'im', 'read', '无独立指令；仅作为消息读取链路的前置解密策略决策（PolicyDecision）伴随出现'),
 'batch_ding_decrypt_messages': c(['chat crypto decrypt'], ['chat message list / list-all / search-advanced（内嵌自动批量解密）', 'chat +messages-list', 'chat +chat-messages', 'chat +search-msg', 'chat +at-me'], 'chat', 'im', 'write(解密取明文)', '单条显式解密也复用该 batch rpc；显式 decrypt 不回查策略'),
 'get_user_todos': c(['todo task list --query-all'], [], 'todo', 'todo', 'read', '默认发 get_user_todos_in_current_org；仅 --query-all 时改发 get_user_todos（本地路由旗标）'),
 'get_report_columns_value': c(['attendance report query-data'], ['attendance +query-report-data'], 'attendance', 'attendance-wukong', 'read', ''),
 'init_conversation_file_upload': c(['chat conversation-file upload', 'chat message send --file', 'chat message send-by-bot --file'], ['chat +messages-send --file'], 'chat', 'im', 'write', '三步复合上传第 1 步（init→HTTP PUT→commit），与 commit_conversation_file_upload 永远成对；无各自独立指令'),
 'commit_conversation_file_upload': c(['chat conversation-file upload', 'chat message send --file', 'chat message send-by-bot --file'], ['chat +messages-send --file'], 'chat', 'im', 'write', '三步复合上传第 3 步，同上'),
 'upload_media': c(['oa approval image upload', 'chat emotion favorite --file-path'], [], 'oa/chat', 'dingtalk-file', 'write', '图片上传原语；OA 审批图片与个人收藏表情本地图片两处入口'),
 'get_mailbox_profile': c(['mail mailbox profile'], [], 'mail', 'mail', 'read', ''),
 'get_checkin_record': c(['attendance checkin records'], ['attendance +get-checkin-record'], 'attendance', 'attendance-wukong', 'read', '外勤签到记录，非考勤打卡'),
 'get_record_write_result': c(['aitable +record-write-result'], ['aitable +record-batch-create / +record-batch-update / +record-upsert（写后核对步）', 'aitable +build-plan / +build-plan-verify（verify 步）'], 'aitable', 'aitable', 'read', '写后只读核对工具；独立入口为 +record-write-result'),
 'get_class_detail': c(['attendance class get'], ['attendance +get-class'], 'attendance', 'attendance-wukong', 'read', '此处 class 为考勤班次，非教育班级'),
 'get_mcp_server_url': c(['mcp url get'], [], 'mcp', '', 'read', ''),
 'get_group_detail': c(['attendance group get'], ['attendance +get-group'], 'attendance', 'attendance-wukong', 'read', '考勤组全量信息'),
 'get_cell_doc': c(['aitable base get-primary-doc-id', 'aitable record primary-doc-get'], ['aitable +base-get-primary-doc-id', 'aitable +record-primary-doc-get'], 'aitable', 'aitable', 'read', '兼容回退旧名 get_base_primary_doc_id'),
 'calculate_approve_duration': c(['attendance +calculate-approve-duration'], [], 'attendance', 'attendance-wukong', 'read', '仅 shortcut 入口'),
 'match_plans_for_supply': c(['attendance approve supply-plans'], [], 'attendance', 'attendance-wukong', 'read', ''),
 'get_leave_balance_quota': c(['attendance vacation balance'], ['attendance +get-leave-balance'], 'attendance', 'attendance-wukong', 'read', ''),
 'update_form_field_hidden': c(['aitable form field hide'], ['aitable +form-field-hide', 'aitable +form-questions-remove'], 'aitable', 'aitable-helper', 'write', ''),
 'create_workflow': c(['aitable workflow create'], ['aitable +workflow-deploy（create 分支）'], 'aitable', 'aitable', 'write', ''),
 'update_form_field': c(['aitable form field update'], ['aitable +form-field-update'], 'aitable', 'aitable-helper', 'write', ''),
 'list_form_fields': c(['aitable form field list'], ['aitable +form-field-list'], 'aitable', 'aitable-helper', 'read', ''),
 'update_workflow': c(['aitable workflow update'], ['aitable +workflow-deploy（update 分支）'], 'aitable', 'aitable', 'write', ''),
 'check_supply_qualification': c(['attendance approve supply-check'], [], 'attendance', 'attendance-wukong', 'read', ''),
 'get_leave_time_by_leave_names': c(['attendance report query-leave'], ['attendance +query-report-leave'], 'attendance', 'attendance-wukong', 'read', ''),
 'pat.batch_plan': c(['pat chmod'], [], 'pat', 'pat', 'write', 'chmod 流程内部的批量授权计划步骤，非独立指令'),
 'get_share_form_config': c(['aitable form share get', 'aitable form share url'], ['aitable +form-share-get'], 'aitable', 'aitable-helper', 'read', ''),
 'search_market_mcps': c(['mcp market search'], [], 'mcp', '', 'read', ''),
 'query_at_approve_template': c(['attendance approve templates'], ['attendance +get-approve-template'], 'attendance', 'attendance-wukong', 'read', ''),
 'query_self_setting': c(['attendance selfsetting get'], ['attendance +get-self-setting'], 'attendance', 'attendance-wukong', 'read', ''),
 'get_report_columns': c(['attendance report columns'], ['attendance +list-report-columns'], 'attendance', 'attendance-wukong', 'read', ''),
 'oa_ding_user': c(['oa approval ding-info'], [], 'oa', 'oa', 'read', '返回被催办人 userId，供 ding message send 串联'),
 'get_complex_overtime_setting': c(['attendance +get-complex-overtime-setting'], [], 'attendance', 'attendance-wukong', 'read', '仅 shortcut 入口'),
 'get_adjustment_rule_detail': c(['attendance adjustment get'], ['attendance +get-adjustment-rule'], 'attendance', 'attendance-wukong', 'read', ''),
 'get_email_by_internet_message_id': c(['mail message verify'], [], 'mail', 'mail', 'read', ''),
 'get_dws_auth_code': c(['dingtalk-tag manage login'], [], 'dingtalk-tag', 'deap-dev', 'read(高敏感)', 'login 内部申请临时 AuthCode 步骤，不输出凭证'),
 'bind_local_agent': c(['dingtalk-tag connect'], [], 'dingtalk-tag', 'deap-dev', 'write', '代码以 action+"_local_agent" 拼接（bind/unbind/rebind）；connect 建立服务端设备绑定'),
 'queryContractDetails': c(['contract record get（别名 detail）'], [], 'contract', 'contract', 'read', ''),
 'list_ding_receiver_status': c(['ding message receiver-status'], ['ding +receiver-status'], 'ding', 'im', 'read', ''),
 'get_leave_balance_records_v2': c(['attendance vacation records'], ['attendance +get-leave-records'], 'attendance', 'attendance-wukong', 'read', ''),
 'get_cell_infos': c(['sheet range read'], ['sheet +read'], 'sheet', 'sheet', 'read', 'unpinned remote adapter，schema 不 pin rpc 名'),
 'update_share_form': c(['aitable form share update'], ['aitable +form-share-update'], 'aitable', 'aitable-helper', 'write', ''),
 'listAccountInfo': c(['contract account list'], [], 'contract', 'contract', 'read', ''),
 'send_ding_by_message': c(['ding message send-by-message'], [], 'ding', 'im', 'write', ''),
 'update_form_info': c(['aitable form update'], ['aitable +form-update'], 'aitable', 'aitable-helper', 'write', ''),
 'get_overtime_rule_detail': c(['attendance overtime get'], ['attendance +get-overtime-rule'], 'attendance', 'attendance-wukong', 'read', ''),
 'create_mail_rule': c(['mail rule create'], [], 'mail', 'mail', 'write', ''),
 'get_inst_revert_activities': c(['oa approval revert-activities'], [], 'oa', 'oa', 'read', '退回前必调，获取可回退节点'),
 'generateTurnSchedule': c(['attendance schedule import'], ['attendance +import-schedule'], 'attendance', 'attendance-wukong', 'write', '排班制考勤组导入排班'),
 'append_task': c(['oa approval append-task'], [], 'oa', 'oa', 'write', '审批加签'),
 'list_form_views': c(['aitable form list', 'aitable form get'], ['aitable +form-list', 'aitable +form-get'], 'aitable', 'aitable-helper', 'read', 'form get 拉全量后本地按 viewId 筛单条'),
 'query_global_setting': c(['attendance globalsetting get'], ['attendance +get-global-setting'], 'attendance', 'attendance-wukong', 'read', ''),
 'update_mail_rule': c(['mail rule update'], [], 'mail', 'mail', 'write', ''),
 'batch_update_message': c(['mail message batch-update'], [], 'mail', 'mail', 'write', '批量已读/加标签/移标签'),
 'can_leave_check': c(['attendance approve leave-check'], [], 'attendance', 'attendance-wukong', 'read', ''),
 'get_leave_time': c(['attendance approve leave-duration'], [], 'attendance', 'attendance-wukong', 'read', ''),
 'list_mail_rules': c(['mail rule list'], [], 'mail', 'mail', 'read', ''),
 'save_self_setting': c(['attendance selfsetting save'], [], 'attendance', 'attendance-wukong', 'write', ''),
 'adjust_mail_rule': c(['mail rule adjust'], [], 'mail', 'mail', 'write', '收信规则排序'),
 'commit_todo_file_upload': c(['todo task add-attachment'], [], 'todo', 'todo', 'write', '三步复合上传第 3 步，与 init_todo_file_upload 成对；无独立指令'),
 'get_recall_detail': c(['mail sent-message recall-detail'], [], 'mail', 'mail', 'read', ''),
 'init_todo_file_upload': c(['todo task add-attachment'], [], 'todo', 'todo', 'write', '三步复合上传第 1 步，同上'),
 'recall_sent_message': c(['mail sent-message recall'], [], 'mail', 'mail', 'write', '仅支持撤回同组织未读邮件'),
 'update_leave_balance': c(['attendance vacation save-balance'], ['attendance +save-leave-balance'], 'attendance', 'attendance-wukong', 'write', 'SET 覆盖写入，非累加'),
}

# ---------- D: no trace -> domain classification ----------
DOMAINS = {
 '教育/家校': ['query_detail_by_student','list_report_by_student','query_trend_by_student','list_notice_by_student','query_school_family_task_list','list_unfinished_homework','query_student_homework_detail','list_homework_by_student','query_detail_by_class','list_report_by_teacher','get_edu_org_type','get_school_periods','get_school_structure','query_class_circle_posts','get_class_conversation_id','query_classes_student_info','list_diploma_by_student','query_notice_confirm_status','statistics_school','query_student_card_records','query_class_by_guardian_name','query_student_circle_posts','query_class_teachers','get_user_role_in_class','query_teacher_classes','query_class_homework_detail','get_homework_content_detail','list_notice_by_teacher','query_patriarch_in_org','get_homework','get_notice','query_headmaster_by_className','list_homework_by_teacher','query_class_by_teacher_name','check_class_conversation_exists','get_class_conversation','is_in_class_group','query_class_by_homework','query_diploma_statistics','check_class_group_exists','get_class_same_name_students','get_college_dept_chain','get_college_overview_statistics','get_college_standard_structure','list_diploma_by_teacher','query_diploma_detail','query_student_diploma_detail','query_children_in_org','listBoundChildren','get_org_class_list'],
 '互动卡片/倒计时': ['get_card_list','get_card_finish_info','get_card_ranking','get_card_user_statistic','get_countdown_detail','check_countdown_open'],
 'OA 审批扩展': ['query_process_efficiency_metric','list_process_efficiency_metrics','query_submit_statistics','query_pending_terminations','autoSubmitApprovalProcess','queryTravelOaTemplateList','query_all_task','list_my_sign_tasks'],
 '组织大脑/入离职流程': ['query_pre_entry_by_name_mobile','get_confirm_entry_form','get_confirm_termination_form','get_emp_step_infos','get_org_step_participate_status','list_employee_data_sources','query_user_roles_in_org'],
 '招聘（recruit 已退役）': ['list_jobs','search_company','search_candidates','search_company_talents','search_personal_talents','get_interview_detail','list_interviews'],
 'Context Set/知识上下文': ['context_set_metadata_get','list_context_set_ids','context_wiki_tree','context_item_list','context_item_progress','context_set_list','context_set_permission_get','context_set_permission_grant','context_graph_ask','context_set_create','context_sources_get','context_wiki_page_get','context_set_permission_list'],
 '项目/任务协作': ['list_projects','add_project_members','update_project_info','get_project_member_list','get_project_task_types','search_project_workflow_status','list_org_task_priorities','assign_task_assignees','update_task_remark','update_task_title','get_actual_work_hours_by_task_id','create_actual_work_hour_record','update_actual_work_hour_record','get_task_detail','query_multi_user_sub_tasks','query_publish_task','search_task_ids_by_tql'],
 'IM/群与 AI 摘要': ['list_groups_by_conversation_ids','get_group_conversation_info','get_ai_message_summary_list'],
 '智能合同审查': ['contract_review_prepare_upload','contract_review_get_status'],
 'AI 表格表单/主键文档': ['list_form_statistic_fields','form.deploy_list','create_primary_doc'],
 'VoIP 通话': ['create_dingtalk_audio_talk_call'],
 '客户/CRM': ['page_query_customer_list'],
 '数字员工': ['query_digital_account'],
 '考勤/日程疑似': ['get_report','query_week','query_today'],
 'OA 疑似': ['list_business_types','get_request_evidence'],
 '其他': ['search_category'],
}
D_NOTE = {
 'list_jobs': 'recruit 产品经 PR #1485 批准整体退役；原命令 recruit job list 已下线',
 'get_task_detail': '未命中；todo task get 实际发 get_todo_detail，疑似名称漂移（待核实）',
 'create_primary_doc': '未命中；aitable record primary-doc-create 实际发 create_cell_doc，疑似名称漂移（待核实）',
 'query_week': '未命中；calendar +week 走日程列表接口而非该 rpc',
 'form.deploy_list': 'aitable form 族无 deploy 封装',
 'list_form_statistic_fields': 'aitable form 族无统计字段封装',
 'create_dingtalk_audio_talk_call': 'VoIP 音频通话发起未封装（event 侧仅监听通话邀请事件）',
 'contract_review_prepare_upload': 'contract 主族已封装，审查（review）子族未封装',
 'contract_review_get_status': 'contract 主族已封装，审查（review）子族未封装',
 'query_digital_account': 'dingtalk-tag manage 族已封装，但该 rpc 未命中',
 'get_group_conversation_info': 'chat group 族已封装，但该 rpc 未命中',
}
D = {}
for dom, ls in DOMAINS.items():
    for n in ls:
        D[n] = dom

rows = []
missing = [n for n in s1['code_hits'] if n not in A and n not in B and n not in C]
assert not missing, f'code_hits not covered: {missing}'
for idx, n in enumerate(names, 1):
    if n in A:
        e = A[n]
        rows.append([idx, n, '；'.join(e['cmds']), '；'.join(e.get('shortcuts', [])),
                     e['product'], e['service'], e['effect'], e['basis'], e['note']])
    elif n in B:
        e = B[n]
        rows.append([idx, n, '；'.join(e['cmds']), '；'.join(e.get('shortcuts', [])),
                     e['product'], e['service'], e['effect'], e['basis'], e['note']])
    elif n in C:
        e = C[n]
        cmds = '；'.join(e['cmds']) if e['cmds'] else '（无独立指令，伴随以下入口）'
        rows.append([idx, n, cmds, '；'.join(e['shortcuts']),
                     e['product'], e['service'], e['effect'], e['basis'], e['note']])
    else:
        dom = D.get(n, '其他/未分类')
        rows.append([idx, n, '—（未找到对应指令）', '', dom, '', '',
                     '全仓 grep 无字面量命中（含 schema 身份名）', D_NOTE.get(n, '当前 CLI 未封装该工具')])

# ---------- outputs ----------
json.dump(rows, open(os.path.join(AUD, 'reverse_r19_final.json'), 'w'), ensure_ascii=False, indent=1)
import csv
with open(os.path.join(ROOT, 'dws_toolname_reverse_r19.csv'), 'w', newline='', encoding='utf-8-sig') as f:
    w = csv.writer(f)
    w.writerow(['序号', 'toolName', '对应 CLI 指令', '等价 shortcut / 复用入口', '产品域', '服务', '读写', '映射依据', '备注'])
    w.writerows(rows)

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
wb = Workbook()
ws = wb.active
ws.title = 'toolName反查指令'
headers = ['序号', 'toolName', '对应 CLI 指令', '等价 shortcut / 复用入口', '产品域', '服务', '读写', '映射依据', '备注']
ws.append(headers)
hf = PatternFill('solid', fgColor='1F4E79')
for ccell in ws[1]:
    ccell.font = Font(color='FFFFFF', bold=True)
    ccell.fill = hf
    ccell.alignment = Alignment(vertical='center', wrap_text=True)
nofill = PatternFill('solid', fgColor='FCE4E4')
for r in rows:
    ws.append(r)
    if str(r[2]).startswith('—'):
        for ccell in ws[ws.max_row]:
            ccell.fill = nofill
for row in ws.iter_rows(min_row=2):
    for ccell in row:
        ccell.alignment = Alignment(vertical='top', wrap_text=True)
widths = [6, 36, 52, 52, 18, 18, 14, 30, 52]
for i, wd in enumerate(widths, 1):
    ws.column_dimensions[get_column_letter(i)].width = wd
ws.freeze_panes = 'A2'
ws.auto_filter.ref = ws.dimensions
wb.save(os.path.join(ROOT, 'dws_toolname_reverse_r19.xlsx'))

mapped = sum(1 for r in rows if not str(r[2]).startswith('—'))
print(f'total={len(rows)} mapped={mapped} unmapped={len(rows)-mapped}')
from collections import Counter
print(Counter(r[4] for r in rows if str(r[2]).startswith('—')))