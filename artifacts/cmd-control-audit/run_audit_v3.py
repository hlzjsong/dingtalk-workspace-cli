#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第三轮：执行用户 R10 清单（cmds_r10.txt），判定每条是否被管控。

- 清单原样执行（自带 --yes 保留，不额外注入）；stdin 关闭；逐条 90s 超时。
- 跳过非 dws 行（curl 注释行）；psql -c 的 SQL 值补单引号防 shlex 剥双引号。
- 复用 run_audit.classify 分桶；落盘 results_v3.jsonl + outputs_v3/<idx>.txt。
"""
import importlib.util
import json
import os
import shlex
import subprocess
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
DWS = os.path.join(os.path.dirname(os.path.dirname(ROOT)), "dws")
OUTDIR = os.path.join(ROOT, "outputs_v3")
os.makedirs(OUTDIR, exist_ok=True)

spec = importlib.util.spec_from_file_location("ra", os.path.join(ROOT, "run_audit.py"))
ra = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ra)

CMDS = []
for line in open(os.path.join(ROOT, "cmds_r10.txt"), encoding="utf-8"):
    line = line.strip()
    if not line or line.startswith("curl"):
        continue
    if line.startswith("aitable psql") and " -c " in line:
        head, tail = line.split(" -c ", 1)
        line = head + " -c '" + tail + "'"
    CMDS.append(("dws " + line, ""))


def main():
    results_path = os.path.join(ROOT, "results_v3.jsonl")
    seen = set()
    total = 0
    dup = 0
    buckets = {}
    with open(results_path, "w", encoding="utf-8") as rf:
        for idx, (cmd, note) in enumerate(CMDS):
            if cmd in seen:
                dup += 1
                continue
            seen.add(cmd)
            total += 1
            argv = [DWS] + shlex.split(cmd)[1:]
            t0 = time.time()
            timed_out = False
            try:
                p = subprocess.run(
                    argv,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    timeout=90,
                    cwd=os.path.dirname(DWS),
                )
                rc = p.returncode
                out = p.stdout.decode("utf-8", "replace")
            except subprocess.TimeoutExpired as e:
                timed_out = True
                rc = -1
                out = (e.stdout or b"").decode("utf-8", "replace") + "\n[TIMEOUT 90s]"
            dur = round(time.time() - t0, 1)
            bucket, code = ra.classify(rc, out, timed_out)
            buckets[bucket] = buckets.get(bucket, 0) + 1
            with open(os.path.join(OUTDIR, "%03d.txt" % idx), "w", encoding="utf-8") as of:
                of.write(out)
            rec = {
                "idx": idx,
                "cmd": cmd,
                "note": note,
                "incomplete": "..." in cmd,
                "exit": rc,
                "bucket": bucket,
                "code": code,
                "secs": dur,
                "head": out.strip()[:300],
            }
            rf.write(json.dumps(rec, ensure_ascii=False) + "\n")
            rf.flush()
            print("[%03d] %-24s rc=%s %5.1fs %s %s" % (idx, bucket, rc, dur, cmd[:90], ("code=" + code) if code else ""), flush=True)
    print("\n==== SUMMARY ====")
    print("executed=%d dup_skipped=%d" % (total, dup))
    for k in sorted(buckets):
        print("%-24s %d" % (k, buckets[k]))


if __name__ == "__main__":
    main()