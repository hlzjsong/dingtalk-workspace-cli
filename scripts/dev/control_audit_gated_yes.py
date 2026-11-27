#!/usr/bin/env python3
"""对当前时点（nov25）仍停在确认门槛的指令加 --yes 补跑，测真实组织管控状态。

用户已明确授权加 --yes：请求会真实发出，若权限点仍放行则写操作真实落地。
沿用 nov25_final 中确认门槛拦截记录的 argv，追加 --yes；若过后本地校验失败，
复用 control_audit_fixparams 的报错驱动修参循环（最多 8 轮）直到请求发出。
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import live_gateway_mapping as lg
import control_audit_fixparams as fp

HERE = Path(__file__).resolve().parent
SRC = HERE / "control_audit_schema_nov25_final.jsonl"
PREFIX = str(HERE / "control_audit_schema_nov25_yes")


def main():
    recs = [json.loads(l) for l in open(SRC)]
    gated = [r for r in recs if r["verdict"] == "确认门槛拦截"]
    leaves = lg.load_schema_leaves(lg.default_dws_bin())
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
    print("确认门槛 %d 条，已完成 %d" % (len(gated), len(done)), flush=True)
    with open(PREFIX + ".jsonl", "a") as f:
        for i, r in enumerate(gated, 1):
            cmd = r["dws_cmd"]
            if cmd in done:
                continue
            leaf = leaves.get(cmd, {})
            argv = ["./dws" if a == "dws" else a for a in (r.get("argv") or ["dws"] + cmd.split())]
            if "--yes" not in argv:
                argv.append("--yes")
            blocker = ""
            rounds = 0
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
            nr = dict(res)
            nr.update({
                "dws_cmd": cmd,
                "canonical_path": r.get("canonical_path", ""),
                "effect": r.get("effect", ""),
                "confirmation": r.get("confirmation", ""),
                "rounds": rounds,
                "blocker": blocker,
                "prev_verdict": r["verdict"],
            })
            f.write(json.dumps(nr, ensure_ascii=False) + "\n")
            f.flush()
            (outdir / ("%04d.txt" % i)).write_text(
                "$ %s\n\n%s" % (" ".join(argv), out), errors="replace")
            print("[%3d/%d] %-36s gw=%s exit=%s %s %s" %
                  (i, len(gated), cmd, "Y" if nr["reached_gateway"] else "-",
                   nr["exit_code"], nr["control_bucket"], blocker), flush=True)
    print("完成", flush=True)


if __name__ == "__main__":
    main()