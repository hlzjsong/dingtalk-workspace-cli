#!/usr/bin/env python3
"""control_audit_schema 跑完后的全量重判与最终报告。

从落盘的完整输出重判分桶（修正 rc=5 包装类本地校验误归桶、识别被 shortcut
包装的管控拒绝），按 reached_gateway 交叉验证，输出最终 JSONL/CSV 与汇总。
"""
import collections
import csv
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import control_audit_schema as ca

HERE = os.path.dirname(os.path.abspath(__file__))
PREFIX = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "control_audit_schema")
# 被包装成 rc=1/rc=5 的管控拒绝特征（code 丢失时按策略特征码兜底）
WRAPPED_DENIED_RE = re.compile(
    r"COMMAND_INACTIVE|OPEN_SOURCE_ORG_SCOPE_FORBIDDEN|指令未启用|不在指令允许使用范围")

records = [json.loads(l) for l in open(PREFIX + ".jsonl", errors="replace")]
records.sort(key=lambda r: r["dws_cmd"])  # 输出文件编号按 sorted cmds 对齐（断点续跑会乱序）
# 21:36:11 发生一次 OAuth 登录切换（赤水教育中心 → 胜利测试幼儿园），
# 按逐条输出文件 mtime 归因每条指令实际执行时的组织。
ORG_CUT = datetime.datetime(2026, 11, 24, 21, 36, 11).timestamp()
final = []
for i, rec in enumerate(records, 1):
    out_path = os.path.join(PREFIX + "_outputs", "%04d.txt" % i)
    org = "胜利测试幼儿园" if os.path.getmtime(out_path) >= ORG_CUT else "赤水教育中心"
    output = ""
    if os.path.exists(out_path):
        text = open(out_path, errors="replace").read()
        output = text.split("\n", 2)[-1]  # 去掉 "$ argv" 行
    bucket, code = ca.classify(rec.get("exit_code"), output,
                               rec.get("control_bucket") == "timeout")
    if bucket not in ("denied_permission", "gated_confirmation") and WRAPPED_DENIED_RE.search(output):
        bucket = "denied_permission"
        code = code or "PAT_ORG_POLICY_DENIED(wrapped)"
    # 拒绝误判防护：exit=0 的成功响应不可能被拒；文本命中拒绝词但无结构化
    # 策略码/特征码的（如返回数据里引用了 PAT_ORG_POLICY_DENIED 字样）降级。
    if bucket == "denied_permission":
        structured = (rec.get("exit_code") == 4
                      or WRAPPED_DENIED_RE.search(output)
                      or re.search(r'"code"\s*:\s*"PAT_ORG_POLICY_DENIED"', output))
        if rec.get("exit_code") == 0 or not structured:
            bucket = "ok" if rec.get("exit_code") == 0 else "api_or_business_error"
    gw = bool(rec.get("reached_gateway"))
    # 文本命中的本地校验若实际已发请求，以网关归因为准（避免服务端文案误判）
    if bucket == "local_validation" and gw and rec.get("exit_code") != 3:
        bucket = "api_or_business_error"
    # 最终判定口径
    if bucket == "denied_permission":
        verdict = "被管控拒绝"
    elif bucket == "gated_confirmation":
        verdict = "确认门槛拦截"
    elif bucket == "local_validation":
        verdict = "本地校验拦截"
    elif bucket == "timeout":
        verdict = "超时"
    elif bucket == "ok":
        verdict = "放行且成功" if gw else "本地面放行(未发请求)"
    elif gw:
        verdict = "通过策略层(业务报错)"
    else:
        verdict = "未发请求(待甄别)"
    final.append({**rec, "org": org, "final_bucket": bucket, "final_code": code, "verdict": verdict})

with open(PREFIX + "_final.jsonl", "w") as f:
    for r in final:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
with open(PREFIX + "_final.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["dws_cmd", "canonical_path", "org", "effect", "confirmation", "verdict",
                "final_bucket", "code", "reason_code", "reached_gateway",
                "gateway_rpc_names", "exit_code"])
    for r in final:
        w.writerow([r["dws_cmd"], r.get("canonical_path", ""), r["org"], r.get("effect", ""),
                    r.get("confirmation", ""), r["verdict"], r["final_bucket"],
                    r["final_code"], r.get("reason_code", ""), r.get("reached_gateway"),
                    ";".join(r.get("gateway_rpcs", [])), r.get("exit_code")])

print("===== 最终判定（%d 条）=====" % len(final))
vc = collections.Counter(r["verdict"] for r in final)
for k, v in vc.most_common():
    print("  %-22s %d" % (k, v))

print("\n===== 按执行时组织拆分 =====")
for org in ("赤水教育中心", "胜利测试幼儿园"):
    sub = [r for r in final if r["org"] == org]
    print("[%s] %d 条" % (org, len(sub)))
    for k, v in collections.Counter(r["verdict"] for r in sub).most_common():
        print("  %-22s %d" % (k, v))

print("\n===== 被管控拒绝按产品分布 =====")
denied = [r for r in final if r["verdict"] == "被管控拒绝"]
for k, v in collections.Counter(r["dws_cmd"].split()[0] for r in denied).most_common():
    print("  %-16s %d" % (k, v))

print("\n===== 放行且成功的写操作（真实落地对象，需清理）=====")
okw = [r for r in final if r["verdict"] == "放行且成功" and r.get("effect") in ("write", "destructive")]
for r in okw:
    print("  %-40s rpc=%s" % (r["dws_cmd"], ",".join(r.get("gateway_rpcs", []))))
print("  小计 %d 条" % len(okw))

print("\n===== 未发请求(待甄别) 清单 =====")
unk = [r for r in final if r["verdict"] == "未发请求(待甄别)"]
for r in unk[:40]:
    print("  %-40s exit=%s %s" % (r["dws_cmd"], r.get("exit_code"), r.get("output_preview", "")[:100].replace("\n", " ")))
print("  小计 %d 条" % len(unk))

print("\n===== 本地面放行(未发请求) 清单 =====")
for r in final:
    if r["verdict"] == "本地面放行(未发请求)":
        print("  %s" % r["dws_cmd"])