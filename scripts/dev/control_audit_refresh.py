#!/usr/bin/env python3
"""用 merged_final 中已修好的 argv 对全量指令做当前时点复测（策略快照刷新）。

背景：2026-11-24 审计后组织策略收紧，原放行指令大面积转为拒绝。
本脚本沿用每条记录已验证可发出请求的 argv 原样重跑，落盘新前缀，
不重建参数、不注入 --yes。此前真实落地的 13 条写操作跳过重跑以免累积 mock 对象。
"""
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import live_gateway_mapping as lg
import control_audit_schema as ca

HERE = Path(__file__).resolve().parent
SRC = HERE / "control_audit_schema_merged_final.jsonl"
PREFIX = str(HERE / "control_audit_schema_nov25")


def main():
    recs = [json.loads(l) for l in open(SRC)]
    log_path = lg.default_log_path()
    outdir = Path(PREFIX + "_outputs")
    outdir.mkdir(parents=True, exist_ok=True)
    done = set()
    if os.path.exists(PREFIX + ".jsonl"):
        for line in open(PREFIX + ".jsonl", errors="replace"):
            try:
                done.add(json.loads(line)["dws_cmd"])
            except ValueError:
                pass
    skipped = []
    with open(PREFIX + ".jsonl", "a") as f:
        for i, r in enumerate(recs, 1):
            cmd = r["dws_cmd"]
            if cmd in done:
                continue
            if r["verdict"] == "放行且成功" and r.get("effect") != "read":
                skipped.append(cmd)
                nr = dict(r)
                nr["refresh_note"] = "skipped_write_previously_landed"
                f.write(json.dumps(nr, ensure_ascii=False) + "\n")
                f.flush()
                continue
            argv = ["./dws" if a == "dws" else a for a in (r.get("argv") or ["dws"] + cmd.split())]
            offset = lg.log_offset(log_path)
            since = datetime.now().astimezone() - timedelta(seconds=2)
            timed_out = False
            try:
                p = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True,
                                   text=True, timeout=90, cwd=str(lg.repo_root()))
                rc = p.returncode
                output = (p.stdout or "") + "\n" + (p.stderr or "")
            except subprocess.TimeoutExpired as exc:
                timed_out = True
                rc = None
                output = (exc.stderr or b"").decode(errors="replace") if isinstance(exc.stderr, bytes) else ""
            window = lg.inspect_window(lg.parse_log_since(log_path, offset, since))
            bucket, code = ca.classify(rc, output, timed_out)
            reason = ca.REASON_CODE_RE.search(output)
            nr = {
                "dws_cmd": cmd,
                "canonical_path": r.get("canonical_path", ""),
                "effect": r.get("effect", ""),
                "confirmation": r.get("confirmation", ""),
                "argv": argv,
                "exit_code": rc,
                "control_bucket": bucket,
                "code": code,
                "reason_code": reason.group(1) if reason else "",
                "reached_gateway": window["tools_call"] > 0,
                "gateway_rpcs": window["gateway_rpcs"],
                "endpoints": window["endpoints"],
                "output_preview": output.strip()[-500:],
                "prev_verdict": r["verdict"],
            }
            f.write(json.dumps(nr, ensure_ascii=False) + "\n")
            f.flush()
            (outdir / ("%04d.txt" % i)).write_text(
                "$ %s\n\n%s" % (" ".join(argv), output), errors="replace")
            print("[%4d/%d] %-36s gw=%s exit=%s %s (was %s)" %
                  (i, len(recs), cmd, "Y" if nr["reached_gateway"] else "-",
                   rc, bucket, r["verdict"]), flush=True)
    print("完成。跳过重跑的已落地写操作 %d 条: %s" % (len(skipped), ", ".join(skipped)), flush=True)


if __name__ == "__main__":
    main()