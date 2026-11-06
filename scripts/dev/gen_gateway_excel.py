#!/usr/bin/env python3
"""从源码静态提取 shortcut/helpers 的 rpc 名，给未发请求的指令补充 rpcName，生成 Excel。

用法:
    python3 scripts/dev/gen_gateway_excel.py \
        --jsonl scripts/dev/gateway_live_full.jsonl \
        --schema /tmp/dws_schema_all2.json \
        --out scripts/dev/gateway_live_full.xlsx
"""
import argparse
import json
import os
import re

# 扫描顺序：每个定义块内 Command/Use/CLIPath 在前，Call 在后；顺序扫描记录最近声明
RE_COMMAND = re.compile(r'Command:\s*"([^"]+)"')
RE_SERVICE = re.compile(r'Service:\s*"([^"]+)"')
RE_CLIPATH = re.compile(r'(?:Primary)?CLIPath:\s*"([^"]+)"')
RE_USE = re.compile(r'Use:\s*"([^"]+)"')
RE_CALL = re.compile(r'(?:rt\.)?(?:CallMCP|callMCPTool|CallMCPTool)\("([A-Za-z_][A-Za-z0-9_]*)"')
RE_CALL2 = re.compile(
    r'(?:rt\.)?(?:CallMCPData|CallMCPWriteDataStrict|CallMCPWriteData|CallMCPReadData|CallMCPDataStrict)'
    r'\(\s*(?:"[^"]*"|[^,]+?),\s*"([A-Za-z_][A-Za-z0-9_]*)"')
RE_EXEC_FN = re.compile(r'Execute:\s*(?:func\b|([A-Za-z_]\w*)\s*,?)')
RE_TOOL_CONST = re.compile(r'^\s*(\w+Tool)\s*=\s*"([a-z][a-z0-9_]*)"')
RE_TOOL_FIELD = re.compile(r'Tool:\s*(\w+)')
RE_TOOL_REF = re.compile(r'(\w+Tool)')
RE_NEWLEAF = re.compile(r'NewLeafCommand\(\s*LeafSpec\{')
RE_NAME_SNAKE = re.compile(r'Name:\s*"([a-z][a-z0-9_]{3,})"')
RE_SHORTCUT_VAR = re.compile(r'^(?:var\s+\w+\s*=\s*|return\s+)?shortcut\.Shortcut\{')
RE_CMD_LITERAL = re.compile(r'"(\+[\w-]+)"')
RE_COBRA_VAR = re.compile(r'^(\w*[Cc]md)\s*:?=\s*&cobra\.Command\{')
RE_DECLARE = re.compile(r'DeclareLeafMetadata\((\w+),\s*LeafSpec\{')
RE_FUNC = re.compile(r'^func\s+(\w+)\s*\(')
RE_EXEC_CALL = re.compile(r'Execute:\s*func\b.*?(?:return\s+)?(\w+)\s*\(rt')
RE_RPC_LITERAL = re.compile(r'"([a-z][a-z0-9_]{3,})"')
RE_PAIR_CMD = re.compile(r'command:\s*"(\+[\w-]+)"')
RE_PAIR_TOOL = re.compile(r'tool:\s*"([a-z][a-z0-9_]*)"')
RE_CTOR = re.compile(r'(\w+)\s*\(')
RE_CTOR_CMD = re.compile(r'"(\+[\w-]+)"')
RE_CTOR_NAME = re.compile(r'(Shortcut|Shortcuts|Write|Create|Delete|Update|Remove|Copy|Move|Unavailable)$')
RE_CALLFN = re.compile(r'\b([A-Za-z_]\w*)\s*\(')
WRITE_PREFIX = re.compile(
    r'^(create|update|delete|remove|send|upload|move|copy|save|publish|add|set|unset|'
    r'disable|enable|recall|forward|share|grant|revoke|import|export|sync|assign|complete|'
    r'reopen|remind|submit|bootstrap|append|patch|book|invite|cancel|reschedule|apply|'
    r'mindmap|summary|replace|wrap|pause|resume|stop|start|authorize|insert|arrange|deploy|'
    r'clear|hide|mark|mute|quit|dismiss|transfer|upgrade|unbind|config|write|prepare|notify|'
    r'approve|reject|accept|rsvp|check|run|drop|wipe|clean|close|open|join|leave|audit|'
    r'render|convert|reset|duplicate|lock|erase|batch)')


def _pick_rpc(rpcs):
    """多 rpc 函数取第一个写类 rpc；否则取最后一个。"""
    if not rpcs:
        return None
    writes = [v for v in rpcs if WRITE_PREFIX.match(v)]
    return writes[0] if writes else rpcs[-1]
RE_ACTION = re.compile(
    r'^(create|update|delete|remove|send|upload|move|copy|save|publish|add|set|unset|'
    r'disable|enable|recall|forward|share|grant|revoke|import|export|sync|assign|complete|'
    r'reopen|remind|submit|bootstrap|append|patch|book|invite|cancel|reschedule|apply|'
    r'mindmap|summary|replace|wrap|pause|resume|stop|start|authorize|insert|arrange|deploy|'
    r'clear|hide|mark|mute|quit|dismiss|transfer|upgrade|unbind|config|list|get|query|'
    r'search|batch|write|read|prepare|notify|approve|reject|accept|rsvp|check|run|drop|'
    r'wipe|clean|close|open|join|leave|audit|render|convert|reset|duplicate|lock|erase)'
)

SRC_ROOTS = ["internal/shortcut", "internal/helpers", "internal/app"]

# 人工核对的兜底映射（源码形态无法静态提取：函数构造块、变量 command、op 分发等）。
# 键为 CLI path（service + " " + command），值为实际调用的服务端 rpc 名。
REVIEWED_FALLBACK = {
    # aitable：函数构造块 / 变量 command / op→rpc map 分发
    "aitable +base-copy": "copy_base",
    "aitable +dashboard-create": "create_dashboard",
    "aitable +form-create": "create_form_view",
    "aitable +form-questions-remove": "update_form_field_hidden",
    "aitable +form-submit": "submit_form",
    # ding：compatibilityDingWrite / unavailableDingWrite 构造器
    "ding +send-personal": "send_personal_ding",
    "ding +recall-personal": "recall_personal_ding",
    # 内联 Execute 委托 / 构造器分发（人工核对）
    "aitable +record-batch-create": "create_records",
    "calendar +create": "create_calendar_event",
    "calendar +update": "update_calendar_event",
    "calendar +rsvp": "respond",
    "chat +chat-role-remove-user": "remove_custom_user_roles",
    "drive +publish-set": "set_file_publish",
    "drive +publish-unset": "set_file_publish",
    # doc / drive：函数委托与 op 分发（人工核对）
    "doc +history-revert": "revert_doc_version",
    "doc +share": "add_permission",
    "drive +upload": "commit_upload",
    # misc：markdown/html patch 写入走 drive commit_upload（doc 域为 commit_uploaded_file）
    "markdown patch": "commit_upload",
    "html patch": "commit_upload",
    # whiteboard：routing.go BuildUpdateCall / template.go 常量（人工核对）
    "whiteboard update": "update_whiteboard_content",
    "whiteboard template personal save": "save_personal_whiteboard_tpl",
    "whiteboard template team save": "save_team_whiteboard_tpl",
}


def _brace_index(lines):
    """O(n) 一次遍历：open_to_close[(块头行,列)] = 块尾行；innermost[i] = 第 i 行所属最内层块头行。"""
    open_to_close = {}
    innermost = [None] * len(lines)
    stack = []
    for i, ln in enumerate(lines):
        for j, ch in enumerate(ln):
            if ch == '{':
                stack.append((i, j))
            elif ch == '}':
                if stack:
                    open_to_close[stack.pop()] = i
        innermost[i] = stack[-1][0] if stack else None
    return open_to_close, innermost


def _func_rpc_map(lines, open_to_close):
    """{func_name: rpc}：函数体内 CallMCP 字面量；无则用 `tool := "xxx"` 启发式。"""
    out = {}
    calls_map = {}
    i = 0
    while i < len(lines):
        m = RE_FUNC.match(lines[i].strip())
        if not m:
            i += 1
            continue
        j = i
        while j < len(lines) and '{' not in lines[j]:
            j += 1
        end = open_to_close.get((j, lines[j].index('{')), len(lines) - 1)
        rpcs = []
        literals = []
        calls = set()
        for ln in lines[i:end + 1]:
            for mm in RE_CALLFN.finditer(ln):
                v = mm.group(1)
                if v not in ("if", "for", "return", "map", "len", "append", "make", "new", "func", "error", "string", "int", "bool", "range", "switch", "case", "defer", "go", "select", "struct", "interface", "nil", "true", "false", "any", "stringValue", "Output", "Str", "Bool", "Int", "Changed", "DryRun"):
                    if "_" in v or any(c.isupper() for c in v):
                        calls.add(v)
            mm = RE_CALL.search(ln)
            if mm:
                rpcs.append(mm.group(1))
                continue
            mm = RE_CALL2.search(ln)
            if mm:
                rpcs.append(mm.group(1))
            if not rpcs:
                for mm in RE_RPC_LITERAL.finditer(ln):
                    v = mm.group(1)
                    if "_" in v and v not in ("nil",):
                        literals.append(v)
        rpc = _pick_rpc(rpcs)
        if not rpc and literals:
            acted = [v for v in literals if RE_ACTION.match(v)]
            rpc = acted[-1] if acted else literals[-1]
        if rpc:
            out[m.group(1)] = rpc
        calls_map[m.group(1)] = calls
        i = end + 1
    # 委托链闭包：无 rpc 的函数若委托了有 rpc 的函数，继承其 rpc（限轮防环）
    for _ in range(10):
        changed = False
        for name, calls in calls_map.items():
            if name in out:
                continue
            cands = [out[c] for c in calls if c in out and c != name]
            if cands:
                out[name] = _pick_rpc(cands)
                changed = True
        if not changed:
            break
    return out


def scan_go_file(path, service=None, func_rpc=None):
    """返回 {cli_path: rpc_name}。

    1) shortcut 块：var X = shortcut.Shortcut{ Command, Service, Execute }；
       rpc 优先块内直接 CallMCP，否则取 Execute 委托的函数体内的 CallMCP。
    2) helpers/app：Cobra 命令变量块内 Use + callMCPTool → 短名映射；
       DeclareLeafMetadata(var, LeafSpec{ CLIPath }) → var→完整路径，二者关联。
    3) parity 表驱动：{command: "+xxx", ..., tool: "yyy"} 同行/相邻行配对。
    func_rpc 为包级（跨文件）委托映射；缺省时仅本文件。
    """
    out = {}
    with open(path, errors="replace") as f:
        lines = f.readlines()
    n = len(lines)
    open_to_close, innermost = _brace_index(lines)
    if func_rpc is None:
        func_rpc = _func_rpc_map(lines, open_to_close)
    else:
        func_rpc = {**_func_rpc_map(lines, open_to_close), **func_rpc}
    i = 0
    # 第一遍：shortcut 块（var X = shortcut.Shortcut{ 或 return shortcut.Shortcut{）
    while i < n:
        m = RE_SHORTCUT_VAR.match(lines[i].strip())
        if not m:
            i += 1
            continue
        end = open_to_close.get((i, lines[i].index('{')), n - 1)
        blk = lines[i:end + 1]
        cmd = svc = None
        rpcs = []
        for ln in blk:
            mm = RE_COMMAND.search(ln)
            if mm:
                cmd = mm.group(1)
            mm = RE_SERVICE.search(ln)
            if mm:
                svc = mm.group(1)
            mm = RE_CALL.search(ln)
            if mm:
                rpcs.append(mm.group(1))
                continue
            mm = RE_CALL2.search(ln)
            if mm:
                rpcs.append(mm.group(1))
        # Command/Service 是变量时，从块起点向上回看字面量；CLIPath 在块内则优先
        clipath_in_blk = None
        for ln in blk:
            mm = RE_CLIPATH.search(ln)
            if mm:
                clipath_in_blk = mm.group(1)
        if not cmd:
            for ln in lines[max(0, i - 8):i]:
                mm = RE_CMD_LITERAL.search(ln)
                if mm:
                    cmd = mm.group(1)
        if not svc:
            for ln in lines[max(0, i - 8):i]:
                mm = RE_SERVICE.search(ln)
                if mm:
                    svc = mm.group(1)
        rpc = _pick_rpc(rpcs)
        if not rpc and cmd and svc:
            blob = " ".join(ln.strip() for ln in blk)
            mm = RE_EXEC_CALL.search(blob)
            if mm and mm.group(1) in func_rpc:
                rpc = func_rpc[mm.group(1)]
            if not rpc:
                mm = re.search(r'Execute:\s*([A-Za-z_]\w*)\s*,?\s*}?$', blob)
                if not mm:
                    mm = re.search(r'Execute:\s*([A-Za-z_]\w*)\s*,', blob)
                if mm and mm.group(1) in func_rpc:
                    rpc = func_rpc[mm.group(1)]
        if cmd and svc and rpc:
            key = clipath_in_blk or (svc + " " + cmd)
            out.setdefault(key, rpc)
        i = end + 1

    # 第二遍：helpers/app 两段关联
    var_rpc = {}
    var_use = {}
    i = 0
    while i < n:
        m = RE_COBRA_VAR.match(lines[i].strip())
        if not m:
            i += 1
            continue
        var = m.group(1)
        end = open_to_close.get((i, lines[i].index('{')), n - 1)
        blk = lines[i:end + 1]
        for ln in blk:
            mm = RE_USE.search(ln)
            if mm:
                var_use[var] = mm.group(1)
            mm = RE_CALL.search(ln)
            if mm:
                var_rpc[var] = mm.group(1)
        if var not in var_rpc:
            # RunE 委托辅助函数：RunE: func(...) { return runXxx(cmd, ...) }
            blob = " ".join(ln.strip() for ln in blk)
            mm = re.search(r'RunE:\s*func\([^)]*\)\s*error\s*\{\s*return\s+(\w+)\s*\(', blob)
            if mm and mm.group(1) in func_rpc:
                var_rpc[var] = func_rpc[mm.group(1)]
        i = end + 1
    i = 0
    # 第三遍：含 CLIPath 的 LeafSpec 块（NewLeafCommand/DeclareLeafMetadata 之外）
    const_map = {}
    for ln in lines:
        mm = RE_TOOL_CONST.match(ln)
        if mm:
            const_map[mm.group(1)] = mm.group(2)
    visited = set()
    i = 0
    while i < n:
        if not RE_CLIPATH.search(lines[i]):
            i += 1
            continue
        start = innermost[i]
        if start is None or start in visited:
            i += 1
            continue
        visited.add(start)
        end = open_to_close.get((start, lines[start].index('{')), n - 1)
        if end < i:
            i += 1
            continue
        blk = lines[start:end + 1]
        clipath = None
        rpc = None
        for ln in blk:
            mm = RE_CLIPATH.search(ln)
            if mm:
                clipath = mm.group(1)
            mm = RE_CALL.search(ln)
            if mm and not rpc:
                rpc = mm.group(1)
                continue
            mm = RE_CALL2.search(ln)
            if mm and not rpc:
                rpc = mm.group(1)
                continue
            mm = RE_TOOL_FIELD.search(ln)
            if mm and mm.group(1) in const_map and not rpc:
                rpc = const_map[mm.group(1)]
                continue
            for mm in RE_TOOL_REF.finditer(ln):
                if mm.group(1) in const_map and not rpc:
                    rpc = const_map[mm.group(1)]
        if not rpc:
            for ln in blk:
                mm = RE_NAME_SNAKE.search(ln)
                if mm and "_" in mm.group(1):
                    rpc = mm.group(1)
                    break
        if clipath and rpc:
            out.setdefault(clipath, rpc)
        i = end + 1

    # 第四遍：parity 表驱动（{command: "+xxx", ..., tool: "yyy"}）
    if service:
        i = 0
        while i < n:
            mm = RE_PAIR_CMD.search(lines[i])
            if not mm:
                i += 1
                continue
            cmd = mm.group(1)
            tool = None
            for ln in lines[i:i + 12]:
                mt = RE_PAIR_TOOL.search(ln)
                if mt:
                    tool = mt.group(1)
                    break
            if tool:
                out.setdefault(service + " " + cmd, tool)
            i += 1

    # 第五遍：构造器调用（writeShortcut("+xxx", ..., func{ CallMCP/return X(rt) }）
    i = 0
    while i < n:
        m = RE_CTOR.search(lines[i])
        if not m or not RE_CTOR_NAME.search(m.group(1)):
            i += 1
            continue
        # 命令字面量可能跨行（var X = writeShortcut( 换行 "+cmd", ...）
        cmd = None
        for ln in lines[i:i + 4]:
            mm = RE_CTOR_CMD.search(ln)
            if mm:
                cmd = mm.group(1)
                break
        if cmd is None:
            i += 1
            continue
        # 从调用名开始括号配对，找到整个调用表达式结束
        depth = 0
        end = None
        for k in range(i, n):
            for j, ch in enumerate(lines[k]):
                if k == i and j < m.start():
                    continue
                if ch == '(':
                    depth += 1
                elif ch == ')':
                    depth -= 1
                    if depth == 0:
                        end = k
                        break
            if end is not None:
                break
        if end is None:
            i += 1
            continue
        seg = lines[i:end + 1]
        rpcs = []
        for ln in seg:
            mm = RE_CALL.search(ln)
            if mm:
                rpcs.append(mm.group(1))
                continue
            mm = RE_CALL2.search(ln)
            if mm:
                rpcs.append(mm.group(1))
        rpc = _pick_rpc(rpcs)
        if not rpc:
            blob = " ".join(ln.strip() for ln in seg)
            mm = re.search(r'return\s+(\w+)\s*\(rt', blob)
            if mm and mm.group(1) in func_rpc:
                rpc = func_rpc[mm.group(1)]
        if not rpc:
            # 构造器函数体内的 rpc（委托闭包继承，如 doneShortcut → setTodoDone）
            rpc = func_rpc.get(m.group(1))
        if not rpc:
            # 第二参数字面量（memberWrite("+member-remove", "remove_member", ...)）
            lits = []
            for ln in seg:
                for mm in RE_RPC_LITERAL.finditer(ln):
                    v = mm.group(1)
                    if "_" in v and v not in ("nil",):
                        lits.append(v)
            acted = [v for v in lits if RE_ACTION.match(v)]
            rpc = (acted[0] if acted else (lits[0] if lits else None))
        if rpc:
            key = (service + " " + cmd) if service else cmd
            out.setdefault(key, rpc)
        i = end + 1
    return out


def build_source_map():
    """包级 func_rpc（跨文件 Execute 委托）+ 各文件扫描。"""
    mapping = {}
    # 先按目录收集 func -> rpc（包级）
    pkg_func = {}
    for root in SRC_ROOTS:
        for dirpath, _dirs, files in os.walk(root):
            for fn in files:
                if not fn.endswith(".go") or fn.endswith("_test.go"):
                    continue
                fp = os.path.join(dirpath, fn)
                with open(fp, errors="replace") as f:
                    lines = f.readlines()
                otc, _ = _brace_index(lines)
                pkg_func.setdefault(dirpath, {}).update(
                    _func_rpc_map(lines, otc))
    for root in SRC_ROOTS:
        for dirpath, _dirs, files in os.walk(root):
            for fn in files:
                if not fn.endswith(".go") or fn.endswith("_test.go"):
                    continue
                service = None
                if root == "internal/shortcut" and dirpath != root:
                    service = os.path.basename(dirpath)
                mapping.update(scan_go_file(
                    os.path.join(dirpath, fn), service, pkg_func.get(dirpath)))
    mapping.update(REVIEWED_FALLBACK)
    return mapping


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jsonl", required=True)
    ap.add_argument("--schema", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    # 1. schema interface_ref（声明来源）
    schema = json.load(open(args.schema))
    iface = {}
    for p in schema.get("products", []):
        for t in p.get("tools", []):
            ref = t.get("interface_ref")
            if isinstance(ref, dict) and ref.get("rpc_name"):
                iface[t.get("cli_path")] = ref["rpc_name"]

    # 2. 源码静态提取
    src_map = build_source_map()
    print("源码静态提取 cli_path → rpc:", len(src_map), "条")

    # 3. 读全量结果
    rows = []
    for line in open(args.jsonl, errors="replace"):
        rec = json.loads(line)
        cmd = rec["dws_cmd"]
        rpc = ";".join(rec.get("gateway_rpcs") or [])
        source = ""
        if rpc:
            source = "gateway_log(实测)"
        else:
            cand = iface.get(cmd)
            if cand:
                rpc, source = cand, "interface_ref(声明)"
            else:
                cand = src_map.get(cmd)
                if cand:
                    rpc, source = cand, "source_code(静态)"
        rows.append({
            "tool_name": ";".join(rec.get("tool_names") or []),
            "dws_cmd": cmd,
            "effect": rec.get("effect") or "",
            "confirmation": rec.get("confirmation") or "",
            "bucket": rec["bucket"],
            "exit_code": rec.get("exit_code"),
            "rpc_name": rpc,
            "rpc_source": source,
        })

    # 4. 统计补充效果
    gated = [r for r in rows if r["bucket"] == "gated"]
    gated_filled = [r for r in gated if r["rpc_name"]]
    print("gated 共 %d 条，补充 rpcName 成功 %d 条，仍缺 %d 条"
          % (len(gated), len(gated_filled), len(gated) - len(gated_filled)))
    missing = [r["dws_cmd"] for r in gated if not r["rpc_name"]]
    if missing:
        print("仍缺:", missing)

    # 5. 生成 Excel
    import pandas as pd
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils.dataframe import dataframe_to_rows

    df = pd.DataFrame(rows)
    order = ["tool_name", "dws_cmd", "effect", "confirmation", "bucket",
             "exit_code", "rpc_name", "rpc_source"]
    df = df[order]

    with pd.ExcelWriter(args.out, engine="openpyxl") as xw:
        df.to_excel(xw, index=False, sheet_name="gateway_full")
        ws = xw.sheets["gateway_full"]
        # 表头样式
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="4472C4")
        # bucket 着色
        colors = {"gateway": "C6EFCE", "gated": "FFEB9C", "local": "F2F2F2",
                  "timeout": "FFC7CE", "skipped_unsafe": "D9D9D9"}
        for i in range(2, ws.max_row + 1):
            b = ws.cell(row=i, column=5).value
            fill = colors.get(b)
            if fill:
                for c in range(1, ws.max_column + 1):
                    ws.cell(row=i, column=c).fill = PatternFill("solid", fgColor=fill)
        # 列宽
        widths = [34, 34, 12, 16, 15, 10, 34, 24]
        for idx, w in enumerate(widths, 1):
            ws.column_dimensions[chr(64 + idx)].width = w
        # 冻结首行 + 筛选
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions

    print("Excel 已生成:", args.out)


if __name__ == "__main__":
    main()
