#!/usr/bin/env python3
"""全量指令网关层触发测试：真实执行 market tool_name 对应的全部 dws 指令。

目标（触发到网关层即可，不要求业务成功）：
1. 把 tool_name → dws 指令映射（复用 test_tool_name_mapping.py 的解析结果）逐条真实执行；
   不分读写，effect=write 的指令同样尝试。
2. 以 ~/.dws/logs/dws.log 的 JSON 日志做权威归因：窗口内出现
   ``jsonrpc_request``（tools/call）即判定该指令的请求已到达 MCP 网关层，
   并提取实际发出的 rpc tool_name（服务端 rpc 名，可能与市场 tool_name 不同名）。
3. 生成指令 ↔ tool_name 对应关系日志：
   - JSONL 明细（每条指令一行，含 tool_names / dws_cmd / bucket / gateway_rpc / exit_code）
   - CSV 映射表（每个 tool_name 一行，含其指令、到达网关的实际 rpc 名与分桶结果）

分桶口径：
- gateway  窗口内出现 tools/call 请求 → 到达网关层（不要求业务成功）
- gated    未发请求，但输出含 confirmation 相关提示（确认门槛在远程调用前拦截）
- local    未发请求（参数校验失败、帮助输出等本地中止）
- timeout  单条执行超时
- unwrapped/unmapped 映射阶段即无对应指令，不执行

安全边界：
- 默认绝不注入 --yes；confirmation=user_required 的写指令会在远程调用前被拦下（gated）。
- 部分 confirmation=not_required 的写指令（如 create_*）会真实打到网关并可能落地数据。
  如需写操作也通过确认门槛，显式传 --assume-yes（副作用自负）；
  如需只跑读指令，传 --reads-only。
- 运行期间请勿并发执行其他 dws 命令，避免污染日志时间窗归因。

用法:
  python3 scripts/dev/live_gateway_mapping.py                       # 全量（后台运行并落盘）
  python3 scripts/dev/live_gateway_mapping.py --all-schema          # 覆盖 schema 全部工具（约 1500 条指令）
  python3 scripts/dev/live_gateway_mapping.py --limit 10            # 调试：只跑前 10 条指令
  python3 scripts/dev/live_gateway_mapping.py --reads-only          # 只跑读指令
  python3 scripts/dev/live_gateway_mapping.py --assume-yes          # 写指令也注入 --yes（危险）

范围说明：
- 默认模式：执行 market tool_name 清单（151 个工具）解析出的 141 条唯一指令。
- --all-schema 模式：执行 dws schema --all 里的全部工具（每工具一条 cli 指令，
  去重后约 1500 条），tool_name 列取 canonical_path。
"""

import argparse
import csv
import json
import os
import re
import shlex
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_tool_name_mapping as tm
import schema_command_smoke as smoke

BUCKET_GATEWAY = "gateway"
BUCKET_GATED = "gated"
BUCKET_LOCAL = "local"
BUCKET_TIMEOUT = "timeout"
BUCKET_UNWRAPPED = "unwrapped"
BUCKET_UNMAPPED = "unmapped"
BUCKET_SKIPPED_UNSAFE = "skipped_unsafe"

# 排除清单中会改变登录态/插件状态/触发升级的命令：默认不执行，避免污染环境。
# 用 --unsafe-exclusions 可强制执行（危险，可能清空登录态）。
UNSAFE_EXCLUSIONS = {
    "auth login", "auth logout", "auth reset", "auth migrate-keychain",
    "auth import", "auth export", "upgrade",
    "plugin remove", "plugin disable", "plugin enable",
    "plugin create", "plugin build", "plugin install",
    "profile switch", "profile use",
}

TS_FORMAT = "%Y-%m-%dT%H:%M:%S"


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def load_exclusion_commands() -> list:
    """解析 internal/cli/schema_command_exclusions.go 的评审排除命令清单。

    AGENTS.md 契约：每个 public runnable Cobra leaf 要么进 Schema、要么在该清单里。
    """
    path = repo_root() / "internal" / "cli" / "schema_command_exclusions.go"
    text = path.read_text(errors="replace")
    cmds = []
    for block in re.findall(r"Commands:\s*\[\]string\{(.*?)\n\s*\}", text, re.S):
        cmds.extend(re.findall(r'"([^"]+)"', block))
    return sorted(set(cmds))


def default_dws_bin() -> str:
    return str(repo_root() / "dws")


def default_log_path() -> str:
    return os.path.join(os.path.expanduser("~"), ".dws", "logs", "dws.log")


def load_schema_leaves(dws_bin: str) -> dict:
    """dws schema --all -f json → {cli_path: leaf}。leaf 保留 effect/confirmation/parameters。"""
    proc = subprocess.run(
        [dws_bin, "schema", "--all", "-f", "json"],
        capture_output=True, text=True, timeout=180,
    )
    if proc.returncode != 0:
        sys.stderr.write("dws schema --all 失败(exit=%d):\n%s\n"
                         % (proc.returncode, (proc.stderr or proc.stdout)[-2000:]))
        sys.exit(2)
    data = json.loads(proc.stdout)
    leaves = {}
    for product in data.get("products", []):
        for leaf in product.get("tools", []):
            cli = leaf.get("cli_path") or ""
            if cli:
                leaves.setdefault(cli, leaf)
    return leaves


def log_offset(log_path: str) -> int:
    """当前日志文件字节大小，作为下次读取的起点。"""
    try:
        return os.path.getsize(log_path)
    except OSError:
        return 0


def parse_log_since(log_path: str, offset: int, since: datetime) -> list:
    """读取 dws.log 中 offset 之后的新行（解析失败的行跳过）。

    若文件被轮转（当前大小 < offset），退化为解析整个文件并按 since 过滤。
    """
    entries = []
    try:
        with open(log_path, "r", errors="replace") as f:
            if os.path.getsize(log_path) >= offset:
                f.seek(offset)
            raw = f.read()
    except OSError:
        return entries
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        ts = entry.get("time", "")
        try:
            when = datetime.fromisoformat(ts)
        except ValueError:
            continue
        if when >= since:
            entries.append(entry)
    return entries


def inspect_window(lines: list) -> dict:
    """从日志窗口提取网关归因信息。"""
    tools_call = 0
    gateway_rpcs = set()
    command_start_tools = set()
    endpoints = set()
    for entry in lines:
        msg = entry.get("msg", "")
        if msg == "jsonrpc_request" and entry.get("method") == "tools/call":
            tools_call += 1
            endpoints.add(entry.get("endpoint", ""))
        if msg == "jsonrpc_request_body":
            tool_name = entry.get("tool_name", "")
            if tool_name:
                gateway_rpcs.add(tool_name)
        if msg == "command_start":
            tool = entry.get("tool", "")
            if tool:
                command_start_tools.add(tool)
    return {
        "tools_call": tools_call,
        "gateway_rpcs": sorted(gateway_rpcs),
        "command_start_tools": sorted(command_start_tools),
        "endpoints": sorted(endpoints),
    }


def build_argv(dws_bin: str, leaf: dict, assume_yes: bool) -> list:
    """按 schema 声明构造参数：required 参数用 mock 值，boolean 只挂旗不传值。"""
    cli_path = str(leaf.get("cli_path", ""))
    canonical = str(leaf.get("canonical_path", ""))
    argv = [dws_bin, *shlex.split(cli_path)]
    params = leaf.get("parameters") or {}
    for flag in sorted(params):
        param = params[flag] or {}
        if flag == "yes":
            continue
        if not param.get("required"):
            continue
        if str(param.get("type", "")).lower() == "boolean":
            argv.append("--%s" % flag)
            continue
        value = smoke.value_for(flag, param, canonical)
        argv.extend(["--%s" % flag, "" if value is None else value])
    if assume_yes:
        argv.append("--yes")
    return argv


def run_one(dws_bin: str, log_path: str, cmd: str, leaf: dict, timeout: int,
            assume_yes: bool) -> dict:
    argv = build_argv(dws_bin, leaf, assume_yes)
    offset = log_offset(log_path)
    since = datetime.now().astimezone() - timedelta(seconds=2)
    try:
        proc = subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=timeout,
        )
        exit_code = proc.returncode
        output = (proc.stderr or "") + "\n" + (proc.stdout or "")
        bucket = None
    except subprocess.TimeoutExpired as exc:
        exit_code = None
        output = (exc.stderr or b"").decode(errors="replace") if isinstance(exc.stderr, bytes) else ""
        bucket = BUCKET_TIMEOUT
    window = inspect_window(parse_log_since(log_path, offset, since))
    if bucket is None:
        if window["tools_call"] > 0:
            bucket = BUCKET_GATEWAY
        elif "confirmation" in output.lower() or "确认" in output or "confirm" in output.lower():
            bucket = BUCKET_GATED
        else:
            bucket = BUCKET_LOCAL
    return {
        "argv": argv,
        "exit_code": exit_code,
        "bucket": bucket,
        "stderr_preview": output.strip()[-300:],
        **window,
    }


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dws", default=None, help="dws 二进制路径（默认仓库根 ./dws）")
    ap.add_argument("--log", default=None, help="dws 日志路径（默认 ~/.dws/logs/dws.log）")
    ap.add_argument("--out", default=None,
                    help="结果文件前缀（默认 <脚本目录>/gateway_live；生成 .jsonl 与 .csv）")
    ap.add_argument("--all-schema", action="store_true",
                    help="不按 market 映射清单，执行 dws schema --all 的全部工具（约 1500 条）")
    ap.add_argument("--include-exclusions", action="store_true",
                    help="并入 schema_command_exclusions.go 的评审排除命令（95 条，裸跑不 mock 参数）")
    ap.add_argument("--exclusions-only", action="store_true",
                    help="只执行评审排除清单里的命令，不跑 schema 工具")
    ap.add_argument("--unsafe-exclusions", action="store_true",
                    help="危险：强制执行会改变登录态/插件状态的排除命令（auth login/logout/reset 等）")
    ap.add_argument("--force", action="store_true",
                    help="忽略 --out JSONL 里已完成的指令，从头重跑")
    ap.add_argument("--limit", type=int, default=0, help="只执行前 N 条唯一指令（0=全量）")
    ap.add_argument("--timeout", type=int, default=90, help="单条指令超时秒数（默认 90）")
    ap.add_argument("--reads-only", action="store_true", help="跳过 effect=write 的指令")
    ap.add_argument("--effect", default=None, choices=["read", "write", "destructive"],
                    help="只执行指定 effect 的指令（read/write/destructive）")
    ap.add_argument("--assume-yes", action="store_true",
                    help="危险：给所有指令注入 --yes，写操作可能真实落地数据")
    args = ap.parse_args()

    dws_bin = args.dws or default_dws_bin()
    if not os.path.exists(dws_bin):
        sys.stderr.write("找不到 dws 二进制: %s（可用 --dws 指定）\n" % dws_bin)
        sys.exit(2)
    log_path = args.log or default_log_path()
    out_prefix = args.out or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                          "gateway_live")

    # ---- 1. 解析映射（默认 market 清单；--all-schema 则覆盖 schema 全部工具）----
    leaves = load_schema_leaves(dws_bin)
    if args.all_schema or args.exclusions_only:
        tool_rows, cmd_tools = [], {}
        if not args.exclusions_only:
            for cli in sorted(leaves):
                leaf = leaves[cli]
                canonical = str(leaf.get("canonical_path") or cli)
                tool_rows.append({"tool": canonical, "cmd": cli, "note": "", "status": ""})
                cmd_tools.setdefault(cli, []).append(canonical)
        if args.include_exclusions or args.exclusions_only:
            for cmd in load_exclusion_commands():
                if cmd not in cmd_tools:
                    tool_rows.append({"tool": cmd, "cmd": cmd,
                                      "note": "schema exclusion（裸跑）", "status": ""})
                    cmd_tools[cmd] = [cmd]
    elif args.include_exclusions:
        names = [l.strip() for l in tm.TOOL_NAMES.splitlines() if l.strip()]
        ordered = list(dict.fromkeys(names))
        tools = tm.load_schema(dws_bin)
        by_rpc, by_name = tm.build_index(tools)
        tool_rows, cmd_tools = [], {}
        for tool in ordered:
            primary, _, note, status = tm.resolve_tool(tool, by_rpc, by_name)
            if not primary or not primary["cli"]:
                tool_rows.append({"tool": tool, "cmd": "", "note": note,
                                  "status": BUCKET_UNMAPPED if status == "unmapped" else BUCKET_UNWRAPPED})
                continue
            cmd = primary["cli"]
            tool_rows.append({"tool": tool, "cmd": cmd, "note": note, "status": ""})
            cmd_tools.setdefault(cmd, []).append(tool)
        for cmd in load_exclusion_commands():
            if cmd not in cmd_tools:
                tool_rows.append({"tool": cmd, "cmd": cmd,
                                  "note": "schema exclusion（裸跑）", "status": ""})
                cmd_tools[cmd] = [cmd]
    else:
        names = [l.strip() for l in tm.TOOL_NAMES.splitlines() if l.strip()]
        ordered = list(dict.fromkeys(names))
        tools = tm.load_schema(dws_bin)
        by_rpc, by_name = tm.build_index(tools)

        # tool_name → 指令；指令 → [tool_names]
        tool_rows, cmd_tools = [], {}
        for tool in ordered:
            primary, _, note, status = tm.resolve_tool(tool, by_rpc, by_name)
            if not primary or not primary["cli"]:
                tool_rows.append({"tool": tool, "cmd": "", "note": note,
                                  "status": BUCKET_UNMAPPED if status == "unmapped" else BUCKET_UNWRAPPED})
                continue
            cmd = primary["cli"]
            tool_rows.append({"tool": tool, "cmd": cmd, "note": note, "status": ""})
            cmd_tools.setdefault(cmd, []).append(tool)

    # ---- 2. 逐条真实执行（串行，保持日志时间窗无重叠）----
    cmds = list(cmd_tools.keys())
    if args.effect:
        cmds = [c for c in cmds
                if (leaves.get(c) or {}).get("effect", "") == args.effect]
        print("--effect=%s 过滤后 %d 条指令" % (args.effect, len(cmds)))
    if args.limit > 0:
        cmds = cmds[:args.limit]

    jsonl_path = out_prefix + ".jsonl"
    # 断点续跑：跳过 JSONL 里已完成的指令（--force 忽略）
    done = set()
    if not args.force and os.path.exists(jsonl_path):
        with open(jsonl_path, errors="replace") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                cmd = rec.get("dws_cmd")
                if cmd:
                    done.add(cmd)
    pending = [c for c in cmds if c not in done]
    if done:
        print("断点续跑：已完成 %d 条，剩余 %d 条" % (len(done), len(pending)))

    summary = {BUCKET_GATEWAY: 0, BUCKET_GATED: 0, BUCKET_LOCAL: 0,
               BUCKET_TIMEOUT: 0, BUCKET_UNWRAPPED: 0, BUCKET_UNMAPPED: 0,
               BUCKET_SKIPPED_UNSAFE: 0}
    cmd_results = {}  # cmd → 执行结果
    for row in tool_rows:  # 未封装/未命中计数
        if row["status"]:
            summary[row["status"]] += 1

    with open(jsonl_path, "a") as f:
        for i, cmd in enumerate(pending, 1):
            leaf = leaves.get(cmd) or {"cli_path": cmd, "canonical_path": "",
                                       "parameters": {}}
            effect = leaf.get("effect") or ""
            confirmation = leaf.get("confirmation") or ""
            if cmd in UNSAFE_EXCLUSIONS and not args.unsafe_exclusions:
                record = {"tool_names": cmd_tools[cmd], "dws_cmd": cmd,
                          "effect": effect, "confirmation": confirmation,
                          "bucket": BUCKET_SKIPPED_UNSAFE, "exit_code": None,
                          "gateway_rpcs": [], "command_start_tools": [],
                          "endpoints": [], "argv": [],
                          "stderr_preview": "会改变登录态/插件状态，默认跳过（--unsafe-exclusions 强制执行）"}
                summary[BUCKET_SKIPPED_UNSAFE] += 1
            elif args.reads_only and effect == "write":
                record = {"tool_names": cmd_tools[cmd], "dws_cmd": cmd,
                          "effect": effect, "confirmation": confirmation,
                          "bucket": "skipped_reads_only", "exit_code": None,
                          "gateway_rpcs": [], "command_start_tools": [],
                          "endpoints": [], "argv": [], "stderr_preview": ""}
            else:
                result = run_one(dws_bin, log_path, cmd, leaf, args.timeout,
                                 args.assume_yes)
                record = {"tool_names": cmd_tools[cmd], "dws_cmd": cmd,
                          "effect": effect, "confirmation": confirmation,
                          **result}
                summary[record["bucket"]] = summary.get(record["bucket"], 0) + 1
            cmd_results[cmd] = record
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
            f.flush()
            sys.stdout.write(
                "[%3d/%d] %-8s %-30s rpc=%-24s exit=%s\n"
                % (i, len(pending), record["bucket"], record["dws_cmd"],
                   ",".join(record["gateway_rpcs"]) or "-", record["exit_code"]))
            sys.stdout.flush()

    # 已完成指令的结果也要计入统计（断点续跑场景）
    if done:
        for cmd in done:
            if cmd not in cmd_results:
                summary["resumed"] = summary.get("resumed", 0) + 1

    # ---- 3. 生成 tool_name ↔ 指令 ↔ 网关 rpc 对应关系 CSV ----
    csv_path = out_prefix + ".csv"
    # 从 JSONL 全量读取（含断点续跑前已完成的记录），再叠加本轮结果
    all_records = {}
    with open(jsonl_path, errors="replace") as f:
        for line in f:
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("dws_cmd"):
                all_records[rec["dws_cmd"]] = rec
    all_records.update(cmd_results)
    with open(csv_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["tool_name", "dws_cmd", "effect", "confirmation", "bucket",
                    "exit_code", "gateway_rpc_names", "note"])
        for row in tool_rows:
            rec = all_records.get(row["cmd"]) or {}
            w.writerow([
                row["tool"], row["cmd"],
                rec.get("effect", ""), rec.get("confirmation", ""),
                rec.get("bucket") or row["status"], rec.get("exit_code"),
                ";".join(rec.get("gateway_rpcs", [])), row["note"],
            ])

    # ---- 4. 汇总 ----
    print("\n===== 汇总 =====")
    if args.all_schema or args.exclusions_only:
        base = "评审排除命令" if args.exclusions_only and not args.all_schema \
            else "schema 全部工具 + 评审排除命令"
        print("范围: %s（%d 条唯一指令，本轮执行 %d 条）"
              % (base, len(cmd_tools), len(cmds)))
    else:
        print("tool_name 总数: %d（映射去重后唯一指令 %d 条，本轮执行 %d 条）"
              % (len(ordered), len(cmd_tools), len(cmds)))
    for bucket, label in [(BUCKET_GATEWAY, "到达网关层"), (BUCKET_GATED, "确认门槛拦截"),
                          (BUCKET_LOCAL, "本地中止"), (BUCKET_TIMEOUT, "超时"),
                          (BUCKET_SKIPPED_UNSAFE, "跳过(高危管理命令)"),
                          (BUCKET_UNWRAPPED, "未封装"), (BUCKET_UNMAPPED, "未命中")]:
        print("  %-14s %d" % (label, summary.get(bucket, 0)))
    print("  %-14s %d" % ("断点续跑跳过", summary.pop("resumed", 0)))
    reached = {rec["dws_cmd"] for rec in cmd_results.values()
               if rec["bucket"] == BUCKET_GATEWAY}
    print("本轮执行指令: %d 条，实际到达网关层: %d" % (len(pending), len(reached)))
    print("结果文件:\n  JSONL: %s\n  CSV:   %s" % (jsonl_path, csv_path))


if __name__ == "__main__":
    main()
