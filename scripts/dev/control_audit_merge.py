#!/usr/bin/env python3
"""把修参重跑结果归并进全量管控审计，产出 merged 数据集供 finalize 重判。

- param_fixed=True 的指令：用修参后的执行结果替换原审计记录。
- param_fixed=False 的指令：保留原记录（仍本地失败），附 blocker 标记。
输出 control_audit_schema_merged.jsonl + _outputs/（按 sorted 指令编号）。
"""
import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CUR = HERE / "control_audit_schema_cur"
FIXED = HERE / "control_audit_fixed"
MERGED = HERE / "control_audit_schema_merged"

cur_recs = {}
for line in open(str(CUR) + ".jsonl", errors="replace"):
    r = json.loads(line)
    cur_recs[r["dws_cmd"]] = r
cur_sorted = sorted(cur_recs)
cur_outputs = Path(str(CUR) + "_outputs")
fixed_outputs = Path(str(FIXED) + "_outputs")

fixed_recs = {}
for line in open(str(FIXED) + ".jsonl", errors="replace"):
    r = json.loads(line)
    fixed_recs[r["dws_cmd"]] = r

outdir = Path(str(MERGED) + "_outputs")
outdir.mkdir(parents=True, exist_ok=True)
replaced = kept = 0
with open(str(MERGED) + ".jsonl", "w") as f:
    for i, cmd in enumerate(cur_sorted, 1):
        base = cur_recs[cmd]
        fx = fixed_recs.get(cmd)
        if fx and fx.get("param_fixed"):
            rec = {k: base[k] for k in ("dws_cmd", "canonical_path", "effect", "confirmation")}
            for k in ("argv", "exit_code", "control_bucket", "code", "reason_code",
                      "reached_gateway", "gateway_rpcs", "endpoints", "output_preview"):
                rec[k] = fx.get(k)
            rec["param_fixed"] = True
            src = fixed_outputs / (cmd.replace(" ", "_").replace("+", "p") + ".txt")
            replaced += 1
        else:
            rec = dict(base)
            if fx:
                rec["param_fix_blocker"] = fx.get("blocker") or "local_validation_unfixed"
            src = cur_outputs / ("%04d.txt" % i)
            kept += 1
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        if src.exists():
            shutil.copy2(src, outdir / ("%04d.txt" % i))
print("替换(修参成功): %d，保留(仍本地失败/未修参): %d，合计 %d" % (replaced, kept, len(cur_sorted)))