#!/usr/bin/env python3
"""Fix params for residual local-validation / pending commands and re-verify.

Targets the 35 本地校验拦截 + 12 未发请求(待甄别) records. Runs the error-driven
param-fix loop (fp.fix_argv) to push each request past local validation to the
gateway, then classifies current org-control status. Writes get --yes so the
confirmation gate does not mask the policy verdict.
"""
import json
import re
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
OUT = DEV / "control_audit_schema_nov25_residual.jsonl"
OUTPUTS = DEV / "control_audit_schema_nov25_residual_outputs"


def classify(rc, out, timed_out):
    bucket, code = ca.classify(rc, out, timed_out)
    rm = ca.REASON_CODE_RE.search(out or "")
    reason = rm.group(1) if rm else ""
    if bucket == "ok" and "PAT_ORG_POLICY_DENIED" in (out or ""):
        bucket, reason = "denied_permission", reason or "COMMAND_INACTIVE"
    return bucket, code, reason


def main():
    recs = [json.loads(l) for l in FINAL.open()]
    targets = [r for r in recs if r["verdict"] in ("本地校验拦截", "未发请求(待甄别)")]
    done = set()
    if OUT.exists():
        done = {json.loads(l)["dws_cmd"] for l in OUT.open() if l.strip()}
    OUTPUTS.mkdir(exist_ok=True)
    log_path = lg.default_log_path()
    leaves = lg.load_schema_leaves(lg.default_dws_bin())
    fh = OUT.open("a")
    n = 0
    for idx, r in enumerate(targets, 1):
        cmd = r["dws_cmd"]
        if cmd in done:
            continue
        argv = ["./dws" if a == "dws" else a for a in (r.get("argv") or [])]
        if r.get("effect") in ("write", "destructive") and "--yes" not in argv:
            argv.append("--yes")
        leaf = leaves.get(cmd)
        rounds, blocker = 0, ""
        res, out = fp.run_argv(argv, log_path, 90)
        while rounds < 12:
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
            if r.get("effect") in ("write", "destructive") and "--yes" not in argv:
                argv.append("--yes")
            res, out = fp.run_argv(argv, log_path, 90)
        rc = res["exit_code"]
        bucket, code, reason = classify(rc, out, res.get("timed_out"))
        sc = re.search(r'"scope"\s*:\s*"([^"]+)"', out or "")
        rec = dict(r)
        rec.update({"argv": argv, "exit_code": rc, "control_bucket": bucket,
                    "code": code, "reason_code": reason, "message": code,
                    "reached_gateway": res["reached_gateway"],
                    "gateway_rpcs": res["gateway_rpcs"], "blocker": blocker,
                    "scope": sc.group(1) if sc else r.get("scope", ""),
                    "residual_fix": True, "prev_verdict": r["verdict"], "rounds": rounds})
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        fh.flush()
        (OUTPUTS / ("%04d.txt" % idx)).write_text("$ %s\n\n%s" % (" ".join(argv), out))
        n += 1
        print("[%d/%d] %s exit=%s gw=%s %s" % (n, len(targets), cmd, rc,
              res["reached_gateway"], reason or bucket), flush=True)
    fh.close()
    rows = [json.loads(l) for l in OUT.open()]
    print("residual fix:", len(rows), dict(Counter(x["control_bucket"] for x in rows)))


if __name__ == "__main__":
    main()