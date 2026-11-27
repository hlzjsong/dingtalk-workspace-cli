#!/usr/bin/env python3
"""Re-test carried-over write commands (11-24 results) at current policy time.

These were skipped in the nov25 refresh to avoid duplicate object creation;
their control status is stale. Re-run with --yes + probe params to get the
current verdict. Same classify/log-window machinery as the other audit passes.
"""
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/dev"))
import control_audit_fixparams as fp
import control_audit_schema as ca
import live_gateway_mapping as lg

DEV = ROOT / "scripts/dev"
FINAL = DEV / "control_audit_schema_nov25_full_final.jsonl"
OUT = DEV / "control_audit_schema_nov25_carryover.jsonl"
OUTPUTS = DEV / "control_audit_schema_nov25_carryover_outputs"


def main():
    recs = [json.loads(l) for l in FINAL.open()]
    targets = [r for r in recs if not r.get("yes_run")
               and r.get("effect") in ("write", "destructive")
               and r["verdict"] in ("放行且成功", "通过策略层(业务报错)")]
    done = set()
    if OUT.exists():
        done = {json.loads(l)["dws_cmd"] for l in OUT.open() if l.strip()}
    OUTPUTS.mkdir(exist_ok=True)
    log_path = lg.default_log_path()
    dws_bin = lg.default_dws_bin()
    leaves = lg.load_schema_leaves(dws_bin)
    fh = OUT.open("a")
    n = 0
    for idx, r in enumerate(targets, 1):
        cmd = r["dws_cmd"]
        if cmd in done:
            continue
        argv = ["./dws" if a == "dws" else a for a in (r.get("argv") or [])]
        if "--yes" not in argv:
            argv.append("--yes")
        leaf = leaves.get(cmd)
        rounds, blocker, res, out = 0, "", None, ""
        res, out = fp.run_argv(argv, log_path, 90)
        while rounds < 8:
            rounds += 1
            if fp.resolved(res):
                break
            blocker = fp.detect_blocker(out) or ""
            if blocker:
                break
            new_argv, _note = fp.fix_argv(argv, out, leaf)
            if not new_argv or list(new_argv) == argv:
                blocker = "local_validation_unfixed"
                break
            argv = list(new_argv)
            if "--yes" not in argv:
                argv.append("--yes")
            res, out = fp.run_argv(argv, log_path, 90)
        rc = res["exit_code"]
        bucket, code = ca.classify(rc, out, res.get("timed_out"))
        rm = ca.REASON_CODE_RE.search(out or "")
        reason = rm.group(1) if rm else ""
        # 批量 shortcut 可能把策略拒绝吞进 errors[] 并 exit=0，纠正假成功
        if bucket == "ok" and "PAT_ORG_POLICY_DENIED" in (out or ""):
            bucket, reason = "denied_permission", reason or "COMMAND_INACTIVE"
        msg, preview = code, (out or "")[:300]
        rec = dict(r)
        rec.update({"argv": argv, "exit_code": rc, "control_bucket": bucket,
                    "code": code, "reason_code": reason, "message": msg,
                    "output_preview": preview, "reached_gateway": res["reached_gateway"],
                    "gateway_rpcs": res["gateway_rpcs"], "blocker": blocker,
                    "yes_run": True, "carryover_recheck": True,
                    "prev_verdict": r["verdict"], "rounds": rounds})
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        fh.flush()
        (OUTPUTS / ("%04d.txt" % idx)).write_text("$ %s\n\n%s" % (" ".join(argv), out))
        n += 1
        print("[%d/%d] %s exit=%s gw=%s %s" % (n, len(targets), cmd, rc,
              res["reached_gateway"], reason or bucket), flush=True)
    fh.close()
    rows = [json.loads(l) for l in OUT.open()]
    print("carryover recheck:", len(rows), dict(Counter(x["control_bucket"] for x in rows)))


if __name__ == "__main__":
    main()