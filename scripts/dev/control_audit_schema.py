#!/usr/bin/env python3
"""schema 全量指令的组织管控审计执行器。

对 dws schema --all 的每个可执行 leaf 构造探针参数并真实执行，
按 run_audit 同款口径分桶（管控拒绝 / 确认门槛 / 本地校验 / 业务错误 / 成功），
用 dws.log 字节偏移窗口归因请求是否到达网关，逐条落盘完整输出。

输出：<prefix>.jsonl / <prefix>_outputs/%04d.txt（按 sorted 指令编号）。
支持断点续跑（已有记录跳过），--force 全量重跑。
"""
import argparse
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import live_gateway_mapping as lg

HERE = Path(__file__).resolve().parent

DENIED_RE = re.compile(
    r"PAT_ORG_POLICY_DENIED|POLICY_DENIED|PERMISSION_DENIED|NO_PERMISSION|"
    r"ACCESS_DENIED|FORBIDDEN|UNAUTHORIZED|无权限|权限不足|未授权|没有权限|权限被|not\s+authorized",
    re.I)
CONFIRM_RE = re.compile(
    r"confirmation_required|需要用户确认|需要确认|re-run with --yes|使用 --yes", re.I)
REASON_CODE_RE = re.compile(r'"reasonCode"\s*:\s*"([^"]+)"')
# 被 shortcut 包装成 internal/code=5 的本地参数校验特征
LOCAL_WRAPPED_RE = re.compile(
    r"flag .{1,80} is required|required flag|unknown flag|unknown command|"
    r"unknown shorthand|accepts \d+ arg|invalid argument|至少需要|必须指定|缺少必填|"
    r"需指定|必须至少指定|至少指定|格式错误|解析失败|只接受|must specify|"
    r"must not be empty|must be one of|LOCAL_PATH_UNSAFE", re.I)


def classify(rc, out, timed_out):
    """返回 (control_bucket, code)。口径与 run_audit 对齐。"""
    if timed_out:
        return "timeout", ""
    s = out or ""
    code = ""
    # 解析 JSON 信封取结构化 error.code / reason
    for m in re.finditer(r'\{[\s\S]*\}', s):
        try:
            obj = json.loads(m.group(0))
        except ValueError:
            continue
        err = obj.get("error") if isinstance(obj, dict) else None
        if isinstance(err, dict):
            code = str(err.get("code") or err.get("reason") or "")
            break
        if isinstance(obj, dict) and obj.get("code"):
            code = str(obj.get("code"))
            break
    if CONFIRM_RE.search(s):
        return "gated_confirmation", code
    if DENIED_RE.search(s):
        return "denied_permission", code
    if rc == 0:
        return "ok", code
    if rc == 3:
        return "local_validation", code
    if LOCAL_WRAPPED_RE.search(s):
        return "local_validation", code
    if rc == 2:
        return "auth_error", code
    if rc == 4:
        return "pat_error", code
    return "api_or_business_error", code


def run_one(dws_bin, log_path, cmd, leaf, timeout, assume_yes=False):
    """执行单条指令并归因。返回 (record, 完整输出)。"""
    argv = lg.build_argv(dws_bin, leaf, assume_yes=assume_yes)
    offset = lg.log_offset(log_path)
    since = datetime.now().astimezone() - timedelta(seconds=2)
    timed_out = False
    try:
        proc = subprocess.run(argv, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=timeout,
                              cwd=str(lg.repo_root()))
        exit_code = proc.returncode
        output = (proc.stdout or "") + "\n" + (proc.stderr or "")
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        exit_code = None
        output = (exc.stderr or b"").decode(errors="replace") if isinstance(exc.stderr, bytes) else ""
    window = lg.inspect_window(lg.parse_log_since(log_path, offset, since))
    bucket, code = classify(exit_code, output, timed_out)
    reason = REASON_CODE_RE.search(output)
    rec = {
        "dws_cmd": cmd,
        "canonical_path": leaf.get("canonical_path") or "",
        "effect": leaf.get("effect") or "",
        "confirmation": leaf.get("confirmation") or "",
        "argv": argv,
        "exit_code": exit_code,
        "control_bucket": bucket,
        "code": code,
        "reason_code": reason.group(1) if reason else "",
        "reached_gateway": window["tools_call"] > 0,
        "gateway_rpcs": window["gateway_rpcs"],
        "endpoints": window["endpoints"],
        "output_preview": output.strip()[-500:],
    }
    return rec, output


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prefix", default=str(HERE / "control_audit_schema"))
    ap.add_argument("--effect", default="", help="只跑 read / write")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--timeout", type=int, default=60)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    dws_bin = lg.default_dws_bin()
    log_path = lg.default_log_path()
    leaves = lg.load_schema_leaves(dws_bin)
    cmds = sorted(leaves)
    if args.effect:
        cmds = [c for c in cmds if (leaves[c].get("effect") or "") == args.effect]
    if args.limit:
        cmds = cmds[:args.limit]

    done = {}
    jsonl = args.prefix + ".jsonl"
    if os.path.exists(jsonl) and not args.force:
        for line in open(jsonl, errors="replace"):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            done[r["dws_cmd"]] = r
    pending = [c for c in cmds if c not in done]
    print("目标 %d 条，已完成 %d，本轮 %d" % (len(cmds), len(done), len(pending)), flush=True)

    outdir = Path(args.prefix + "_outputs")
    outdir.mkdir(parents=True, exist_ok=True)
    mode = "w" if args.force else "a"
    with open(jsonl, mode) as f:
        for i, cmd in enumerate(cmds, 1):
            if cmd in done and not args.force:
                continue
            rec, output = run_one(dws_bin, log_path, cmd, leaves[cmd], args.timeout)
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            (outdir / ("%04d.txt" % i)).write_text(
                "$ %s\n\n%s" % (" ".join(rec["argv"]), output), errors="replace")
            print("[%4d/%d] %-36s gw=%s exit=%s %s" %
                  (i, len(cmds), cmd, "Y" if rec["reached_gateway"] else "-",
                   rec["exit_code"], rec["control_bucket"]), flush=True)


if __name__ == "__main__":
    main()