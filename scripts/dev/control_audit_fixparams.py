#!/usr/bin/env python3
"""对管控审计中本地参数校验失败的指令做报错驱动迭代修参并重跑。

目标：把「本地校验拦截 / 未发请求(待甄别)」的指令参数修到能通过本地校验，
让请求真实到达网关（或被确认门槛/管控拒绝拦下），从而判定其管控状态。

方法：逐条执行 → 解析报错 → 按旗标语义/报错格式启发式修参 → 重试（≤8 轮）。
探针值原则：格式合法即可（策略校验先于业务校验），不构造真实业务对象。

输出：control_audit_fixed.jsonl / _outputs/（每指令最终一次执行明细与完整输出）
"""
import json
import os
import re
import subprocess
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import live_gateway_mapping as lg
import control_audit_schema as ca

HERE = Path(__file__).resolve().parent
ROOT = lg.repo_root()
FIXTURE_DIR = ROOT / "artifacts" / "fixparam-fixtures"
FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
PROBE_UUID = "0f4a4609-5d7a-4b32-be39-71be0c73a67e"
PROBE_BASE = "ProbeBase00000000000000000000000"
PROBE_NODE_URL = "https://alidocs.dingtalk.com/i/nodes/a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6"
PROBE_CID = "cidProbe0000000000000000000=="
PROBE_USER = "31083463261219126"
# D 版本 openDingTalkId："D" + 转义 base64（8 字节密文 "Probe123"）
PROBE_ODID = "DUHJvYmUxMjMiE"


def make_file(kind, name):
    p = FIXTURE_DIR / name
    if kind == "json":
        p.write_text('{}')
    elif kind == "jsonarr":
        p.write_text('[]')
    elif kind == "csv":
        p.write_text("a,b\n1,2\n")
    else:
        p.write_text("mock-test\n")
    return str(p)


def flag_value(flag, err, leaf):
    """按旗标语义与报错格式给探针值。"""
    params = (leaf.get("parameters") or {})
    ptype = str((params.get(flag) or {}).get("type", "")).lower()
    if ptype == "boolean":
        return None  # 只挂旗
    f = flag.lower()
    # ---- 报错驱动的精确结构值（优先于通用兜底）----
    if "openDingTalkId 格式" in err:
        return PROBE_ODID
    if f == "items":
        if "openConversationId" in err:
            return '[{"openConversationId":"%s"}]' % PROBE_CID
        return '[{"key":"value"}]'
    if "JSON 解析失败" in err or "JSON parse error" in err:
        if f == "ranges":
            return '["Sheet1!A1:B3"]'
        if f == "values":
            return '[["mock-test"]]'
        if f == "file-infos":
            return '[{"fileName":"mock.txt","fileSize":10}]'
        if "数组" in err or "array" in err.lower() or "[]map" in err:
            return '[{"key":"value"}]'
        return '{"mock":"test"}'
    if "非空 JSON 对象" in err or "content 必须是 JSON 对象" in err:
        return '{"mock":"test"}'
    if f == "group-vo":
        return '{"groupName":"mock-test","defaultClassId":"123","workDayClassList":[{"classId":"123"}]}'
    if f == "word-wrap":
        return "autoWrap"
    if f == "ranges":
        return '["Sheet1!A1:B3"]'
    if f == "values":
        return '[["mock-test"]]'
    if f == "source" and "whiteboard" in str(leaf.get("cli_path", "")):
        cp = str(leaf.get("cli_path", ""))
        wrapper = "+" in cp or cp.split()[-1] == "update"
        nodes = '{"schemaVersion":"1.0","catalogVersion":"dml-v1","nodes":[{"id":"probe-node-1","type":"shape"}]}'
        if wrapper:
            return '{"overwrite":false,"source":%s}' % nodes
        wp = FIXTURE_DIR / "probe-whiteboard.json"
        wp.write_text(nodes)
        return str(wp)
    if f == "view":
        return "page"
    if f == "page-id":
        return "page-1"
    if f == "form-values":
        return '{"mock":"value"}'
    if f == "file-infos":
        return '[{}]'
    if f == "sort-keys":
        return '[{"key":"A","order":"asc"}]'
    if f == "data-queries":
        return '[{"mock":"test"}]'
    if f == "origin-json":
        return '{"mock":"test"}'
    if f == "request" and "JSON" in err:
        return '{"mock":"test"}'
    if "contents[0]" in err or ("sort" in err and "contents" in err):
        return '[{"key":"mock","sort":1,"content":"mock-test","contentType":"markdown","type":1}]'
    if f == "channel":
        return "qoder"
    if f == "as":
        return "user"
    if f == "base-time":
        return "dueTime"
    if f == "type" and "仅支持 role" in err:
        return "role"
    if f == "name" and ".md 结尾" in err:
        return "mock-test.md"
    if f == "name" and ".html" in err:
        return "mock-test.html"
    if "taskUuid" in err:
        return PROBE_UUID
    if "不能相同" in err:
        return "mock-from" if f == "from" else "mock-to"
    if "ParseInt" in err and f in ("start", "end", "groupid", "group-id"):
        return "1767225600000" if f in ("start", "end") else "123"
    m = re.search(r"between (\d+) and (\d+)", err)
    if m:
        return str((int(m.group(1)) + int(m.group(2))) // 2)
    if "应为 YYYY-MM-DD" in err and "HH" not in err:
        return "2026-11-01"
    if "--time 时间格式不正确" in err:
        return "2026-11-01 10:00"
    # 特定结构旗标
    if f in ("members", "member-list") or ("members" in err and "type" in err):
        return '[{"id":"%s","type":"user","userId":"%s"}]' % (PROBE_USER, PROBE_USER)
    if f == "stats":
        return '[{"fieldId":"123","statsType":"COUNT"}]'
    if f == "layout":
        return '{"x":0,"y":0,"w":4,"h":3}'
    if f == "class-vo":
        return '{"sections":[{"startTime":"09:00","endTime":"18:00"}]}'
    if f in ("schedule", "schedulevos"):
        return '[{"userId":"%s","workDate":"2026-11-01","classId":"123","isRest":false}]' % PROBE_USER
    if f == "color":
        return "#E8F2FE"
    if f == "scope" and "chat.*" in err:
        return "chat.message:list"
    if f == "num" or "ParseFloat" in err or "expected number" in err:
        return "8"
    if "UUID 格式" in err:
        return PROBE_UUID
    if f == "type":
        m = re.search(r"必须为 ([A-Z_]+)", err)
        if m:
            return m.group(1)
        m = re.search(r"仅支持 (\w+)", err)
        if m:
            return m.group(1)
    if f == "auth-type":
        return "NO_AUTH"
    if f in ("agent", "agent-type", "client"):
        return "qoder"
    if f == "approve-type" or "REPAIR_CHECK" in err:
        return "REPAIR_CHECK"
    # 布尔/区间整数/特定格式报错
    if "必须是 boolean" in err or "ParseBool" in err:
        return "true"
    m = re.search(r"必须[是在] (\d+)-(\d+) 之间", err)
    if m:
        return str((int(m.group(1)) + int(m.group(2))) // 2)
    if "topicId:commentKey" in err:
        return "123:mock-key"
    if "表情名称" in err:
        return "憨笑"
    if "entity-type" in err:
        return "PERSON"
    if "statsType" in err or "大写" in err:
        return '{"stats":[{"fieldId":"fldMock","statsType":"COUNT"}]}'
    if "chartType" in err:
        return '{"chartType":"bar","stats":[{"fieldId":"fldMock","statsType":"COUNT"}]}'
    if "non-empty JSON object" in err:
        return '{"mock":"test"}'
    if "JSON string array" in err:
        return '["mock-test"]'
    if "JSON 数组" in err or "[]map[string]interface" in err:
        return '[{"key":"value"}]'
    if "必须是 JSON 对象" in err or "must be a JSON object" in err:
        return '{"mock":"test"}'
    if "缺少必填字段 type" in err or "fieldName" in err:
        return '[{"fieldName":"名称","type":"text"}]'
    if "snake_case" in err:
        return "lookup_mock"
    if "setting-scene" in err or ("Notify" in err and "scene" in err):
        return "fastCheck"
    if re.search(r"日期格式错误|date format|extra text", err):
        if "HH:mm:ss" in err:
            return "2026-11-01 10:00:00"
        if "HH:mm" in err:
            return "2026-11-01 10:00"
        return "2026-11-01"
    if "必须为数字" in err:
        return "123"
    if "fieldId" in err and "mapping" in err:
        return '{"123":"mock"}'
    # 枚举值报错：取第一个允许值
    m = re.search(r"允许值：\s*([^\"，,]+)", err)
    if m and f in err:
        return m.group(1).strip().split(",")[0].strip()
    m = re.search(r"must explicitly be one of:\s*([^\"\\]+)", err)
    if m:
        return m.group(1).strip().split(",")[0].strip()
    m = re.search(r"one of[:\s]+([A-Za-z\u4e00-\u9fff][\w, \u4e00-\u9fff]*)", err)
    if m and f in err:
        return m.group(1).strip().split(",")[0].split(" or ")[0].strip()
    if f in ("enabled", "anonymous-submit", "load-last-submit", "reply-notice", "hidden", "required") or f.startswith(("enable-", "is-", "allow-")):
        return "true"
    if "HH:mm:ss" in err or "hh:mm:ss" in err:
        return "2026-11-01 10:00:00"
    if re.search(r"YYYY-MM-DD|yyyy-MM-dd", err) and "HH" not in err:
        return "2026-11-01"
    if any(k in f for k in ("date", "start", "end", "time", "day", "birthday")):
        if "HH:mm:ss" in err:
            return "2026-11-01 10:00:00"
        return "2026-11-01"
    if "uuid" in f or "UUID" in err:
        return PROBE_UUID
    if f.endswith("-ids") or f in ("ids", "category-ids", "shortcut-ids", "sorted-ids", "subject-ids", "record-ids"):
        return "123,456"
    if ptype in ("integer", "number") or re.search(r"integer|整数|must be an int", err):
        return "123"
    if "base-id" in f:
        return PROBE_BASE
    if "node" in f or f in ("url", "doc-url", "link"):
        return PROBE_NODE_URL
    if any(k in f for k in ("conversation", "group", "chat", "open-dingtalk", "cid")):
        return PROBE_CID
    if any(k in f for k in ("user", "member", "staff", "receiver", "sender", "creator", "owner", "to-user", "dept")):
        return PROBE_USER
    if "emotion" in f or "emoji" in f:
        return "憨笑"
    if f == "scope":
        return "all" if "export" in str(leaf.get("cli_path", "")) else "企业"
    if any(k in f for k in ("file", "path", "csv", "output", "out", "folder", "dir", "attachment")):
        if "LOCAL_PATH_UNSAFE" in err or "相对路径" in err:
            return "test_upload.txt"  # 仓库根已有文件（cwd=仓库根）
        if "绝对路径" in err:
            return make_file("txt", "abs-upload.txt")
        if f.endswith("csv") or "csv" in f:
            return make_file("csv", "probe.csv")
        if "json" in f or f in ("contents-file", "config-file"):
            return make_file("json", "probe.json")
        return make_file("txt", "probe-upload.txt")
    if any(k in f for k in ("records", "cells", "contents", "dsl", "json", "config", "class-vo", "schedule", "setting", "sections", "items")):
        if "dsl.stats" in err:
            return '{"stats":[{"fieldId":"fldMock","statType":"count"}]}'
        if "JSON 文件" in err or "打开 JSON" in err:
            return make_file("json", "probe.json")
        if "数组" in err or "array" in err.lower():
            return "[]"
        return "{}"
    if any(k in f for k in ("content", "text", "message", "title", "name", "query", "keyword", "description")):
        return "mock-test"
    if "email" in f or "mail" in f:
        return "mock@example.com"
    return "mock-test"


def set_flag(argv, flag, value):
    """替换已有旗标的值；不存在则追加。boolean 只挂旗。"""
    out = list(argv)
    token = "--%s" % flag
    if token in out:
        i = out.index(token)
        if value is None:
            return out
        if i + 1 < len(out) and not out[i + 1].startswith("--"):
            out[i + 1] = value
        else:
            out.insert(i + 1, value)
        return out
    out.append(token)
    if value is not None:
        out.append(value)
    return out


def drop_flag(argv, flag):
    tok = "--%s" % flag
    if tok not in argv:
        return argv
    i = argv.index(tok)
    end = i + 1
    if end < len(argv) and not argv[end].startswith("--"):
        end += 1
    return argv[:i] + argv[end:]


def fix_argv(argv, err, leaf):
    """按报错修参。返回 (新argv, 说明) 或 (None, 原因)。"""
    mentioned = re.findall(r"--([A-Za-z][\w-]*)", err)
    # ---- 精确报错规则（优先）----
    m = re.search(r"flag --([\w-]+) is required", err)
    if m:
        f = m.group(1)
        return set_flag(argv, f, flag_value(f, err, leaf)), "required %s" % f
    if "缺少必填字段 id" in err and "members" in err:
        return set_flag(argv, "members", flag_value("members", err, leaf)), "members id"
    if "必须通过 --parent-id" in err:
        out = set_flag(argv, "type", "role")
        return set_flag(out, "parent-id", "123"), "role parent-id"
    if "task-id is mutually exclusive" in err:
        return drop_flag(argv, "task-id"), "drop task-id mode"
    if "are mutually exclusive" in err and mentioned:
        keep = mentioned[0]
        out = list(argv)
        for f in mentioned[1:]:
            out = drop_flag(out, f)
        if "--%s" % keep not in out:
            out = set_flag(out, keep, flag_value(keep, err, leaf))
        return out, "en are-exclusive keep %s" % keep
    if "日期格式错误" in err:
        fmt = "2026-11-01 10:00:00" if "HH:mm:ss" in err else "2026-11-01"
        m = re.search(r'parsing time \\?"([^"\\]+)', err)
        if m and m.group(1) in argv:
            return [fmt if a == m.group(1) else a for a in argv], "date literal"
        out = argv
        for f in ("start-date", "end-date", "start", "end", "date", "from", "to", "day"):
            if "--%s" % f in out:
                out = set_flag(out, f, fmt)
        if out != argv:
            return out, "date flags"
    if "无效的审批类型" in err:
        m = re.search(r"无效的审批类型: ([\w-]+)", err)
        if m:
            bad = m.group(1).strip().strip('"\\').strip()
            if any(a == bad or a.startswith(bad + ",") for a in argv):
                return ["REPAIR_CHECK" if (a == bad or a.startswith(bad + ",")) else a for a in argv], "approve type"
        return set_flag(argv, "approve-type", "REPAIR_CHECK"), "approve type flag"
    if "必须为数字" in err or "must be a number" in err:
        for v in re.findall(r'\\?"([\w-]+)\\?"', err):
            if any(a == v or a.startswith(v + ",") for a in argv):
                return ["123" if (a == v or a.startswith(v + ",")) else a for a in argv], "numeric literal"
    if "fastCheck" in err and "field is required" in err:
        if "global" in err:
            return set_flag(argv, "fast-check-corp", None), "fast-check-corp"
        out = set_flag(argv, "user", PROBE_USER)
        return set_flag(out, "onduty-check-type", "NORMAL"), "self fastCheck"
    if "至少提供一项" in err:
        params = leaf.get("parameters") or {}
        for f in params:
            if f in ("mcp-id", "tool-id", "id") or "--%s" % f in argv:
                continue
            if str(params[f].get("type", "")).lower() in ("string", ""):
                return set_flag(argv, f, "mock-test"), "partial update %s" % f
    if "未知渠道" in err:
        return set_flag(argv, "channel", "qoder"), "channel qoder"
    if "应为 UUID 格式" in err:
        for f in mentioned:
            if "resource-id" in f or "uuid" in f:
                return set_flag(argv, f, PROBE_UUID), "uuid %s" % f
        return set_flag(argv, "resource-id", PROBE_UUID), "uuid resource-id"
    if "扫描本地目录失败" in err or "创建本地目录失败" in err or "不是目录" in err:
        d = FIXTURE_DIR / "probe-dir"
        d.mkdir(exist_ok=True)
        for f in ("local-folder", "folder", "dir", "local-dir", "path"):
            if "--%s" % f in argv:
                return set_flag(argv, f, str(d)), "dir fixture cn"
    if "不支持的任务类型" in err:
        m = re.search(r"不支持的任务类型: (\w+)", err)
        if m and m.group(1) in argv:
            return ["export" if a == m.group(1) else a for a in argv], "task type export"
    if "--as only supports user" in err:
        return set_flag(argv, "as", "user"), "as user"
    if "unknown personal event key" in err:
        if argv and not argv[-1].startswith("--"):
            return argv[:-1] + ["user_im_message_receive_at"], "event key"
        return argv + ["user_im_message_receive_at"], "event key"
    if "必须以 .md 结尾" in err:
        return set_flag(argv, "name", "mock-test.md"), "md name"
    if "必须以 .html/.htm 结尾" in err:
        return set_flag(argv, "name", "mock-test.html"), "html name"
    if "taskUuid 数量" in err:
        return set_flag(argv, "id", PROBE_UUID), "task uuid"
    if "不能相同" in err:
        out = set_flag(argv, "from", "mock-from")
        return set_flag(out, "to", "mock-to"), "distinct from/to"
    m = re.search(r'for "--([\w-]+)" flag: strconv.ParseInt', err)
    if m:
        return set_flag(argv, m.group(1), "1767225600000"), "epoch ms"
    m = re.search(r"must all be set; missing \[([^\]]+)\]", err)
    if m:
        out = argv
        for f in m.group(1).split():
            out = set_flag(out, f, flag_value(f, err, leaf))
        return out, "group missing %s" % m.group(1)
    if "仅支持 jpg" in err or ("图片" in err and "--file" in err):
        import base64
        png = FIXTURE_DIR / "probe.png"
        if not png.exists():
            png.write_bytes(base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="))
        return set_flag(argv, "file", str(png)), "png fixture"
    if "unsupported file format" in err and "xlsx" in err:
        import zipfile
        xp = FIXTURE_DIR / "probe.xlsx"
        if not xp.exists():
            with zipfile.ZipFile(xp, "w") as z:
                z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
                z.writestr("xl/workbook.xml", '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheets><sheet name="Sheet1" sheetId="1" r:id="rId1" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/></sheets></workbook>')
                z.writestr("xl/worksheets/sheet1.xml", '<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>mock</t></is></c></row></sheetData></worksheet>')
        for f in ("file", "local-file", "path"):
            if "--%s" % f in argv:
                return set_flag(argv, f, str(xp)), "xlsx fixture"
        return argv + [str(xp)], "xlsx positional"
    if "sort-keys 不能为空" in err:
        return set_flag(argv, "sort-keys", '[{"key":"A","order":"asc"}]'), "sort-keys"
    if "dueTime or customTime" in err:
        return set_flag(argv, "base-time", "dueTime"), "base-time dueTime"
    if "OpenNodes" in err or "schemaVersion" in err:
        if "unknown field" not in err:
            if "+" in str(leaf.get("cli_path", "")) or str(leaf.get("cli_path", "")).split()[-1] == "update":
                wb = '{"overwrite":false,"source":{"schemaVersion":"1.0","catalogVersion":"dml-v1","nodes":[{"id":"probe-node-1","type":"shape"}]}}'
            else:
                wb = '{"schemaVersion":"1.0","catalogVersion":"dml-v1","nodes":[{"id":"probe-node-1","type":"shape"}]}'
            if "无法读取" in err:
                wp = FIXTURE_DIR / "probe-whiteboard.json"
                wp.write_text(wb)
                return set_flag(argv, "source", str(wp)), "whiteboard file"
            # 当前 source 已是可读文件：更新文件内容而不是改回内联 JSON
            if "--source" in argv:
                i = argv.index("--source")
                if i + 1 < len(argv) and argv[i + 1].endswith(".json") and os.path.exists(argv[i + 1]):
                    Path(argv[i + 1]).write_text(wb)
                    return argv, "whiteboard file"
            return set_flag(argv, "source", wb), "whiteboard inline"
    if "不接受 http(s) URL" in err:
        return set_flag(argv, "node", PROBE_BASE), "stable node id"
    if "only accepts chat.*" in err:
        if argv and not argv[-1].startswith("--"):
            return argv[:-1] + ["chat.message:list"], "chat scope positional"
        return set_flag(argv, "scope", "chat.message:list"), "chat scope"
    if "openConversationId" in err and "--items" in err:
        return set_flag(argv, "items", flag_value("items", err, leaf)), "items cid"
    if "content 必须是 JSON 对象" in err:
        return set_flag(argv, "content", '{"mock":"test"}'), "credential content"
    # ---- 第七轮：结构字段补齐 / 旗标组冲突 / 本地依赖 ----
    if "必须提供非空 --page-id" in err:
        out = set_flag(argv, "view", "page")
        return set_flag(out, "page-id", "page-1"), "view page + page-id"
    if "processConfig" in err and "--from-document" in argv:
        target = None
        for a in argv:
            if a.endswith(".json") and os.path.exists(a):
                target = Path(a)
                break
        if target is not None:
            try:
                doc = json.loads(target.read_text())
                if not isinstance(doc, dict):
                    doc = {}
            except ValueError:
                doc = {}
            doc["processConfig"] = {"nodes": [{"nodeId": "probe-node-1", "type": "approver"}]}
            target.write_text(json.dumps(doc, ensure_ascii=False))
            return argv, "doc name field"
    if "必须是有效且非 null 的 JSON" in err and mentioned:
        f = re.sub(r"([A-Z])", r"-\1", mentioned[0]).lower()
        return set_flag(argv, f, '{"mock":"test"}'), "json %s" % f
    if "does not accept --table-id or --view-id" in err:
        out = drop_flag(argv, "table-id")
        return drop_flag(out, "view-id"), "scope all drop table/view"
    if "one of all, table, or view" in err:
        return set_flag(argv, "scope", "all"), "scope all"
    if "递增的正整数 epoch" in err:
        out = set_flag(argv, "start", "1767225600000")
        return set_flag(out, "end", "1767312000000"), "epoch range"
    if "subscribe_id is required unless --all" in err:
        return set_flag(argv, "all", None), "stop --all"
    if "due-date-offset is required" in err:
        return set_flag(argv, "due-date-offset", "0"), "due-date-offset"
    if "were all set" in err:
        m = re.search(r"\[([\w-]+) ([\w-]+)\] were all set", err)
        if m:
            a, b = m.groups()
            drop = "request" if "request" in (a, b) else a
            return drop_flag(argv, drop), "group conflict drop %s" % drop
    if "workDayClassList" in err:
        return set_flag(argv, "group-vo",
                        '{"groupName":"mock-test","workDayClassList":[{"classId":"123"}]}'), "group-vo classes"
    if "contents[0]" in err:
        return set_flag(argv, "contents",
                        '[{"key":"mock","sort":1,"content":"mock-test","contentType":"markdown","type":1}]'), "contents structure"
    if "word-wrap" in err and ("至少" in err or "必须" in err):
        return set_flag(argv, "word-wrap", None), "word-wrap"
    m = re.search(r"JSON 文档必填字段 (\w+) 不能为空", err)
    if m:
        field = m.group(1)
        target = None
        for a in argv:
            if a.endswith(".json") and os.path.exists(a):
                target = Path(a)
                break
        if target is None:
            target = FIXTURE_DIR / "probe-doc.json"
        try:
            doc = json.loads(target.read_text())
            if not isinstance(doc, dict):
                doc = {}
        except ValueError:
            doc = {}
        doc[field] = {"mock": "test"} if field == "schemaContent" else "mock-test"
        target.write_text(json.dumps(doc, ensure_ascii=False))
        return argv, "doc name field"
    m = re.search(r"--([\w-]+)(?:\[0\])? (?:第 \d+ 项)?缺少(?:必填字段)? (\w+)", err)
    if m:
        flag, field = m.groups()
        if field in ("roleId",):
            val = "1"
        elif field in ("sort", "spaceId"):
            val = 1
        elif field in ("startTime", "endTime"):
            val = "2026-11-01 10:00:00"
        else:
            val = "mock"
        cur = None
        tok = "--%s" % flag
        if tok in argv:
            i = argv.index(tok)
            if i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                cur = argv[i + 1]
        try:
            obj = json.loads(cur) if cur else None
        except ValueError:
            obj = None
        if isinstance(obj, list) and obj and isinstance(obj[0], dict):
            obj[0][field] = val
            return set_flag(argv, flag, json.dumps(obj, ensure_ascii=False)), "add %s.%s" % (flag, field)
        if isinstance(obj, dict):
            obj[field] = val
            return set_flag(argv, flag, json.dumps(obj, ensure_ascii=False)), "add %s.%s" % (flag, field)
        if flag == "members":
            return set_flag(argv, flag, '[{"id":"%s","type":"user","%s":"%s"}]' % (PROBE_USER, field, val)), "members %s" % field
        return set_flag(argv, flag, '{"%s":"%s"}' % (field, val)), "json %s" % field
    m = re.search(r"包含未知字段 \\?\"(\w+)", err)
    if m:
        field = m.group(1)
        for f in mentioned:
            tok = "--%s" % f
            if tok in argv:
                i = argv.index(tok)
                if i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                    try:
                        obj = json.loads(argv[i + 1])
                    except ValueError:
                        continue
                    if isinstance(obj, list):
                        for it in obj:
                            if isinstance(it, dict):
                                it.pop(field, None)
                    elif isinstance(obj, dict):
                        obj.pop(field, None)
                    return set_flag(argv, f, json.dumps(obj, ensure_ascii=False)), "drop field %s" % field
    if "白板更新文件" in err:
        wp = FIXTURE_DIR / "probe-whiteboard.json"
        wp.write_text('{"overwrite":false,"source":{"schemaVersion":"1.0","catalogVersion":"dml-v1","nodes":[{"id":"probe-node-1","type":"shape"}]}}')
        return set_flag(argv, "source", str(wp)), "whiteboard file"
    if "schemaContent.items" in err:
        target = None
        for a in argv:
            if a.endswith(".json") and os.path.exists(a):
                target = Path(a)
                break
        if target is None:
            target = FIXTURE_DIR / "probe-doc.json"
        try:
            doc = json.loads(target.read_text())
            if not isinstance(doc, dict):
                doc = {}
        except ValueError:
            doc = {}
        doc["schemaContent"] = {"items": [{"componentName": "TextField", "props": {"id": "mock-1", "label": "mock-test"}}]}
        target.write_text(json.dumps(doc, ensure_ascii=False))
        return argv, "doc name field"
    m = re.search(r"(\w+) 必须是数字", err)
    if m:
        field = m.group(1)
        for f in mentioned:
            tok = "--%s" % f
            if tok in argv:
                i = argv.index(tok)
                if i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                    try:
                        obj = json.loads(argv[i + 1])
                    except ValueError:
                        continue
                    items = obj if isinstance(obj, list) else [obj]
                    hit = False
                    for it in items:
                        if isinstance(it, dict) and field in it:
                            it[field] = 123
                            hit = True
                    if hit:
                        return set_flag(argv, f, json.dumps(obj, ensure_ascii=False)), "int %s" % field
    # 0) 枚举/协议 suggestions：用第一个建议值替换最后一个位置参数
    m = re.search(r'"suggestions"\s*:\s*\[\s*"([^"]+)"', err)
    if m and argv and not argv[-1].startswith("--"):
        return argv[:-1] + [m.group(1)], "suggestion=%s" % m.group(1)
    # 0.1) 布尔替代旗标（--self-check 类）优先于文件参数
    if "--self-check" in err and "--file" in err:
        out = [a for a in argv if a != "--file"]
        if "--file" in argv:
            i = argv.index("--file")
            out = argv[:i] + argv[i + 2:]
        return out + ["--self-check"], "use --self-check"
    # 0.2) 文件已存在：换新输出路径
    if "LOCAL_FILE_EXISTS" in err:
        fresh = "artifacts/fixparam-fixtures/dl-%s.bin" % uuid.uuid4().hex[:8]
        for f in ("output", "out", "output-path", "target"):
            if "--%s" % f in argv:
                return set_flag(argv, f, fresh), "fresh output %s" % fresh
        return argv + ["--output", fresh], "fresh output"
    # 0.3) aitable URL 解析失败：路径必须是 /i/nodes/{baseId}
    if "invalid_aitable_url" in err or "无法解析 AI 表格 URL" in err:
        u = "https://docs.dingtalk.com/i/nodes/" + PROBE_BASE
        for f in ("url", "aitable-url", "link", "share-url"):
            if "--%s" % f in argv:
                return set_flag(argv, f, u), "aitable url"
        return argv + ["--url", u], "aitable url"
    # 0.4) 互斥旗标：保留一个（排除 identity 这类修饰旗标），移除其余并确保保留项有值
    if ("互斥" in err or "只能指定一个" in err or "只能指定其一" in err) and mentioned:
        cands = [f for f in mentioned if f != "identity"] or mentioned
        keep = next((f for f in cands if "--%s" % f in argv), cands[0])
        if "resume-import-id" in cands and "base-id" in cands:
            keep = "base-id"  # 首次导入需 base-id+file，移除 resume
        out = list(argv)
        for f in cands:
            if f != keep:
                out = drop_flag(out, f)
        if "--%s" % keep not in out:
            out = set_flag(out, keep, flag_value(keep, err, leaf))
        return out, "mutually-exclusive keep %s" % keep
    # 0.4b) unknown_flag：移除不存在的旗标
    if "unknown_flag" in err or "flag provided but not defined" in err:
        m = re.search(r"unknown flag: --([\w-]+)|flag provided but not defined: --([\w-]+)|\"name\"\s*:\s*\"--?([\w-]+)\"", err)
        if m:
            bad = m.group(1) or m.group(2) or m.group(3)
            if "--%s" % bad in argv:
                return drop_flag(argv, bad), "drop unknown --%s" % bad
    # 0.4c) entity-type 无 -- 前缀报错
    if "entity-type 必须是" in err:
        return set_flag(argv, "entity-type", "PERSON"), "entity-type"
    # 0.4d) missing_target：补群目标
    if "missing_target" in err:
        for f in ("group", "chat-id", "conversation-id"):
            if "--%s" % f not in argv:
                return set_flag(argv, f, PROBE_CID), "target %s" % f
    # 0.4e) .zip 扩展名要求（相对路径，cwd=仓库根）
    if ".zip 扩展名" in err:
        zp = FIXTURE_DIR / "probe-skill.zip"
        if not zp.exists():
            import zipfile
            with zipfile.ZipFile(zp, "w") as z:
                z.writestr("SKILL.md", "# mock\n")
        for f in mentioned:
            if "--%s" % f in argv:
                return set_flag(argv, f, "artifacts/fixparam-fixtures/probe-skill.zip"), "zip fixture"
    # 0.4f) 相对路径要求
    if "relative path" in err or "已存在且不是目录" in err:
        d = FIXTURE_DIR / "probe-dir"
        d.mkdir(exist_ok=True)
        for f in ("file", "local-folder", "folder", "path", "dir"):
            if "--%s" % f in argv:
                if f == "file":
                    i = argv.index("--file")
                    cur = argv[i + 1] if i + 1 < len(argv) else ""
                    v = "artifacts/fixparam-fixtures/probe-skill.zip" if cur.endswith(".zip") else "./test_upload.txt"
                else:
                    v = "artifacts/fixparam-fixtures/probe-dir"
                return set_flag(argv, f, v), "relative path"
    # 0.4g) 加解密分隔符
    if "||separators" in err or "missing ||" in err:
        for f in ("content", "text", "message", "data"):
            if "--%s" % f in argv:
                return set_flag(argv, f, "mock||mock||mock"), "crypto separators"
    # 0.5) 无 -- 前缀的字段报错（如 dsl.stats）
    if "dsl.stats" in err:
        return set_flag(argv, "dsl", '{"stats":[{"fieldId":"fldMock","statsType":"COUNT"}]}'), "dsl.stats"
    # 0.6) 新格式不需要旧旗标：移除
    m = re.search(r"新格式下不需要 --([\w-]+)", err)
    if m:
        return drop_flag(argv, m.group(1)), "drop legacy --%s" % m.group(1)
    # 0.7) 使用 --a 时必须指定 --b
    m = re.search(r"使用 --[\w-]+ 时必须指定 --([\w-]+)", err)
    if m:
        f = m.group(1)
        return set_flag(argv, f, flag_value(f, err, leaf)), "companion %s" % f
    # 0.8) Cobra 旗标组必填
    m = re.search(r"flags in the group \[([^\]]+)\] is required", err)
    if m:
        out = argv
        for f in m.group(1).split():
            out = set_flag(out, f, flag_value(f, err, leaf))
        return out, "flag group %s" % m.group(1)
    # 0.9) 目录类旗标给了文件
    if "not a directory" in err:
        d = FIXTURE_DIR / "probe-dir"
        d.mkdir(exist_ok=True)
        for f in mentioned:
            if "--%s" % f in argv:
                return set_flag(argv, f, str(d)), "dir fixture"
    # 0.10) JSON 文档绝对路径（不加 @）
    if "JSON 文档的绝对路径" in err:
        jp = make_file("json", "probe-doc.json")
        for f in mentioned:
            if "--%s" % f in argv:
                return set_flag(argv, f, jp), "abs json path"
    # 0.11) missing_required_flag(s)：补齐所有被点名旗标
    if "missing_required_flag" in err and mentioned:
        out = argv
        for f in dict.fromkeys(mentioned):
            out = set_flag(out, f, flag_value(f, err, leaf))
        return out, "all required flags"
    # 0.12) psql 三选一模式
    if "exactly one mode is required" in err:
        return argv + ["-l"], "psql -l"
    # 0.13) 英文互斥报错
    m = re.search(r"--([\w-]+) is mutually exclusive with ([^\n]+)", err)
    if m:
        others = re.findall(r"--([\w-]+)", m.group(2))
        out = list(argv)
        for f in others:
            out = drop_flag(out, f)
        return out, "en mutually-exclusive"
    # 0.14) JSON 文档必填 name：写入 argv 实际引用的 JSON 文件
    if "JSON 文档必填字段 name" in err:
        target = None
        for a in argv:
            if a.endswith(".json") and os.path.exists(a):
                target = Path(a)
                break
        if target is None:
            target = FIXTURE_DIR / "probe-doc.json"
        try:
            doc = json.loads(target.read_text())
            if not isinstance(doc, dict):
                doc = {}
        except ValueError:
            doc = {}
        doc["name"] = "mock-test"
        target.write_text(json.dumps(doc, ensure_ascii=False))
        return argv, "doc name field"
    # 0.15) 分享表单更新参数
    if "分享表单更新参数" in err:
        return set_flag(argv, "form-name", "mock-test"), "form-name"
    # 1) 文件不存在：直接造文件
    m = re.search(r"cannot read file ([^:]+):", err)
    if m:
        p = Path(m.group(1).strip())
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("mock-test\n")
        return argv, "created %s" % p
    m = re.search(r"打开 JSON 文件: open ([^:]+):|open ([^:]+): no such file", err)
    if m:
        bad = (m.group(1) or m.group(2) or "").strip()
        jp = make_file("json", "probe.json")
        if bad and bad in argv:
            return [jp if a == bad else a for a in argv], "json file fixture"
        return argv + [jp], "positional json file"
    # 2) 位置参数
    if re.search(r"accepts \d+ arg|requires at least \d+ arg", err):
        return argv + ["mock-test"], "positional arg"
    # 3) 旗标组/必填/格式错误
    if mentioned:
        if "同时" in err:  # 同时必填：补齐所有被点名旗标
            targets = mentioned
        else:
            present = [f for f in mentioned if "--%s" % f in argv]
            targets = present if present else mentioned[:1]
        out = argv
        notes = []
        for f in dict.fromkeys(targets):
            v = flag_value(f, err, leaf)
            out = set_flag(out, f, v)
            notes.append("%s=%s" % (f, v))
        return out, ",".join(notes)
    # 4) 绝对路径类报错但没点名旗标
    if "必须是绝对路径" in err:
        out = [make_file("txt", "abs-upload.txt") if a == "local-folder-smoke" else a for a in argv]
        return out, "abs path"
    return None, "no fixer matched"


def resolved(result):
    """请求已发出 / 被确认或管控拦下 / 成功 → 参数已通过本地校验。"""
    return (result["reached_gateway"]
            or result["control_bucket"] in ("gated_confirmation", "denied_permission", "timeout", "ok"))


def run_argv(argv, log_path, timeout):
    """执行指定 argv（不用 ca.run_one，它内部会重建参数），返回 (result, 完整输出)。"""
    offset = lg.log_offset(log_path)
    since = datetime.now().astimezone() - timedelta(seconds=2)
    timed_out = False
    try:
        proc = subprocess.run(argv, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=timeout,
                              cwd=str(ROOT))
        exit_code = proc.returncode
        output = (proc.stdout or "") + "\n" + (proc.stderr or "")
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        exit_code = None
        output = (exc.stderr or b"").decode(errors="replace") if isinstance(exc.stderr, bytes) else ""
    window = lg.inspect_window(lg.parse_log_since(log_path, offset, since))
    bucket, code = ca.classify(exit_code, output, timed_out)
    reason = ca.REASON_CODE_RE.search(output)
    return {
        "argv": argv,
        "exit_code": exit_code,
        "control_bucket": bucket,
        "code": code,
        "reason_code": reason.group(1) if reason else "",
        "reached_gateway": window["tools_call"] > 0,
        "gateway_rpcs": window["gateway_rpcs"],
        "endpoints": window["endpoints"],
        "output_preview": output.strip()[-500:],
    }, output


def detect_blocker(err):
    if "command_retired" in err or "已下线" in err:
        return "command_retired"
    if "capability_unavailable" in err:
        return "capability_unavailable"
    if "digital employee stdin" in err or "本地员工绑定" in err:
        return "local_binding_required"
    if "未找到连接器记录" in err:
        return "local_daemon_required"
    if "SQL_SHEET_API_KEY_OPERATION_FAILED" in err or "调用失败或结果未确认" in err:
        return "opaque_collapsed_error"
    if "unknown flag: --wait-timeout" in err:
        return "cli_schema_flag_mismatch"
    if "Live exact-leaf probes" in err or "Exact bounded live probes" in err:
        return "shortcut_self_check"
    if "A2UI syntax" in err:
        return "content_dependency"
    if "msgcrypto" in err or "decrypt failed" in err:
        return "local_crypto_required"
    if "读取输入失败或已取消" in err:
        return "interactive_required"
    if "PERSONAL_EVENT_NOT_FOUND" in err:
        return "local_subscription_required"
    return None


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--max-attempts", type=int, default=8)
    ap.add_argument("--timeout", type=int, default=60)
    ap.add_argument("--out", default=str(HERE / "control_audit_fixed"))
    ap.add_argument("--retry-local", action="store_true",
                    help="断点续跑时把上轮仍本地失败的指令重新纳入本轮")
    args = ap.parse_args()

    dws_bin = lg.default_dws_bin()
    log_path = lg.default_log_path()
    leaves = lg.load_schema_leaves(dws_bin)
    finals = [json.loads(l) for l in open(HERE / "control_audit_schema_cur_final.jsonl")]
    targets = sorted({r["dws_cmd"] for r in finals
                      if r["verdict"] in ("本地校验拦截", "未发请求(待甄别)")})
    if args.limit:
        targets = targets[:args.limit]

    done = {}
    jsonl = args.out + ".jsonl"
    if os.path.exists(jsonl):
        kept = []
        for line in open(jsonl, errors="replace"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if args.retry_local and not r.get("param_fixed"):
                continue  # 上轮未修好的重新跑
            done[r["dws_cmd"]] = r
            kept.append(line)
        if args.retry_local:
            with open(jsonl, "w") as f:
                f.writelines(kept)
    pending = [c for c in targets if c not in done]
    print("目标 %d 条，已完成 %d，本轮 %d" % (len(targets), len(done), len(pending)), flush=True)

    outdir = Path(args.out + "_outputs")
    outdir.mkdir(parents=True, exist_ok=True)
    stats = {"resolved": 0, "still_local": 0}
    with open(jsonl, "a") as f:
        for i, cmd in enumerate(pending, 1):
            leaf = leaves.get(cmd) or {"cli_path": cmd, "parameters": {}}
            argv = lg.build_argv(dws_bin, leaf, assume_yes=False)
            history = []
            note_counts = {}
            result = output = None
            for attempt in range(1, args.max_attempts + 1):
                result, output = run_argv(argv, log_path, args.timeout)
                history.append({"attempt": attempt, "bucket": result["control_bucket"],
                                "gw": result["reached_gateway"],
                                "err": result["output_preview"][-200:]})
                if resolved(result):
                    break
                err = output
                blocker = detect_blocker(err)
                if blocker:
                    history.append({"blocker": blocker})
                    break
                new_argv, note = fix_argv(argv, err, leaf)
                if new_argv is None:
                    history.append({"fix": "FAILED", "note": note})
                    break
                # 文件内容变更类修复允许 argv 不变重试；其余原地踏步即停止
                same_ok = note.startswith(("created", "whiteboard")) or note == "doc name field"
                if new_argv == argv and not same_ok:
                    history.append({"fix": "FAILED", "note": note})
                    break
                note_counts[note] = note_counts.get(note, 0) + 1
                if note_counts[note] >= 3 and note not in ("doc name field", "whiteboard file"):
                    history.append({"blocker": "fix_cycle", "note": note})
                    break
                history.append({"fix": note})
                argv = new_argv
            ok = resolved(result)
            stats["resolved" if ok else "still_local"] += 1
            rec = {"dws_cmd": cmd, "canonical_path": leaf.get("canonical_path") or "",
                   "effect": leaf.get("effect") or "", "confirmation": leaf.get("confirmation") or "",
                   "param_fixed": ok, "blocker": next((h["blocker"] for h in history if "blocker" in h), ""),
                   "attempts": len([h for h in history if "attempt" in h]),
                   "history": history, **result}
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            (outdir / ("%s.txt" % cmd.replace(" ", "_").replace("+", "p"))).write_text(
                "$ %s\n\n%s" % (" ".join(argv), output or ""), errors="replace")
            print("[%3d/%d] %-5s %-36s gw=%s exit=%s %s" %
                  (i, len(pending), "FIXED" if ok else "LOCAL", cmd,
                   "Y" if result["reached_gateway"] else "-", result["exit_code"],
                   result["control_bucket"]), flush=True)
    print("\n修参成功(请求发出或被门槛/管控拦下): %d，仍本地失败: %d" %
          (stats["resolved"], stats["still_local"]))


if __name__ == "__main__":
    main()