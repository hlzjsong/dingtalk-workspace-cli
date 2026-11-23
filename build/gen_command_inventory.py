#!/usr/bin/env python3
# 生成 DWS 全量指令清单：业务模块 / 指令 / toolName / 业务场景。
# toolName 三源：schema interface_ref（pinned）→ 代码调用点（shortcut var 块 / helpers CLIPath 区域）→ local/复合编排标注。
import json
import os
import re
import shlex
import subprocess
import sys
import importlib.util
import tempfile
from collections import OrderedDict, Counter

ROOT = '/Users/muling.cs/IdeaProjects/dingtalk-workspace-cli'
SCHEMA = os.path.join(ROOT, 'build/schema_all.json')
DST = '/Users/muling.cs/Downloads/DWS全量指令-模块-toolName-业务场景.xlsx'

# 复用正式 smoke 脚本的 mock 值生成与必填/互斥/required_when 选择逻辑
_spec = importlib.util.spec_from_file_location(
    'schema_smoke', os.path.join(ROOT, 'scripts/dev/schema_command_smoke.py'))
smoke = importlib.util.module_from_spec(_spec)
sys.modules['schema_smoke'] = smoke
_spec.loader.exec_module(smoke)

# mock 文件类参数指向的 fixture 不存在会导致本地校验失败，预创建
for _fn, _content in (('dws-schema-smoke-fixture.txt', 'mock fixture\n'),
                      ('dws-schema-smoke-style.json', '[]')):
    _fp = os.path.join(tempfile.gettempdir(), _fn)
    if not os.path.exists(_fp):
        with open(_fp, 'w') as _f:
            _f.write(_content)

MODULE_ZH = {
    'agoal': 'Agoal 目标管理', 'aicard': '互动卡片', 'aisearch': 'AI 搜问',
    'aitable': 'AI 表格', 'attendance': '考勤', 'audit': '本地审计',
    'calendar': '日历', 'chat': '会话与群聊', 'contact': '通讯录',
    'contract': '智能合同', 'dev': '开放平台开发', 'devapp': '应用管理',
    'devdoc': '开放平台文档', 'ding': 'DING 消息', 'dingtalk-tag': '标签连接器',
    'doc': '在线文档', 'drive': '钉盘', 'event': '事件监听',
    'hrbrain': '组织大脑', 'html': '原生 HTML', 'live': '直播',
    'mail': '邮箱', 'markdown': '原生 Markdown', 'mcp': 'MCP 服务',
    'mind': '思维导图', 'minutes': 'AI 听记', 'oa': 'OA 审批',
    'pat': 'PAT 授权', 'report': '日志日报', 'sheet': '电子表格',
    'todo': '待办', 'whiteboard': '白板', 'wiki': '知识库',
}

CALL_RE = re.compile(
    r'[Cc]allMCP[A-Za-z]*\(\s*(?:(?:ctx|cmd\.Context\(\)|context\.Background\(\))\s*,\s*)?'
    r'(?:(?:"([a-zA-Z0-9-]+)"|([A-Za-z_][A-Za-z0-9_]*))\s*,\s*)?"([A-Za-z_][A-Za-z0-9_]*)"')
CALL_CONST_RE = re.compile(r'[Cc]allMCP[A-Za-z]*\([^)]*?\b(\w+Tool\w*|tool[A-Z]\w*)\b')
TOOL_KV_RE = re.compile(r'(?:Tool|tool)\s*[:=]\s*"([A-Za-z_][A-Za-z0-9_]*)"')
OA_PAGE_RE = re.compile(r'oaInstancePage\(rt,\s*"([a-z_]+)"')
WRAP_TOOL_RE = re.compile(
    r'\b[a-zA-Z_]\w*\((?:rt|cmd|ctx)(?:\.Context\(\))?,\s*(?:"[a-z-]+",\s*)?'
    r'"((?:get|list|query|search|create|update|delete|submit|export|import|add|remove|set|apply|save|send|recall|check|download|upload|commit|init|read|write|batch|sync|move|copy|rename|star|unstar|publish|unpublish|insert|edit|promote|complete|reopen|enable|disable|mark|unmark)_[a-z0-9_]+)"')
SNAKE_RE = re.compile(r'"([a-z][a-z0-9]*(?:_[a-z0-9]+)+)"(?!\s*:)')
VERB_PREFIX = re.compile(r'^(?:get|list|query|search|create|update|delete|submit|export|import|add|remove|set|apply|save|send|recall|check|download|upload|commit|init|read|write|batch|sync|move|copy|rename|star|unstar|publish|unpublish|insert|edit|promote|complete|reopen|lock|unlock|reply|forward|combine|transfer|archive|draft|resolve|verify|lint|fetch|pull|push|bind|unbind|grant|revoke|approve|reject|redirect|revert|append|hide|show|top|untop|mute|unmute|favorite|unfavorite|decrypt|encrypt|enable|disable|mark|unmark|otable)_')
SNAKE_BAD_SUFFIX = re.compile(r'_(?:time|count|error|errors|incomplete|untrusted|full|page|items|gateway|required|interrupted|failure|ids|keys|flags|params|args|status_ledger)$')
# 非 rpc 噪声词：裸服务名与本地编排助手函数名（会混入 SNAKE/TOOL_KV 提取）
NOISE_WORDS = {'doc', 'im', 'chat', 'minutes', 'todo', 'drive', 'sheet', 'calendar', 'contact', 'aitable', 'oa', 'mail', 'wiki', 'bot', 'contract', 'whiteboard', 'live', 'ding', 'report', 'attendance', 'aisearch', 'dev', 'op-app',
               'append_in_order', 'resolve_created_document', 'write_jsonml', 'delete_created_document', 'resolve_inserted_id', 'read_at_execution', 'create_then_save_draft', 'upload_then_create_skill', 'complete_response',
               # 错误上报/阶段标签（calendarStageError / completed append / WithReason），非 rpc
               'update_event', 'remove_attendees', 'add_attendees', 'verify_event', 'verify_attendees',
               'verify_write', 'rename_default_sheet', 'apply_styles', 'batch_write_failed', 'query_failed',
               'delete_readback_unknown', 'delete_readback_present', 'read_failed_or_identity_mismatch',
               'query_aborted', 'reply_identity_mismatch', 'upload_oss', 'insert_block', 'resolve_upload',
               'revoke_new_permissions', 'send_messages', 'write_terminal_success', 'read_failed_or_unknown'}
# 常量声明：单变量赋值行（含顶层 const 块缩进条目与函数内局部 const）；
# 排除多变量赋值（tool, idKey, readTool = "create_chart", ... 是函数内局部路由变量，不是常量）
CONST_RE = re.compile(r'^[ \t]*(?:const[ \t]+|var[ \t]+)?(\w+)[ \t]*=[ \t]*"([^"\n]+)"', re.M)
STR_RE = re.compile(r'"(?:[^"\\]|\\.)*"')


def read(p):
    with open(p, encoding='utf-8') as f:
        return f.read()


def go_files(dirs):
    out = []
    for d in dirs:
        for base, _, files in os.walk(os.path.join(ROOT, d)):
            for fn in files:
                if fn.endswith('.go') and not fn.endswith('_test.go'):
                    out.append(os.path.join(base, fn))
    return out


def extract_rpcs(text, const_map=None):
    """按出现顺序去重收集 rpc 名与服务归属。"""
    found = OrderedDict()
    for m in CALL_RE.finditer(text):
        server, ident, tool = m.group(1), m.group(2), m.group(3)
        if not server and ident and const_map:
            server = const_map.get(ident, '')
        found.setdefault(tool, server or '')
    for rx in (TOOL_KV_RE, OA_PAGE_RE, WRAP_TOOL_RE):
        for m in rx.finditer(text):
            if '/' not in m.group(1):
                found.setdefault(m.group(1), '')
    if const_map:
        for m in CALL_CONST_RE.finditer(text):
            if m.group(1) in const_map:
                found.setdefault(const_map[m.group(1)], '')
    for m in SNAKE_RE.finditer(text):
        v = m.group(1)
        if VERB_PREFIX.match(v) and not SNAKE_BAD_SUFFIX.search(v):
            found.setdefault(v, '')
    for w in NOISE_WORDS:
        found.pop(w, None)
    # 裸小写单词（无下划线且非 camelCase）不是 rpc：action 标签/服务名噪声
    for w in [k for k in found if '_' not in k and k.islower()]:
        found.pop(w, None)
    return found


def block_end(lines, start):
    """从 start 行做括号/brace 匹配（先剥离字符串字面量），返回块结束行号。
    单行自平衡块（表驱动条目）也在当行返回。"""
    depth = 0
    seen = False
    for i in range(start, len(lines)):
        stripped = STR_RE.sub('', ''.join(lines[i].split('`')[::2]))
        opens = stripped.count('{') + stripped.count('(')
        depth += opens - stripped.count('}') - stripped.count(')')
        if opens > 0:
            seen = True
        if seen and depth <= 0 and (i > start or opens > 0):
            return i
    return len(lines) - 1


DIR_CACHE = {}
CALLGRAPH = {}


def dir_lines(path):
    d = os.path.dirname(path)
    if d not in DIR_CACHE:
        entries = [(p, read(p).split('\n')) for p in go_files([os.path.relpath(d, ROOT)])]
        DIR_CACHE[d] = entries
        cg = {}
        for p, l2 in entries:
            for j, ln in enumerate(l2):
                m = re.match(r'^func (\w+)\(', ln)
                if m:
                    chunk = '\n'.join(l2[j:block_end(l2, j) + 1])
                    if re.search(r'[Cc]allMCP', chunk):
                        cg.setdefault(m.group(1), chunk)
        CALLGRAPH[d] = cg
    return DIR_CACHE[d]


HOOK_RE = re.compile(r'(?:Execute|RunE|PreRunE|PostMount|Call|Validate):\s*([a-zA-Z_]\w*)')
EXEC_CALL_RE = re.compile(r'\b(execute[A-Z]\w*)\(')
VARNAME_MAP = {}


def file_product(path):
    rel = os.path.relpath(path, ROOT)
    parts = rel.split(os.sep)
    if 'shortcut' in parts:
        i = parts.index('shortcut')
        if i + 2 < len(parts):
            return parts[i + 1]
    return os.path.basename(path).split('_')[0].split('.')[0]


def merge_varnames(body, rpcs, path=''):
    # 先剥离注释与字符串字面量；var 名归并按产品隔离（Search/Download/Upload 等通用名跨产品重名）
    clean = re.sub(r'/\*.*?\*/', '', body, flags=re.S)
    clean = re.sub(r'//[^\n]*', '', clean)
    clean = STR_RE.sub('', clean)
    clean = ''.join(clean.split('`')[::2])
    prod = file_product(path) if path else ''
    for vn, (vprod, vr) in VARNAME_MAP.items():
        if prod and vprod != prod:
            continue
        if re.search(r'\b' + vn + r'\b', clean):
            for k, v in vr.items():
                rpcs.setdefault(k, v)
    return rpcs


def expand_hooks(body, path, lines):
    """命名钩子（Execute: fn / RunE: fn）与 execute* 包装跨函数展开，最多两层。
    泛化展开只扫新增块的代码部分（剥离注释/字符串），避免提示文案里的命令名被误当函数。"""
    dir_lines(path)
    cg = CALLGRAPH.get(os.path.dirname(path), {})
    added_chunks = set()
    frontier = body
    for _ in range(2):
        names = set(HOOK_RE.findall(frontier)) | set(EXEC_CALL_RE.findall(frontier))
        clean = re.sub(r'//[^\n]*', '', frontier)
        clean = STR_RE.sub('', clean)
        clean = ''.join(clean.split('`')[::2])
        names |= {n for n in re.findall(r'\b([a-zA-Z_]\w*)\(', clean) if n in cg}
        if os.sep + 'helpers' + os.sep in path:
            # helpers 目录跨产品共享：泛化展开仅限同文件，命名钩子仍可跨文件
            local_funcs = {re.match(r'^func (\w+)\(', ln).group(1)
                           for ln in lines if re.match(r'^func (\w+)\(', ln)}
            names = {n for n in names if n in local_funcs
                     or n in set(HOOK_RE.findall(frontier)) | set(EXEC_CALL_RE.findall(frontier))}
        new_body = ''
        for nm in sorted(names):
            chunk = cg.get(nm)
            if chunk is None:
                for j, ln in enumerate(lines):
                    if re.match(r'^func ' + nm + r'\(', ln):
                        chunk = '\n'.join(lines[j:block_end(lines, j) + 1])
                        break
            if chunk is None:
                for p2, l2 in dir_lines(path):
                    for j, ln in enumerate(l2):
                        if re.match(r'^func ' + nm + r'\(', ln):
                            chunk = '\n'.join(l2[j:block_end(l2, j) + 1])
                            break
                    if chunk:
                        break
            if chunk and chunk not in added_chunks:
                added_chunks.add(chunk)
                new_body += '\n' + chunk
        if not new_body:
            break
        body += new_body
        frontier = new_body
    return body


# ---------- 1. shortcut var 块 / 包装构造 / 表驱动条目 ----------
shortcut_map = {}   # cli_path -> (rpcs OrderedDict, file)
const_map = {}
for path in go_files(['internal/shortcut', 'internal/helpers', 'internal/whiteboard', 'internal/syncdata']):
    src = read(path)
    for m in CONST_RE.finditer(src):
        const_map.setdefault(m.group(1), m.group(2))
# 别名常量传递解析：toolQuery = whiteboardcore.EmbeddedQueryTool → 字面量值
for _ in range(2):
    for path in go_files(['internal/shortcut', 'internal/helpers', 'internal/whiteboard']):
        for m in re.finditer(r'(\w+)\s*=\s*(?:\w+\.)?(\w+Tool)\b', read(path)):
            if m.group(2) in const_map:
                const_map.setdefault(m.group(1), const_map[m.group(2)])
for path in go_files(['internal/shortcut']):
    if 'generated' in os.path.basename(path):
        continue
    src = read(path)
    lines = src.split('\n')
    product = os.path.basename(os.path.dirname(path))
    for i, ln in enumerate(lines):
        key = None
        if re.match(r'var \w+ = shortcut\.Shortcut\{', ln):
            end = block_end(lines, i)
            body = '\n'.join(lines[i:end + 1])
            svc = re.search(r'Service:\s*"([^"]+)"', body)
            cmd = re.search(r'Command:\s*"([^"]+)"', body)
            clip = re.search(r'CLIPath:\s*"([^"]+)"', body)
            if cmd:
                key = clip.group(1) if clip else f'{svc.group(1) if svc else product} {cmd.group(1)}'.strip()
        elif re.match(r'var \w+ = \w+\(', ln):
            end = block_end(lines, i)
            body = '\n'.join(lines[i:end + 1])
            first = re.search(r'\(\s*"(\+[^"]+)"', body)
            if first:
                key = f'{product} {first.group(1)}'
        elif re.search(r'\{command:\s*"(\+[^"]+)"', ln):
            key = f'{product} {re.search(chr(123) + r"command:\s*\"(\+[^\"]+)\"", ln).group(1)}'
            end = block_end(lines, i)
            body = '\n'.join(lines[i:end + 1])
        else:
            continue
        if not key:
            continue
        raw_body = body
        body = expand_hooks(body, path, lines)
        # var 名归并仅限原始 var 块（兼容别名构造参数）；展开后的函数体会引入同名词误匹配
        rpcs = merge_varnames(raw_body, extract_rpcs(body, const_map), path)
        for cname, cval in const_map.items():
            if ('Tool' in cname or re.match(r'tool[A-Z]', cname)) and re.search(r'\b' + cname + r'\b', body):
                rpcs.setdefault(cval, '')
        if rpcs:
            shortcut_map.setdefault(key, (rpcs, os.path.relpath(path, ROOT)))
            vm = re.match(r'var (\w+) =', ln)
            if vm:
                VARNAME_MAP.setdefault(vm.group(1), (product, rpcs))

def expand_meta(body, path, lines, const_map):
    """DeclareLeafMetadata 的 Tool 常量与命令变量回指。"""
    for m in re.finditer(r'\bTool:\s*(\w+)', body):
        nm = m.group(1)
        # 只认真正常量名（*Tool* / toolXxx）；裸局部变量 tool 可能被其他产品的局部赋值污染
        if nm in const_map and ('Tool' in nm or re.match(r'tool[A-Z]', nm)):
            body += '\ncallMCPTool("' + const_map[nm] + '")\n'
    for m in re.finditer(r'DeclareLeafMetadata\(\s*(\w+)', body):
        nm = m.group(1)
        for j, ln in enumerate(lines):
            if re.match(r'^(var )?' + nm + r'\s*[:=]', ln) or re.match(r'^var ' + nm + r' =', ln):
                body += '\n' + '\n'.join(lines[j:block_end(lines, j) + 1])
                break
    return body


# ---------- 2. helpers CLIPath 区域 ----------
helper_index = {}   # cli_path -> (file, line_idx)
for path in go_files(['internal/helpers']):
    if os.path.basename(path).endswith('_schema.go'):
        continue
    lines = read(path).split('\n')
    for i, ln in enumerate(lines):
        m = re.search(r'(?:Primary)?CLIPath:\s*"([^"]+)"', ln)
        if m:
            helper_index.setdefault(m.group(1), (path, i))


def helper_rpcs(cli_path):
    ent = helper_index.get(cli_path)
    if not ent:
        return None, None
    path, i = ent
    lines = read(path).split('\n')
    start = 0
    for j in range(i, -1, -1):
        if re.match(r'^(var|func)\s', lines[j]):
            start = j
            break
    leaf = cli_path.split()[-1]
    use_at = None
    for j in range(i, start - 1, -1):
        if lines[j].rstrip() == '}':   # 函数边界：不得越过上一个函数去找 Use
            break
        if re.search(r'Use:\s*"' + re.escape(leaf) + r'"', lines[j]):
            use_at = j
            break
    if use_at is not None:
        top = start
        start = use_at
        lit = use_at
        for j in range(use_at, top - 1, -1):
            if re.search(r'(cobra\.Command|LeafSpec|corecmd\.Spec)\{', lines[j]):
                lit = j
                break
        end = block_end(lines, lit)
        body = '\n'.join(lines[start:end + 1])
    else:
        # CLIPath 在集中 DeclareLeafMetadata 块内：只取该 metadata 块 + 回指命令变量的构造行/构造器
        dm = None
        dm_at = None
        for j in range(i, start - 1, -1):
            m = re.search(r'DeclareLeafMetadata\(\s*(\w+)', lines[j])
            if m:
                dm = m.group(1)
                dm_at = j
                break
        if dm_at is not None:
            body = '\n'.join(lines[dm_at:block_end(lines, dm_at) + 1])
        else:
            body = '\n'.join(lines[start:block_end(lines, start) + 1])
        if dm:
            for j, ln in enumerate(lines):
                if re.match(r'\s*' + dm + r'\s*:=', ln):
                    if re.search(r'&cobra\.Command\{', ln):
                        body += '\n' + '\n'.join(lines[j:block_end(lines, j) + 1])
                    else:
                        cm = re.search(r':=\s*(\w+)\(', ln)
                        if cm:
                            body += '\n' + cm.group(1) + '('  # 交给 expand_hooks 展开构造器
                    break
    raw_body = body
    body = expand_hooks(body, path, lines)
    body = expand_meta(body, path, lines, const_map)
    rpcs = merge_varnames(raw_body, extract_rpcs(body, const_map), path)
    for cname, cval in const_map.items():
        if ('Tool' in cname or re.match(r'tool[A-Z]', cname)) and re.search(r'\b' + cname + r'\b', body):
            rpcs.setdefault(cval, '')
    return rpcs, os.path.relpath(path, ROOT)


# ---------- 2a. contract 专用：CLIPath 声明在 contract_schema.go，rpc 在 contract.go 命令块内；按 Use + 变量名前缀匹配 ----------
contract_blocks = []   # (varname, use, rpcs)
_cp = os.path.join(ROOT, 'internal/helpers/contract.go')
_clines = read(_cp).split('\n')
for _i, _ln in enumerate(_clines):
    _cm = re.match(r'\s*(\w+) := &cobra\.Command\{', _ln)
    if not _cm:
        continue
    _end = block_end(_clines, _i)
    _body = '\n'.join(_clines[_i:_end + 1])
    _um = re.search(r'Use:\s*"([^"]+)"', _body)
    if not _um:
        continue
    _body = expand_hooks(_body, _cp, _clines)
    _rpcs = extract_rpcs(_body, const_map)
    contract_blocks.append((_cm.group(1), _um.group(1), _rpcs))


def contract_rpcs(cli_path):
    parts = cli_path.split()[1:]   # 去掉 'contract'
    if not parts:
        return None, None
    leaf = parts[-1]
    prefix = parts[0].lower() if len(parts) > 1 else None
    for vn, use, rpcs in contract_blocks:
        if use != leaf or not rpcs:
            continue
        if prefix is None or vn.lower().startswith(prefix):
            return rpcs, 'internal/helpers/contract.go'
    return None, None


# ---------- 2b.  quoted-path 锚点回退（dev event / dev mcp 等常量身份声明） ----------
quote_index = {}
for path in go_files(['internal/helpers', 'internal/shortcut']):
    if any(k in os.path.basename(path) for k in ('ledger', 'exclusions', 'catalog', 'generated', '_schema')):
        continue
    lines = read(path).split('\n')
    for i, ln in enumerate(lines):
        for s in re.findall(r'"([^"]{4,60})"', ln):
            if ' ' in s or s.startswith('+'):
                quote_index.setdefault(s, []).append((path, i))


def anchor_rpcs(cli_path):
    hits = quote_index.get(cli_path) or []
    leaf = cli_path.split()[-1]
    product = cli_path.split()[0]

    def prod_match(p):
        return (os.path.basename(os.path.dirname(p)) == product
                or os.path.basename(p).split('_')[0].split('.')[0] == product)

    # 本产品目录/文件的命中优先，避免提示文案里的跨产品路径字符串误匹配
    hits = sorted(hits, key=lambda h: 0 if prod_match(h[0]) else 1)
    if leaf.startswith('+'):
        # leaf 短名（+search/+update 等）跨产品重名：仅限本产品目录/文件，避免误匹配
        hits = hits + [(p, i) for p, i in (quote_index.get(leaf) or []) if prod_match(p)]
    for path, i in hits:
        lines = read(path).split('\n')
        start = i
        for j in range(i, -1, -1):
            if re.match(r'^(var|func)\s', lines[j]):
                start = j
                break
        end = len(lines) - 1
        for j in range(i + 1, len(lines)):
            if re.match(r'^(var|func)\s', lines[j]):
                end = j - 1
                break
        body = '\n'.join(lines[start:end + 1])
        raw_body = body
        body = expand_hooks(body, path, lines)
        body = expand_meta(body, path, lines, const_map)
        rpcs = merge_varnames(raw_body, extract_rpcs(body, const_map), path)
        for cname in re.findall(r'\b(\w+Tool\w*|tool[A-Z]\w*)\b', lines[i]):
            if cname in const_map:
                rpcs.setdefault(const_map[cname], '')
        if rpcs:
            return rpcs, os.path.relpath(path, ROOT)
    return None, None


# ---------- 3. schema 行 ----------
def mock_columns(leaf):
    """返回 (必填参数mock, 可选参数mock, mock测试命令)。命令只挂必填（含 required_when/one_of 选择），不注入 --yes。"""
    params = leaf.get('parameters') or {}
    canonical = str(leaf.get('canonical_path', ''))
    sel_p, sel_pos = smoke.selected_inputs(leaf, False, ())
    req, opt = [], []
    argv = ['dws'] + shlex.split(str(leaf.get('cli_path', '')))
    for pos in sorted(leaf.get('positionals') or [], key=lambda x: int(x.get('index', 0))):
        nm = str(pos.get('name', ''))
        if nm in sel_pos:
            v = smoke.value_for(nm, pos, canonical)
            argv.append('' if v is None else shlex.quote(v))
    for flag in sorted(params):
        if flag == 'yes':
            continue
        p = params[flag] or {}
        typ = str(p.get('type', 'string'))
        v = smoke.value_for(flag, p, canonical)
        line = f'--{flag} ({typ}) = ' + ('〈bool 旗标〉' if v is None else v)
        if flag in sel_p:
            req.append(line)
            if v is None:
                argv.append(f'--{flag}')
            else:
                argv += [f'--{flag}', shlex.quote(v)]
        else:
            opt.append(line)
    return ('\n'.join(req) or '—（无必填参数）', '\n'.join(opt) or '—', ' '.join(argv))


HELP_FLAG_RE = re.compile(r'^\s*(?:-[a-zA-Z], )?--([a-zA-Z0-9-]+)(?:[ ,]([a-zA-Z]+))?\s{2,}(.*)$', re.M)
UNSAFE_EXCL = ('auth login', 'auth logout', 'auth reset', 'auth migrate-keychain', 'auth import',
               'auth export', 'upgrade', 'plugin remove', 'plugin disable', 'plugin enable',
               'plugin create', 'plugin build', 'plugin install', 'profile switch', 'profile use')


def help_mock_columns(cp, help_text):
    """评审排除命令无 schema 参数：从 --help 解析 flag，按描述判必填，mock 值同 smoke 规则。
    无显式必填时从首条示例推导所需旗标；usage 中的位置参数一并 mock。"""
    req, opt = [], []
    argv = ['dws'] + cp.split()
    short_map = dict(re.findall(r'(-[a-zA-Z]), --([a-zA-Z0-9-]+)', help_text))
    typ_map = {}
    for m in HELP_FLAG_RE.finditer(help_text):
        flag, typ, desc = m.group(1), (m.group(2) or 'boolean').lower(), m.group(3)
        if flag in smoke.GLOBAL_EXECUTION_CONTROL_FLAGS or flag in smoke.COBRA_FRAMEWORK_FLAGS:
            continue
        if typ in ('string', 'int', 'integer', 'float', 'number', 'strings', 'ints'):
            p = {'type': 'integer' if typ in ('int', 'integer', 'ints') else 'string', 'description': desc}
        else:
            p = {'type': 'boolean', 'description': desc}
        v = smoke.value_for(flag, p, '')
        typ_map[flag] = p['type']
        is_req = '必填' in desc or 'required' in desc.lower()
        line = f'--{flag} ({p["type"]}) = ' + ('〈bool 旗标〉' if v is None else v)
        (req if is_req else opt).append(line)
        if is_req:
            if v is None:
                argv.append(f'--{flag}')
            else:
                argv += [f'--{flag}', shlex.quote(v)]
    # usage 位置参数：<path> / [file] 等
    um = re.search(r'^\s*dws ' + re.escape(cp) + r' ((?:[<\[][a-zA-Z0-9_.-]+[>\]]\s*)+)', help_text, re.M)
    if um:
        for pos in re.findall(r'[<\[]([a-zA-Z0-9_.-]+)[>\]]', um.group(1)):
            if pos == 'flags':
                continue
            v = smoke.value_for(pos, {'type': 'string', 'description': pos}, '')
            req.append(f'<{pos}> ( positional ) = {v}')
            argv.append(shlex.quote(v))
    # 无显式必填：从首条示例推导旗标（plugin install --dir / auth import -i 等）
    if not req:
        for ex in re.finditer(r'^\s*dws ' + re.escape(cp) + r' (.+)$', help_text, re.M):
            if '-' not in ex.group(1):
                continue
            toks = shlex.split(ex.group(1), comments=True)
            i = 0
            while i < len(toks):
                t = toks[i]
                name = None
                if t.startswith('--'):
                    name = t[2:]
                elif t in short_map:
                    name = short_map[t]
                if name and name not in smoke.GLOBAL_EXECUTION_CONTROL_FLAGS and name not in smoke.COBRA_FRAMEWORK_FLAGS:
                    if typ_map.get(name) != 'boolean' and i + 1 < len(toks) and not toks[i + 1].startswith('-'):
                        mv = smoke.value_for(name, {'type': 'string', 'description': ''}, '')
                        argv += ['--' + name, shlex.quote(mv)]
                        req.append(f'--{name} (string) = {mv}（示例推导）')
                        i += 2
                        continue
                    argv.append('--' + name)
                    req.append(f'--{name}〈bool 旗标〉（示例推导）')
                i += 1
            if req:
                break
    cmd = ' '.join(argv)
    if any(cp == u or cp.startswith(u + ' ') for u in UNSAFE_EXCL):
        cmd = '⚠️ 会改变登录态/本机状态，请人工确认后执行：' + cmd
    return ('\n'.join(req) or '—（无必填参数）', '\n'.join(opt) or '—', cmd)

# 已人工核实的跨服务任务链（代码闭包路由，区域提取不可达）
MANUAL = {
    'drive export': ('submit_export_job → query_task', 'doc/drive'),
    'drive export get': ('query_task', 'drive'),
    'event consume': ('—（Stream 长连接订阅，非 MCP tools/call）', 'event'),
    'event +listen-im': ('—（Stream 长连接订阅，非 MCP tools/call）', 'event'),
    'event schema': ('—（本地事件目录查询）', 'event'),
    'event status': ('—（本地订阅进程状态）', 'event'),
    'event stop': ('—（本地订阅进程控制）', 'event'),
    'drive status': ('—（本地同步状态比对）', 'drive'),
    'mcp market search': ('—（市场 HTTP API，非 MCP tools/call）', 'mcp'),
    'mcp url get': ('—（本地配置/市场 HTTP API）', 'mcp'),
    'mcp published invoke': ('动态（运行时指定的已发布 MCP 工具名）', 'published-mcp'),
    'mcp published tools': ('动态（已发布 MCP 的 tools/list）', 'published-mcp'),
    # 以下均经代码位点人工核实（表驱动 tool map / 常量 / 路由声明）
    'aitable +form-create': ('create_form_view → list_form_views', 'aitable'),
    'aitable +form-get': ('list_form_views → list_form_fields', 'aitable'),
    'aitable +form-questions-remove': ('update_form_field_hidden', 'aitable'),
    'aitable +form-submit': ('submit_form', 'aitable'),
    'aitable +resolve-field': ('get_fields', 'aitable'),
    'aitable +resolve-view': ('get_views', 'aitable'),
    'ding +send-by-message': ('send_ding_by_message', 'im'),
    'doc +create-with-media': ('create_document → insert_document_block（含媒体上传事务）', 'doc'),
    'doc +download-overwrite': ('download_doc_attachment（+ 本地覆盖写）', 'doc'),
    'drive +publish-set': ('set_file_publish', 'drive'),
    'drive +publish-unset': ('set_file_publish', 'drive'),
    'todo +complete': ('update_todo_done_status', 'todo'),
    'todo +reopen': ('update_todo_done_status', 'todo'),
    'todo +upload-attachment': ('—（路由到 todo task add-attachment，本命令不发 RPC）', 'todo'),
    'whiteboard template personal save': ('save_personal_whiteboard_tpl', 'whiteboard'),
    'whiteboard template personal list': ('list_personal_whiteboard_tpls', 'whiteboard'),
    'whiteboard template personal create': ('apply_personal_whiteboard_tpl', 'whiteboard'),
    'whiteboard template team save': ('save_team_whiteboard_tpl', 'whiteboard'),
    'whiteboard template team list': ('list_team_whiteboard_tpls', 'whiteboard'),
    'whiteboard template team create': ('apply_team_whiteboard_tpl', 'whiteboard'),
    'whiteboard template public list': ('list_public_whiteboard_tpls', 'whiteboard'),
    'whiteboard template public create': ('apply_public_whiteboard_tpl', 'whiteboard'),
    'aisearch +search-behavior': ('search_enterprise_behavior', 'aisearch'),
    'aisearch +search-enterprise': ('search_enterprise', 'aisearch'),
    'live +list-my-lives': ('get_my_lives', 'live'),
    'minutes record start': ('执行听记指令-发起AI听记录音', 'minutes'),
    'minutes record pause': ('执行听记指令-发起AI听记录音', 'minutes'),
    'minutes record resume': ('执行听记指令-发起AI听记录音', 'minutes'),
    'minutes record stop': ('执行听记指令-发起AI听记录音', 'minutes'),
    'minutes +list-all': ('list_by_keyword_and_time_range', 'minutes'),
    'minutes +list-mine': ('list_by_keyword_and_time_range', 'minutes'),
    'aitable +resolve-base': ('get_base', 'aitable'),
    'aitable +resolve-table': ('get_tables', 'aitable'),
    'aitable +read-batch': ('动态（--requests 指定的只读白名单 tool 列表）', 'aitable'),
    'aitable view update aggregate': ('update_view', 'aitable'),
    'aitable view update card': ('update_view', 'aitable'),
    'aitable view update field-widths': ('update_view', 'aitable'),
    'aitable view update timebar': ('update_view', 'aitable'),
    'chat crypto decrypt': ('batch_ding_decrypt_messages', 'im'),
    'html create': ('—（本地 HTML 文件操作）', 'html'),
    'html fetch': ('—（HTTP fetch + 本地落盘）', 'html'),
    'html overwrite': ('—（本地 HTML 文件操作）', 'html'),
    'html patch': ('—（本地 HTML 文件操作）', 'html'),
    'markdown create': ('—（本地 Markdown 文件操作）', 'markdown'),
    'markdown fetch': ('—（HTTP fetch + 本地落盘）', 'markdown'),
    'markdown overwrite': ('—（本地 Markdown 文件操作）', 'markdown'),
    'markdown patch': ('—（本地 Markdown 文件操作）', 'markdown'),
    'dev connect': ('—（本地连接器进程控制）', 'dev'),
    'dev connect list': ('—（本地连接器进程控制）', 'dev'),
    'dev connect restart': ('—（本地连接器进程控制）', 'dev'),
    'dingtalk-tag connect unbind': ('—（本地连接器绑定管理）', 'dingtalk-tag'),
    'chat conversation-file upload': ('init_conversation_file_upload → commit_conversation_file_upload', 'im'),
    'drive +star-add': ('mark_star', 'drive'),
    'drive +star-remove': ('unmark_star', 'drive'),
    'contact ext-field list': ('get_org_ext_fields', 'contact'),
    'aitable +task-report': ('—（本地检查点离线统计，不发 RPC）', 'aitable'),
    'aitable +record-download-attachment': ('query_records（读附件单元格）→ HTTPS 下载', 'aitable'),
    'aitable psql': ('otable_pg_list_tables / otable_pg_describe_table / otable_pg_execute（按 -l/-t/-c 路由）', 'aitable'),
    'sheet range read': ('get_cell_infos', 'sheet'),
    'minutes +list-shared': ('list_by_keyword_and_time_range', 'minutes'),
    'pat +authorize': ('—（本地 PAT 授权/浏览器流程）', 'pat'),
    'pat +browser-policy': ('—（本地浏览器策略配置）', 'pat'),
    'devapp +enable': ('enable_dev_app', 'op-app'),
    # 最后一批 composite 收尾（均经代码位点人工核实）
    'aitable form questions create': ('create_fields', 'aitable'),  # RunE 别名 → field create（aitable.go:6809）
    'chat +dm': ('search_contact_by_key_word → send_personal_message', 'contact/im'),  # smart/dm.go → targetresolver + unified_send.go:703
    'chat +send-to-group': ('search_groups → send_personal_message', 'im'),  # smart/send_to_group.go → ResolveChatTarget + ExecuteResolvedUserMarkdown
    'doc import get': ('query_import_task', 'doc'),  # import_flow.go:888
    'doc +import': ('create_import_session → confirm_import → query_import_task（白名单外格式回退文件上传）', 'doc'),  # content_shortcuts.go:664 → RunDocImportShortcut → import_flow.go
    'oa approval image upload': ('—（HTTP dingtalk-file/upload_media 上传，非 MCP tools/call）', 'oa'),  # oa_image_upload.go Long
    'sheet import create': ('create_import_session → confirm_import → query_import_task', 'doc'),  # sheetImportFlowConfig serverID=doc（import_flow.go:206）
    'sheet import get': ('query_import_task', 'doc'),  # 显式复用 doc server（import_flow.go:888）
    'sheet range batch-set-style': ('batch_update', 'sheet'),  # sheet_style.go:679
    'whiteboard query': ('read_whiteboard_content / get_whiteboard_detail（按内嵌/独立白板路由）', 'whiteboard'),  # whiteboardcore routing.go:19-24
    'whiteboard update': ('update_whiteboard / update_whiteboard_content（按内嵌/独立白板路由）', 'whiteboard'),
    'whiteboard +diff': ('read_whiteboard_content / get_whiteboard_detail（读快照后本地 diff，无写调用）', 'whiteboard'),  # whiteboard/diff.go
    'whiteboard +query': ('read_whiteboard_content / get_whiteboard_detail（按 --part-id 有无路由内嵌/独立）', 'whiteboard'),  # whiteboard.go:412 whiteboardQueryCall
    'whiteboard +update': ('update_whiteboard / update_whiteboard_content（按内嵌/独立白板路由）', 'whiteboard'),  # whiteboard.go:422 whiteboardUpdateCall
    # drive 文件夹镜像三命令：实现在 drive_pull/push/sync.go，drive.go 仅 DeclareLeafMetadata（区域提取会越界）
    'drive pull': ('list_files → download_file（+ HTTP 下载与本地原子落盘）', 'drive'),  # drive_pull.go:468 + 递归 list_files
    'drive push': ('list_files → create_folder / get_upload_info → commit_upload（+ OSS 上传）', 'drive'),  # drive_push.go:296/700/781/801
    'drive sync': ('list_files → download_file / create_folder / get_upload_info → commit_upload（双向镜像 + 冲突策略）', 'drive'),  # drive_sync.go 复用 pull/push 原语
    # contract review 组已下线：Hidden 兼容叶子，执行立即 command_retired，不发 RPC（contract.go:309-363）
    'contract review benefit': ('—（已下线，执行即 command_retired；旧 MCP queryContractReviewBenefit）', 'contract'),
    'contract review create': ('—（已下线，执行即 command_retired；旧 MCP createContractReviewTask）', 'contract'),
    'contract review analysis': ('—（已下线，执行即 command_retired；旧 MCP contractAnalysis）', 'contract'),
    'contract review result': ('—（已下线，执行即 command_retired；旧 MCP queryContractReviewResult）', 'contract'),
    # 最后一轮 QA 核实（跨文件委托 / 动态路由 / 本地协议）
    'aisearch +search-person': ('enterprise_person_search', 'aisearch'),  # aisearch.go:107 executeSearchForSource
    'attendance +calculate-approve-duration': ('calculate_approve_duration', 'attendance-wukong'),  # attendance.go:859
    'attendance +get-schedule': ('getScheduleByRange', 'attendance-wukong'),  # attendance.go:1132（camelCase）
    'chat +chat-messages': ('list_conversation_message_v2 / list_individual_chat_message（按会话类型路由）', 'im'),  # smart/chat_messages.go:591-599
    'chat thread promote': ('—（已下线，消息转话题后端能力已下线；保留 Hidden 历史入口）', 'chat'),
    'doc style get': ('get_document_style', 'doc'),  # doc_style.go:21/388
    'doc style background set': ('update_document_style', 'doc'),
    'doc style background clear': ('update_document_style', 'doc'),
    'doc style cover set': ('get_doc_attachment_upload_info → update_document_style（封面上传/转存）', 'doc'),
    'doc style cover clear': ('update_document_style', 'doc'),
    'doc media upload': ('get_doc_attachment_upload_info（+ 本地 OSS PUT，返回 resourceId）', 'doc'),  # doc.go:3156 Long/凭证调用
    'doc +media-insert': ('get_doc_attachment_upload_info → insert_document_block（+ OSS 上传）', 'doc'),  # runMediaInsert doc.go:557/639
    'doc +resource-update': ('get_doc_attachment_upload_info → update_document_style（封面转存/设置）', 'doc'),  # runDocStyleCoverSet 桥接
    'drive +version-get': ('list_file_versions（分页精确定位版本号）', 'drive'),  # version_operations.go:212 findVersion
    'drive +upload': ('get_upload_info → commit_upload（+ OSS 上传；--workspace 走 get_file_upload_info → commit_uploaded_file）→ get_file_info 读回', 'drive/doc'),  # catalog_operations.go:476 + helpers/drive.go:475/530
    'sheet range batch-clear': ('batch_update', 'sheet'),  # sheet_batch.go:1649
    'whiteboard render': ('—（纯本地 OpenNodes SVG 渲染，不调用 MCP）', 'whiteboard'),
    'aitable +url-resolve': ('—（本地 URL 解析；--verify 时经 get_base / get_tables / get_fields / get_views 核对）', 'aitable'),  # url_resolve.go:65 + url_verify.go:21-37
    'event list': ('—（官方事件本地内置目录；应用事件经远端目录接口 ListCatalog，非固定 MCP toolName）', 'event'),  # app/event_personal_command.go:294
}
d = json.load(open(SCHEMA))
rows = []
stats = Counter()
for p in d['products']:
    pid = p['id']
    for t in p['tools']:
        if t.get('is_alias'):
            continue
        cp = t.get('cli_path') or t.get('primary_cli_path') or ''
        ir = t.get('interface_ref') or {}
        rpc = ir.get('rpc_name')
        server = ir.get('product_id') or ''
        if rpc:
            source = 'schema 声明（pinned）'
            stats['pinned'] += 1
        elif t.get('interface_mode') == 'local':
            rpc, server, source = '—', '', '本地命令，无 MCP 调用'
            stats['local'] += 1
        else:
            if cp in MANUAL:
                rpc, server = MANUAL[cp]
                source = '人工核实（协议/任务链/表驱动标注）'
                stats['code'] += 1
            else:
                rpcs, src_file = (None, None)
                if cp.startswith('contract '):
                    rpcs, src_file = contract_rpcs(cp)
                if rpcs is None:
                    rpcs, src_file = (shortcut_map.get(cp) or (None, None))
                if rpcs is None:
                    rpcs, src_file = helper_rpcs(cp)
                if rpcs is None:
                    rpcs, src_file = anchor_rpcs(cp)
                if rpcs is not None and len(rpcs) == 0:
                    rpcs = None
                if rpcs is None and (cp.startswith('dingtalk-tag channel') or pid == 'event'):
                    rpc, server = '—（本地连接器/Stream 协议，非 MCP tools/call）', pid
                    source = '人工核实（协议标注）'
                    stats['local'] += 1
                elif rpcs:
                    rpc = ' → '.join(rpcs.keys())
                    servers = [s for s in rpcs.values() if s]
                    server = '/'.join(OrderedDict.fromkeys(servers)) or pid
                    source = f'代码实现 {src_file}'
                    stats['code'] += 1
                else:
                    rpc = '复合编排（无单一 toolName）'
                    server = pid
                    source = '复合编排：' + (t.get('interface_reason') or '')[:80]
                    stats['composite'] += 1
        scenario = t.get('agent_summary') or t.get('description') or t.get('title') or ''
        rows.append([
            MODULE_ZH.get(pid, pid), cp, rpc, server, scenario,
            t.get('effect') or '', t.get('confirmation') or '', source,
            *mock_columns(t),
        ])

# ---------- 4. 评审排除命令 ----------
excl_src = read(os.path.join(ROOT, 'internal/cli/schema_command_exclusions.go'))
excl_paths = []
for m in re.finditer(r'Commands: \[\]string\{([^}]*)\}', excl_src, re.S):
    excl_paths += re.findall(r'"([^"]+)"', m.group(1))
excl_rows = []
for cp in excl_paths:
    help_text = ''
    try:
        help_text = subprocess.run([os.path.join(ROOT, 'dws')] + cp.split() + ['--help'],
                                   capture_output=True, text=True, timeout=20).stdout
        lines = [l.strip() for l in help_text.split('\n') if l.strip()]
        desc = lines[0] if lines else ''
    except Exception:
        desc = ''
    mod = MODULE_ZH.get(cp.split()[0], cp.split()[0])
    excl_rows.append([mod, cp, '—（评审排除，未进 Schema）', '', desc, '', '',
                      'schema_command_exclusions.go', *help_mock_columns(cp, help_text)])

# ---------- 5. 写 Excel ----------
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment

wb = openpyxl.Workbook()
ws = wb.active
ws.title = '指令明细'
header = ['业务模块', '指令', 'toolName', '服务归属', '业务场景', 'effect', 'confirmation', 'toolName 来源',
          '必填参数（mock）', '可选参数（mock）', 'mock测试命令']
ws.append(header)
for r in rows:
    ws.append(r)
ws2 = wb.create_sheet('评审排除命令')
ws2.append(header)
for r in excl_rows:
    ws2.append(r)
ws3 = wb.create_sheet('模块汇总')
ws3.append(['业务模块', '指令数', 'read', 'write/destructive', 'pinned', '代码补齐', '复合编排', '本地'])
agg = {}
for r in rows:
    a = agg.setdefault(r[0], Counter())
    a['n'] += 1
    a['read' if r[5] == 'read' else 'write'] += 1
    if r[7].startswith('schema'):
        a['pinned'] += 1
    elif r[7].startswith('代码'):
        a['code'] += 1
    elif r[7].startswith('复合'):
        a['composite'] += 1
    else:
        a['local'] += 1
for mod, a in sorted(agg.items(), key=lambda kv: -kv[1]['n']):
    ws3.append([mod, a['n'], a['read'], a['write'], a['pinned'], a['code'], a['composite'], a['local']])

fill = PatternFill('solid', fgColor='1F4E79')
for sheet in (ws, ws2, ws3):
    for c in sheet[1]:
        c.font = Font(bold=True, color='FFFFFF')
        c.fill = fill
    sheet.freeze_panes = 'A2'
    sheet.auto_filter.ref = sheet.dimensions
for sheet, widths in ((ws, [18, 42, 46, 14, 70, 10, 16, 50, 55, 55, 95]),
                      (ws2, [18, 42, 30, 14, 70, 10, 16, 34, 55, 55, 95]),
                      (ws3, [20, 8, 8, 16, 8, 10, 10, 8])):
    for i, w in enumerate(widths, 1):
        sheet.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w
    for row in sheet.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical='top')
wb.save(DST)
print('saved:', DST)
print('schema rows:', len(rows), 'exclusions:', len(excl_rows))
print('stats:', dict(stats))
missing = [r[1] for r in rows if r[2] == '复合编排（无单一 toolName）']
print('composite unresolved:', len(missing))
print(missing[:40])