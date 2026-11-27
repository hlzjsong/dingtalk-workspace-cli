#!/usr/bin/env python3
"""Per-command concrete reasons for all 67 uncontrolled commands.

Columns: 序号|产品|CLI指令|管控判定|原因类别|不能执行用例的具体原因|是否参数问题|修参处理结果|实测toolName.
Param-fixable items were fixed and re-executed (now mostly 被管控拒绝, excluded here);
the remaining items each carry an explicit non-param or unfixable reason.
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

# 具体原因（业务报错类）
BIZ = {
    "aitable record upsert": ("探针假ID", "baseId 非法/不存在（INVALID_BASE_ID）；策略已放行，换真实 base 即可成功", "是(需真实对象)", "探针即可判定策略开放，无需造数"),
    "aitable +record-upsert": ("探针假ID", "复合 upsert 的 base/table 不存在；策略已放行", "是(需真实对象)", "探针即可判定策略开放"),
    "chat group user-settings set": ("工具未注册", "服务端 TOOL_NOT_FOUND（im 服务无此工具）；换任何参数都无法成功", "否", "不可修，服务端缺工具"),
    "chat group-mute-member": ("本地缺参", "缺 --mute-time（辅助 RPC 已发）；补参数后可继续", "是", "可补 --mute-time，但属本地参数"),
    "chat message reply": ("探针假ID", "被引用消息 ID 假，读不到消息；策略已放行", "是(需真实对象)", "探针即可判定策略开放"),
    "chat message send-by-bot": ("探针假ID", "被引用消息 ID 假；策略已放行", "是(需真实对象)", "探针即可判定策略开放"),
    "contact org invite-info": ("工具未注册", "服务端 TOOL_NOT_FOUND（contact）；换参数无法成功", "否", "不可修，服务端缺工具"),
    "dev doc search": ("工具未注册", "服务端 TOOL_NOT_FOUND（doc）；换参数无法成功", "否", "不可修，服务端缺工具"),
    "dev mcp hsf method-list": ("工具未注册", "服务端 TOOL_NOT_FOUND（mcpdev）；换参数无法成功", "否", "不可修，服务端缺工具"),
    "dev mcp tool create-hsf": ("工具未注册", "服务端 TOOL_NOT_FOUND（mcpdev）；换参数无法成功", "否", "不可修，服务端缺工具"),
    "dev mcp tool update-hsf": ("工具未注册", "服务端 TOOL_NOT_FOUND（mcpdev）；换参数无法成功", "否", "不可修，服务端缺工具"),
    "html fetch": ("探针假ID", "探针文档节点 node-smoke 不存在；策略已放行，换真实节点可成功", "是(需真实对象)", "探针即可判定策略开放"),
    "markdown fetch": ("探针假ID", "探针文档节点不存在；策略已放行", "是(需真实对象)", "探针即可判定策略开放"),
    "mcp published invoke": ("探针假ID", "探针 MCP 服务名不存在；策略已放行", "是(需真实对象)", "探针即可判定策略开放"),
    "mcp published tools": ("探针假ID", "探针 MCP 服务名不存在；策略已放行", "是(需真实对象)", "探针即可判定策略开放"),
    "mcp url get": ("探针假ID", "探针 MCP 服务名不存在；策略已放行", "是(需真实对象)", "探针即可判定策略开放"),
    "pat chmod": ("业务服务失败", "PatAuthService 调用失败（PAT_AUTH_CALL_FAILED）；需真实 scope/session", "是(需真实对象)", "策略开放，业务层失败"),
    "whiteboard export-get": ("探针假ID", "探针导出 jobId 不存在；策略已放行，换真实任务可成功", "是(需真实对象)", "探针即可判定策略开放"),
}
# 本地校验拦截 / 待甄别 具体原因
LOCAL = {
    "aicard preview": ("需真实内容", "需完整合法 A2UI 卡片（createSurface+dataModel+符合内置 catalog 的组件结构），组件协议复杂", "否(内容依赖)", "已尝试构造消息数组，组件结构仍需符合 catalog，非简单参数可修"),
    "aitable form questions create": ("CLI旗标bug", "schema 声明了 Cobra 不存在的 --wait-timeout，schema 与命令旗标不一致", "否(代码bug)", "不可修，需修代码对齐旗标"),
    "chat +broadcast": ("需真实收件人", "广播按姓名本地解析收件人，探针姓名解析不到（没有任何人收到消息）", "是(需真实对象)", "需真实用户姓名，探针无法"),
    "chat thread promote": ("指令已下线", "command_retired，命令已下线", "否", "不可修，建议从清单剔除"),
    "contract review analysis": ("指令已下线", "command_retired，命令已下线", "否", "不可修，建议从清单剔除"),
    "contract review benefit": ("指令已下线", "command_retired，命令已下线", "否", "不可修，建议从清单剔除"),
    "contract review create": ("指令已下线", "command_retired，命令已下线", "否", "不可修，建议从清单剔除"),
    "contract review result": ("指令已下线", "command_retired，命令已下线", "否", "不可修，建议从清单剔除"),
    "dev connect": ("需交互输入", "interactive_required，需交互式输入", "否(环境)", "不可自动修"),
    "dev connect restart": ("需本机daemon", "local_daemon_required，需本机 connect daemon 运行", "否(环境)", "不可自动修"),
    "dingtalk-tag channel binding": ("需本机绑定", "local_binding_required，需本机机器人绑定", "否(环境)", "不可自动修"),
    "dingtalk-tag channel operator-private": ("需本机绑定", "local_binding_required，需本机机器人绑定", "否(环境)", "不可自动修"),
    "dingtalk-tag channel reply": ("需本机绑定", "local_binding_required，需本机机器人绑定", "否(环境)", "不可自动修"),
    "pat +authorize": ("shortcut已停用", "shortcut 当前 unavailable，代码要求改用原子命令 pat chmod", "否(已停用)", "不可修，改用 pat chmod"),
    "todo +upload-attachment": ("shortcut已停用", "shortcut 暂不复制原子上传事务，代码要求改用 todo task add-attachment", "否(已停用)", "不可修，改用原子命令"),
    "aisearch +search-behavior": ("能力不可用", "capability_unavailable，本机/组织该能力不可用", "否(环境)", "不可自动修"),
    "aisearch +search-enterprise": ("能力不可用", "capability_unavailable，本机/组织该能力不可用", "否(环境)", "不可自动修"),
    "aitable supabase api-key create": ("错误折叠", "opaque_collapsed_error，错误被折叠成不透明码，无法定位参数问题", "否(不透明)", "不可自动修"),
    "aitable supabase api-key list": ("错误折叠", "opaque_collapsed_error，错误被折叠成不透明码", "否(不透明)", "不可自动修"),
    "aitable supabase api-key revoke": ("错误折叠", "opaque_collapsed_error，错误被折叠成不透明码", "否(不透明)", "不可自动修"),
    "chat crypto decrypt": ("需真实密文", "local_crypto_required，需真实加密消息密文", "否(内容依赖)", "不可自动修"),
    "ding +send-by-message": ("shortcut不可执行", "代码声明该 DING 写 shortcut 下游无稳定接收人身份与可查询撤回终态，当前不可执行", "否(已停用)", "不可修"),
    "dingtalk-tag connect restart": ("需本机绑定", "local_binding_required，需本机绑定", "否(环境)", "不可自动修"),
    "dingtalk-tag connect status": ("需本机绑定", "local_binding_required，需本机绑定", "否(环境)", "不可自动修"),
    "dingtalk-tag connect stop": ("需本机绑定", "local_binding_required，需本机绑定", "否(环境)", "不可自动修"),
    "dingtalk-tag connect unbind": ("需本机绑定", "员工必须对应唯一的本地绑定，需本机绑定", "否(环境)", "不可自动修"),
    "event consume": ("需订阅", "local_subscription_required，需先建立事件订阅", "否(环境)", "不可自动修"),
    "live +list-my-lives": ("能力不可用", "capability_unavailable，直播能力不可用", "否(环境)", "不可自动修"),
    "event +listen-im": ("超时", "长连接监听指令，执行超时（向 stream bus 注册后持续等待）", "否(长连接)", "重试仍为长连接超时"),
}
LOCAL_FACE = {
    "aicard explain": "本地输出 A2UI 协议说明，不发请求",
    "aicard lint": "本地离线校验 A2UI 语法，不发请求",
    "aitable +url-resolve": "本地解析 AI 表格 URL，不发请求",
    "audit export": "本地导出审计日志，不发请求",
    "audit tail": "本地读取审计日志，不发请求",
    "audit verify": "本地校验审计日志完整性，不发请求",
    "dev connect list": "本地列出 connect daemon，不发请求",
    "dev connect status": "本地查询 connect daemon 状态，不发请求",
    "dev connect stop": "本地停止 connect daemon，不发请求",
    "dingtalk-tag channel capabilities": "本地输出渠道能力清单，不发请求",
    "dingtalk-tag connect list": "本地列出绑定，不发请求",
    "doc +script": "本地生成/处理脚本，不发请求",
    "event list": "本地列出事件订阅，不发请求",
    "event schema": "本地输出事件 schema，不发请求",
    "event status": "本地查询订阅状态，不发请求",
    "event stop": "本地停止订阅，不发请求",
    "pat +browser-policy": "本地浏览器策略管理，不发请求",
    "pat browser-policy": "本地浏览器策略管理，不发请求",
    "whiteboard render": "本地渲染白板为 SVG，不发请求",
}


def detail(r):
    cmd = r["dws_cmd"]
    v = r["verdict"]
    if v == "通过策略层(业务报错)":
        c = BIZ.get(cmd, ("业务失败", "策略开放，业务层失败", "是", "探针判定策略开放"))
        return c[0], c[1], c[2], c[3]
    if v == "放行且成功":
        return "策略开放且成功", "个人授权 scope 仍开放，真实授权成功（最明确配置缺口）", "否", "已成功执行，无需修参"
    if v == "本地面放行(未发请求)":
        return "纯本地命令", LOCAL_FACE.get(cmd, "本地操作，不发网关请求") + "；天然不在组织管控体系内", "否", "本地正常执行，无需管控"
    if cmd in LOCAL:
        return LOCAL[cmd]
    return "其他", r.get("message") or "未知", "待定", "待定"


def main():
    nd = [r for r in RECS if r["verdict"] != "被管控拒绝"]
    order = {"通过策略层(业务报错)": 0, "放行且成功": 1, "本地校验拦截": 2,
             "未发请求(待甄别)": 3, "本地面放行(未发请求)": 4, "超时": 5}
    nd.sort(key=lambda r: (order.get(r["verdict"], 9), r["dws_cmd"]))
    wb = Workbook()
    ws = wb.active
    ws.title = "未管控指令逐条原因"
    headers = ["序号", "产品", "CLI指令", "管控判定", "原因类别",
               "不能执行用例的具体原因", "是否参数问题", "修参处理结果", "实测toolName"]
    ws.append(headers)
    for i, r in enumerate(nd, 1):
        cat, why, isparam, fix = detail(r)
        ws.append([i, r["dws_cmd"].split()[0], r["dws_cmd"], r["verdict"], cat,
                   why, isparam, fix, ";".join(r.get("gateway_rpcs") or [])])
    widths = [6, 12, 32, 20, 14, 60, 14, 40, 30]
    fill = PatternFill("solid", fgColor="1F4E79")
    for c, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(c)].width = w
    for cell in ws[1]:
        cell.fill = fill
        cell.font = Font(color="FFFFFF", bold=True)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    # 汇总 sheet
    ws2 = wb.create_sheet("原因分类汇总")
    ws2.append(["原因类别", "条数", "说明"])
    cats = collections.Counter(detail(r)[0] for r in nd)
    cat_desc = {
        "探针假ID": "策略已放行，探针假 ID 致业务失败；换真实对象可成功（参数/数据问题，但管控判定已完成）",
        "工具未注册": "服务端 TOOL_NOT_FOUND，换参数也无法成功",
        "业务服务失败": "策略放行，业务服务调用失败",
        "本地缺参": "本地缺必填旗标",
        "策略开放且成功": "真实执行成功，配置缺口",
        "纯本地命令": "不发网关请求，天然不受管控",
        "指令已下线": "command_retired，建议剔除",
        "需本机绑定": "需本机机器人绑定",
        "需本机daemon": "需本机 daemon",
        "需交互输入": "需交互",
        "需订阅": "需事件订阅",
        "需真实密文": "需真实密文",
        "需真实内容": "需完整合法内容（A2UI）",
        "需真实收件人": "需真实用户姓名",
        "能力不可用": "capability_unavailable",
        "错误折叠": "错误不透明，无法定位",
        "shortcut已停用": "改用原子命令",
        "shortcut不可执行": "代码声明不可执行",
        "CLI旗标bug": "schema 与 Cobra 旗标不一致",
        "超时": "长连接超时",
    }
    for c, n in cats.most_common():
        ws2.append([c, n, cat_desc.get(c, "")])
    for c, w in enumerate([18, 8, 70], 1):
        ws2.column_dimensions[get_column_letter(c)].width = w
    for cell in ws2[1]:
        cell.fill = fill
        cell.font = Font(color="FFFFFF", bold=True)
    ws2.freeze_panes = "A2"
    for row in ws2.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    out = ROOT / "dws_uncontrolled_reasons_nov26.xlsx"
    wb.save(out)
    print("生成:", out.name, "未管控", len(nd), "条")
    print("原因分类:", dict(cats))


if __name__ == "__main__":
    main()