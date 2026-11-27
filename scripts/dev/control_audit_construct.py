#!/usr/bin/env python3
"""Hand-construct params for the 19 constructable local-validation commands.

Seed argv fixes the known local-validation error (source-derived JSON shapes);
the fp.fix_argv loop fills any remaining required fields. Probe IDs are used —
policy is checked at the gateway before business object validation, so reaching
the gateway is enough to判定管控. Writes get --yes.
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
OUT = DEV / "control_audit_schema_nov25_construct.jsonl"
OUTPUTS = DEV / "control_audit_schema_nov25_construct_outputs"
F = "artifacts/fixparam-fixtures"
B = "ProbeBase00000000000000000000000"

ARGV = {
    "aitable +app-block-create": f'aitable +app-block-create --base-id {B} --page-id page1 --config {{"chartType":"line"}} --layout {{}} --yes',
    "aitable +app-block-update": f'aitable +app-block-update --base-id {B} --page-id page1 --widget-id w1 --name 新块 --yes',
    "aitable +base-bootstrap": 'aitable +base-bootstrap --name 探针项目 --tables [{"name":"任务","fields":[]}] --yes',
    "aitable +base-copy": f'aitable +base-copy --base-id {B} --yes',
    "aitable +chart-create": f'aitable +chart-create --base-id {B} --dashboard-id d1 --config {{"chartType":"line"}} --layout {{}} --yes',
    "aitable +dashboard-update": f'aitable +dashboard-update --base-id {B} --dashboard-id d1 --name 新仪表盘 --yes',
    "aitable +import-file": f'aitable +import-file --base-id {B} --file {F}/import.csv --yes',
    "aitable +record-bulk-patch": f'aitable +record-bulk-patch --base-id {B} --table-id t1 --query 待处理 --patch {{"fldStatus":"完成"}} --yes',
    "aitable +workflow-deploy": f'aitable +workflow-deploy --base-id {B} --dsl {{"version":"workflow-dsl/v1","name":"提醒","nodes":[]}} --yes',
    "calendar +update": 'calendar +update --event event1 --summary 新标题 --yes',
    "dingtalk-tag capability mcp create": f'dingtalk-tag capability mcp create --agent-uuid agent1 --config-file {F}/mcp-config.json --yes',
    "drive +upload": f'drive +upload --file {F}/probe-upload.txt --parent-id folder1 --yes',
    "minutes +replace-batch": 'minutes +replace-batch --id 1 --pair 张三=>张三丰 --yes',
    "oa approval template create": f'oa approval template create --from-document {F}/oa-create.json --yes',
    "oa approval template update": f'oa approval template update --from-document {F}/oa-update.json --yes',
    "whiteboard export": f'whiteboard export --node wb1 --output {F}/outdir --yes',
    "whiteboard export-get": f'whiteboard export-get --job-id job1 --output {F}/outdir --yes',
    "whiteboard render": f'whiteboard render --source {F}/wb-source.json --output {F}/outdir/preview.svg --yes',
    "aicard preview": f'aicard preview --file {F}/aicard.json',
}


def classify(rc, out, timed_out):
    bucket, code = ca.classify(rc, out, timed_out)
    rm = ca.REASON_CODE_RE.search(out or "")
    reason = rm.group(1) if rm else ""
    if bucket == "ok" and "PAT_ORG_POLICY_DENIED" in (out or ""):
        bucket, reason = "denied_permission", reason or "COMMAND_INACTIVE"
    return bucket, code, reason


def main():
    recs = {json.loads(l)["dws_cmd"]: json.loads(l) for l in FINAL.open()}
    OUTPUTS.mkdir(exist_ok=True)
    log_path = lg.default_log_path()
    leaves = lg.load_schema_leaves(lg.default_dws_bin())
    fh = OUT.open("w")
    for i, (cmd, argvstr) in enumerate(ARGV.items(), 1):
        argv = ["./dws"] + argvstr.split()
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
            if "--yes" not in argv and recs[cmd].get("effect") in ("write", "destructive"):
                argv.append("--yes")
            res, out = fp.run_argv(argv, log_path, 90)
        rc = res["exit_code"]
        bucket, code, reason = classify(rc, out, res.get("timed_out"))
        sc = re.search(r'"scope"\s*:\s*"([^"]+)"', out or "")
        rec = dict(recs[cmd])
        rec.update({"argv": argv, "exit_code": rc, "control_bucket": bucket,
                    "code": code, "reason_code": reason, "message": code,
                    "reached_gateway": res["reached_gateway"],
                    "gateway_rpcs": res["gateway_rpcs"], "blocker": blocker,
                    "scope": sc.group(1) if sc else "", "construct_fix": True,
                    "prev_verdict": recs[cmd]["verdict"], "rounds": rounds})
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        fh.flush()
        (OUTPUTS / ("%02d.txt" % i)).write_text("$ %s\n\n%s" % (" ".join(argv), out))
        print("[%2d] %-36s exit=%s gw=%s %s" % (i, cmd, rc, res["reached_gateway"],
              reason or bucket), flush=True)
    fh.close()
    rows = [json.loads(l) for l in OUT.open()]
    print("construct:", len(rows), dict(Counter(x["control_bucket"] for x in rows)))
    print("gw reached:", sum(1 for x in rows if x["reached_gateway"]))


if __name__ == "__main__":
    main()