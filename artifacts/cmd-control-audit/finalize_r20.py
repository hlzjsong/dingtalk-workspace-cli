#!/usr/bin/env python3
"""Finalize r20 toolName -> dws command mapping (manual verified resolutions)."""
import csv, json, os

AUD = os.path.dirname(os.path.abspath(__file__))
names = [l.strip() for l in open(os.path.join(AUD, 'toolnames_r20.txt')) if l.strip()]

# toolName -> (指令, 服务, 形态, 备注)
R = {
 'adjust_mail_rule': ('mail rule adjust', 'mail', '直接指令(Schema排除)', '调整收信规则排序/启用'),
 'append_task': ('oa approval append-task', 'oa', '直接指令(Schema排除)', '审批任务加签'),
 'batch_update_message': ('mail message batch-update', 'mail', '直接指令(Schema排除)', '批量更新邮件(已读/标签等)'),
 'bind_local_agent': ('dingtalk-tag connect', 'deap-dev', '命令内部步骤', '设备绑定写请求，runner 禁重试；unbind/rebind 同族'),
 'commit_todo_file_upload': ('todo task add-attachment', 'todo', '命令内部步骤', '附件三步上传第3步(提交)；主 rpc add_todo_attachment'),
 'create_mail_rule': ('mail rule create', 'mail', '直接指令(Schema排除)', '创建收信规则'),
 'get_dws_auth_code': ('dingtalk-tag manage login', 'deap-dev', '命令内部步骤', '内部申请临时 AuthCode 换票，不对外输出'),
 'get_email_by_internet_message_id': ('mail message verify', 'mail', '直接指令(Schema排除)', '按互联网 Message-ID 校验/定位邮件'),
 'get_inst_revert_activities': ('oa approval revert-activities', 'oa', '直接指令(Schema排除)', '查询审批实例可退回节点'),
 'get_mailbox_profile': ('mail mailbox profile', 'mail', '直接指令(Schema排除)', '查询邮箱账号资料'),
 'get_mcp_server_url': ('mcp url get', 'mcp', '直接指令', '按市场 mcpId 取 Streamable HTTP URL'),
 'get_message_crypto_policy': ('(无独立指令)', 'im', '内部自动触发', 'chat message list/search、chat +messages-list/+chat-search 等读路径按加解密策略自动查询；显式 chat crypto decrypt 不查策略'),
 'get_recall_detail': ('mail sent-message recall-detail', 'mail', '直接指令(Schema排除)', '查询已发送邮件撤回详情'),
 'get_user_todos': ('todo task list --query-all', 'todo', '旗标变体', '默认发 get_user_todos_in_current_org；显式 --query-all 才发 get_user_todos'),
 'init_todo_file_upload': ('todo task add-attachment', 'todo', '命令内部步骤', '附件三步上传第1步(初始化)'),
 'list_mail_rules': ('mail rule list', 'mail', '直接指令(Schema排除)', '列出收信规则'),
 'list_pending_approvals': ('oa approval list-pending', 'oa', '直接指令(身份名)', 'schema 身份名=list_pending_approvals，实际发 get_todo_tasks；等价 shortcut oa +pending'),
 'oa_ding_user': ('oa approval ding-info', 'oa', '直接指令(Schema排除)', '查询审批 DING 提醒信息'),
 'pat.batch_plan': ('pat chmod', 'pat', '命令内部步骤', '预览/计划阶段 rpc；正式授权发 pat.batch_grant'),
 'recall_sent_message': ('mail sent-message recall', 'mail', '直接指令(Schema排除)', '撤回已发送邮件'),
 'search_market_mcps': ('mcp market search', 'mcp', '直接指令', '按关键词搜索 MCP 市场'),
 'update_mail_rule': ('mail rule update', 'mail', '直接指令(Schema排除)', '更新收信规则'),
 'upload_media': ('oa approval image upload / chat message send / chat +messages-send / chat emotion favorite --file-path', 'dingtalk-file', '多命令复用', '通用图片上传原语：OA审批图片、chat markdown 本地图片、个人收藏表情本地文件'),
}

rows = []
for n in names:
    if n in R:
        cmd, svc, form, note = R[n]
        rows.append([n, cmd, svc, form, note])
    else:
        rows.append([n, '(未封装)', '', '无对应指令', 'internal/pkg 无 rpc 字面量，schema 无同名/改名封装'])

with open(os.path.join(AUD, 'toolname_cmd_r20.csv'), 'w', newline='') as f:
    w = csv.writer(f)
    w.writerow(['toolName', 'dws指令', '服务', '形态', '备注'])
    w.writerows(rows)
json.dump({'resolved': R, 'unwrapped': [n for n in names if n not in R]},
          open(os.path.join(AUD, 'toolname_cmd_r20.json'), 'w'), ensure_ascii=False, indent=1)
print(f'total={len(names)} resolved={len(R)} unwrapped={len(names)-len(R)}')