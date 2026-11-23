#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批量真实执行用户给定的 dws 指令清单，判定每条是否被管控（确认门禁/权限拒绝/本地校验）。

- 不注入 --yes；清单自带的 --yes 原样保留。
- stdin 关闭（非交互），逐条超时 90s。
- 结果落盘 results.jsonl + outputs/<idx>.txt，末尾打印汇总。
"""
import json
import os
import re
import shlex
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
DWS = os.path.join(os.path.dirname(os.path.dirname(ROOT)), "dws")
TAG = os.environ.get("AUDIT_TAG", "")
OUTDIR = os.path.join(ROOT, "outputs" + TAG)
os.makedirs(OUTDIR, exist_ok=True)

# (command, note)  note: incomplete=参数含截断占位; split=由原行拆分; stripped=去掉行内注释
CMDS = [
    ("dws chat group update-settings --conversation-id cid5ciqoOtl+1RwWHI7b0MEog== --setting-key searchable --status 1", ""),
    ("dws aitable export data --base-id R1zknDm0WR3e9YpECdkKkvpQVBQEx5rG --scope all --export-format excel", ""),
    ("dws chat +chat-search --query DWS", ""),
    ("dws chat +chat-members-list --conversation-id cid5ciqoOtl+1RwWHI7b0MEog== --single-page", ""),
    ("dws chat bot search --query 秦磊", ""),
    ("dws chat +search-msg --group cid5ciqoOtl+1RwWHI7b0MEog== --query DWS", ""),
    ("dws chat group rename --id cid5ciqoOtl+1RwWHI7b0MEog== --name 【忽略】DWS自动巡检测试群", ""),
    ("dws contact user get-self", ""),
    ("dws aitable base search --query DWS", ""),
    ("dws aitable base update --base-id Qnp9zOoBVBZzkMqbTlzMwBqkV1DK0g6l --name 【忽略】DWS自动测试R6临时Base2", ""),
    ("dws aitable template search --query 项目", ""),
    ("dws aitable workflow list --base-id Qnp9zOoBVBZzkMqbTlzMwBqkV1DK0g6l", ""),
    ("dws doc +search --query DWS测试", ""),
    ("dws doc +list --folder R1zknDm0WR3e9YpECdkKeB2PVBQEx5rG", ""),
    ("dws doc block list --node Gl6Pm2Db8D3mpNBdCy4ZZe9vJxLq0Ee4", ""),
    ("dws drive +list --folder R1zknDm0WR3e9YpECdkKeB2PVBQEx5rG", ""),
    ("dws drive +info --node Gl6Pm2Db8D3mpNBdCy4ZZe9vJxLq0Ee4", ""),
    ("dws drive +star-list", ""),
    ("dws drive +star-add --node Gl6Pm2Db8D3mpNBdCy4ZZe9vJxLq0Ee4", ""),
    ("dws drive +inspect --node Gl6Pm2Db8D3mpNBdCy4ZZe9vJxLq0Ee4", ""),
    ("dws drive quota", ""),
    ("dws drive permission list --node Gl6Pm2Db8D3mpNBdCy4ZZe9vJxLq0Ee4", ""),
    ("dws doc template list", ""),
    ("dws oa +list-forms", ""),
    ("dws oa approval list-pending --create-time-from 2026-08-01 --create-time-to 2026-11-16", ""),
    ("dws oa +my-initiated", ""),
    ("dws calendar event list --start 2026-11-09 --end 2026-11-23", ""),
    ("dws calendar event get --id dlJNblUzTGd2d1VCZXZtVVJGWC9wZz09", ""),
    ("dws calendar busy search --start 2026-11-09 --end 2026-11-23 --users 1047680", ""),
    ("dws calendar room list-groups", ""),
    ("dws calendar attendee list --event dWxrdnhSUkIrZE5FU1VKN24welZpdz09", ""),
    ("dws calendar book list", ""),
    ("dws todo +get-my-tasks", ""),
    ("dws todo task get --task-id 58933219661", ""),
    ("dws minutes +list-mine", ""),
    ("dws minutes +list-shared", ""),
    ("dws minutes +detail --id 76327569643533303937333135345f34393339343438385f32 --artifacts basic", ""),
    ("dws minutes +detail --id 76327569643533303937333135345f34393339343438385f32 --artifacts keywords", ""),
    ("dws minutes +detail --ids 76327569643533303937333135345f34393339343438385f32,7632756964353135323031313130303832345f34393339343438385f35 --artifacts basic", ""),
    ("dws minutes +action-items --id 76327569643533303937333135345f34393339343438385f32", ""),
    ("dws minutes audio-memo list", ""),
    ("dws minutes mind-graph status --id 76327569643533303937333135345f34393339343438385f32", ""),
    ("dws report template list", ""),
    ("dws report template get --name 工作日报", ""),
    ("dws report inbox list --start 2026-11-09T00:00:00+08:00 --end 2026-11-16T23:59:59+08:00 --size 10", ""),
    ("dws report outbox list --start 2026-11-09T00:00:00+08:00 --end 2026-11-16T23:59:59+08:00 --size 10", ""),
    ("dws report +report-latest", ""),
    ("dws devdoc article search --query MCP", ""),
    ("dws ding +list", ""),
    ("dws wiki +space-list", ""),
    ("dws sheet range read --node mExel2BLV54XxenNu7XQXAOvWgk9rpMq", ""),
    ("dws whiteboard +query --node o14dA3GK8g5NE7B2IvzjkngwV9ekBD76 --view all", ""),
    ("dws aitable chart widgets-example", ""),
    ("dws aitable dashboard config-example", ""),
    ("dws aitable +chart-widgets-example", ""),
    ("dws aitable +dashboard-config-example", ""),
    ("dws aitable workflow edit-example", ""),
    ("dws attendance adjustment search", ""),
    ("dws attendance class search", ""),
    ("dws attendance group search", ""),
    ("dws attendance approve leave-types", ""),
    ("dws attendance overtime search", ""),
    ("dws attendance +list-leave-types", ""),
    ("dws attendance +search-adjustment-rule", ""),
    ("dws attendance +search-class", ""),
    ("dws attendance +search-overtime-rule", ""),
    ("dws attendance vacation types", ""),
    ("dws calendar event list", ""),
    ("dws calendar event suggest", ""),
    ("dws calendar +agenda", ""),
    ("dws calendar +book-list", ""),
    ("dws calendar +conflicts", ""),
    ("dws calendar +free-slots", ""),
    ("dws calendar +my-free", ""),
    ("dws calendar +next-event", ""),
    ("dws calendar +room-groups", ""),
    ("dws calendar +today", ""),
    ("dws calendar +tomorrow", ""),
    ("dws calendar +week", ""),
    ("dws chat list-all-conversations", ""),
    ("dws chat group list-join-validations", ""),
    ("dws chat message list-favorites", ""),
    ("dws chat group list-all", ""),
    ("dws chat group list-my-groups", ""),
    ("dws chat emotion list", ""),
    ("dws chat message list-focused", ""),
    ("dws chat list-top-conversations", ""),
    ("dws chat category list", ""),
    ("dws chat message list-mentions", ""),
    ("dws chat message search-advanced", ""),
    ("dws chat message list-all", ""),
    ("dws chat bot search", ""),
    ("dws chat +recent-conversations", ""),
    ("dws chat +at-me", ""),
    ("dws chat +chat-list", ""),
    ("dws chat +chat-list-all", ""),
    ("dws chat +chat-list-join-requests", ""),
    ("dws chat +chat-list-mine", ""),
    ("dws chat +conversation-list", ""),
    ("dws chat +messages-list-unread-conversations", ""),
    ("dws chat +my-groups", ""),
    ("dws chat +unread-chats", ""),
    ("dws chat message list-unread-conversations", ""),
    ("dws contact ext-field list", ""),
    ("dws contact +friend-request-list", ""),
    ("dws contact +friend-list", ""),
    ("dws contact +me", ""),
    ("dws contract file-directories", ""),
    ("dws contract project import-template", ""),
    ("dws contract record list", ""),
    ("dws contract record quantity-by-type", ""),
    ("dws contract subject import-template", ""),
    ("dws dev app list", ""),
    ("dws dev mcp service list", ""),
    ("dws devapp +list", ""),
    ("dws dingtalk-tag connect list", ""),
    ("dws doc list", ""),
    ("dws doc search", ""),
    ("dws doc +list", ""),
    ("dws doc +search", ""),
    ("dws doc +template-list", ""),
    ("dws drive star list", ""),
    ("dws drive list", ""),
    ("dws drive list-spaces", ""),
    ("dws drive quota apps", ""),
    ("dws drive recent", ""),
    ("dws drive recycle list", ""),
    ("dws drive +recent", ""),
    ("dws drive +recycle-list", ""),
    ("dws event list", ""),
    ("dws minutes list all", ""),
    ("dws minutes list mine", ""),
    ("dws minutes hot-word list", ""),
    ("dws minutes list shared", ""),
    ("dws minutes tag list", ""),
    ("dws minutes +action-items", ""),
    ("dws minutes +list-all", ""),
    ("dws minutes +transcript", ""),
    ("dws oa approval list-executed", ""),
    ("dws oa approval list-cc", ""),
    ("dws oa approval list-submitted", ""),
    ("dws oa approval list-pending", ""),
    ("dws oa approval list-forms", ""),
    ("dws oa +done-approvals", ""),
    ("dws oa +list-executed", ""),
    ("dws oa +list-submitted", ""),
    ("dws report outbox list", ""),
    ("dws report +outbox-list", ""),
    ("dws todo task list", ""),
    ("dws todo tag list", ""),
    ("dws todo +created-todos", ""),
    ("dws todo +due-today", ""),
    ("dws todo +get-related-tasks", ""),
    ("dws todo +overdue", ""),
    ("dws whiteboard template personal list", ""),
    ("dws whiteboard template public list", ""),
    ("dws wiki space list", ""),
    ("dws aitable export data --base-id R1zkn... --task-id Export-eyJ1...", "incomplete;stripped:→curl"),
    ("dws chat group update-settings --conversation-id cid5ciqoOtl+1RwWHI7b0MEog== --setting-key searchable --status 0", ""),
    ("dws aitable base create --name 【忽略】DWS自动测试R7Base", ""),
    ("dws aitable table create --base-id a9E05... --name 【忽略】R7测试表", "incomplete"),
    ("dws aitable field create --base-id ... --table-id z1kbGkP --name R7测试文本 --type text", "incomplete"),
    ("dws aitable record create --base-id Qnp9zOoBVBZzkMqbTlzMwBqkV1DK0g6l --table-id z1kbGkP --records '[{\"cells\":{\"R7测试文本\":\"R7测试值\"}}]'", "fixed-json"),
    ("dws aitable record query --base-id ... --table-id z1kbGkP", "incomplete"),
    ("dws aitable record update --base-id Qnp9zOoBVBZzkMqbTlzMwBqkV1DK0g6l --table-id z1kbGkP --records '[{\"recordId\":\"MI0rKAkHW5\",\"cells\":{\"R7测试文本\":\"R7更新值\"}}]'", "fixed-json"),
    ("dws aitable record delete --base-id ... --table-id ... --record-ids MI0rKAkHW5 --yes", "incomplete"),
    ("dws aitable view create --base-id ... --table-id ... --view-type Grid --name 【忽略】R7视图", "incomplete"),
    ("dws aitable view delete --base-id ... --table-id ... --view-id MRvsbKx --yes", "incomplete"),
    ("dws aitable dashboard create --base-id a9E05... --name 【忽略】R7看板", "incomplete"),
    ("dws aitable dashboard delete --base-id ... --dashboard-id dashboard-7436... --yes", "incomplete"),
    ("dws aitable import upload --base-id Qnp9zOoBVBZzkMqbTlzMwBqkV1DK0g6l --file-name test_import.csv --file-size 26", "fixed-file-size"),
    ("dws aitable attachment upload --base-id ... --file-name r7test.txt --size 36", "incomplete"),
    ("dws aitable supabase api-key create --base-id Qnp9zOoBVBZzkMqbTlzMwBqkV1DK0g6l --yes", "fixed-base-id"),
    ("dws aitable supabase api-key list --base-id Qnp9zOoBVBZzkMqbTlzMwBqkV1DK0g6l", "fixed-base-id"),
    ("dws aitable supabase api-key revoke --base-id Qnp9zOoBVBZzkMqbTlzMwBqkV1DK0g6l --key-id 00000000-0000-4000-8000-000000000001 --yes", "fixed-key-id"),
    ("dws doc create --title 【忽略】DWS自动测试R7文档 --content ...", "incomplete-content"),
    ("dws doc +doc-append --node Obva... --text 【忽略】R7追加段 --yes", "incomplete"),
    ("dws doc block insert --node Obva... --content 【忽略】R7插入块", "incomplete"),
    ("dws doc block update --node Obva... --block-id mwj2nmxeqmj6eca9ie --content 【忽略】R7块已更新", "incomplete"),
    ("dws doc block delete --node Obva... --block-id mwj2nmxeqmj6eca9ie --yes", "incomplete"),
    ("dws doc comment create --node Obva... --content 【忽略】R7测试评论", "incomplete"),
    ("dws doc comment delete --node ... --comment-key ... --yes", "incomplete;split"),
    ("dws drive +delete --node Obva... --yes", "incomplete;split"),
    ("dws doc media insert --node Gl6Pm2Db8D3mpNBdCy4ZZe9vJxLq0Ee4 --file test_upload.txt --yes", "fixed-node-file"),
    ("dws drive +create-folder --name 【忽略】R7测试文件夹 --yes", ""),
    ("dws drive mkdir --name 【忽略】R7测试文件夹", "fixed-name"),
    ("dws drive +upload --file test_upload.txt --folder R1zknDm0WR3e9YpECdkKeB2PVBQEx5rG --yes", "fixed-folder-file"),
    ("dws doc import --file test_upload.txt --folder R1zknDm0WR3e9YpECdkKeB2PVBQEx5rG --yes", "fixed-folder-file"),
    ("dws drive comment create-v2 --node Y1OQ... --content 【忽略】R7文件评论 --yes", "incomplete"),
    ("dws drive +delete --node Y1OQ... --yes", "incomplete"),
    ("dws drive permission apply --node Gl6Pm... --role READER --users 1033445 --yes", "incomplete"),
    ("dws minutes upload create --file-name r7fake.mp3 --file-size 1024 --yes", ""),
    ("dws minutes +summary --id 763275696435313434... --content 【忽略】R7测试纪要覆盖 --yes", "incomplete"),
    ("dws minutes +update --id 763275696435333039... --title 【忽略】R6测试听记 --yes", "incomplete"),
    ("dws minutes +prepare-asr --words DWSR7测试热词 --yes", "fixed-yes"),
    ("dws minutes hot-word delete --words DWSR7测试热词 --yes", ""),
    ("dws sheet csv-put --node kDnRL... --sheet-id Sheet1 --start-cell A1 --csv ... --yes", "incomplete"),
    ("dws sheet range read --node kDnRL... --range A1:B2", "incomplete"),
    ("dws report entry submit --template-id 1526df... --contents-file report_contents_r7.json --to-user-ids 1047680 --yes", "incomplete"),
    ("dws oa approval tasks --instance-id N_B2RjOZTEGzz1a6sjE-Gg01801791450157", ""),
    ("dws oa approval detail --instance-id N_B2RjOZTEGzz1a6sjE-Gg01801791450157", ""),
    ("dws oa approval records --instance-id N_B2RjOZTEGzz1a6sjE-Gg01801791450157", ""),
    ("dws dev app credentials get --unified-app-id 3be8340d-c4fc-4f04-8cf0-761c6b265acf", ""),
    ("dws event consume user_im_message_receive_at --duration 10s", ""),
    ("dws aitable +advperm-enable --base-id a9E05... --yes", "incomplete"),
    ("dws aitable +role-create --base-id a9E05... --name 【忽略】R7测试角色 --yes", "incomplete"),
    ("dws hrbrain talent-pool list", ""),
]

DENIED_RE = re.compile(
    r"PAT_ORG_POLICY_DENIED|POLICY_DENIED|PERMISSION_DENIED|NO_PERMISSION|ACCESS_DENIED|"
    r"FORBIDDEN|UNAUTHORIZED|无权限|权限不足|未授权|没有权限|权限被|not\s+authorized",
    re.I,
)
CONFIRM_RE = re.compile(r"confirmation_required|需要用户确认|需要确认|re-run with --yes|使用 --yes", re.I)


def classify(rc, out, timed_out):
    if timed_out:
        return "timeout", ""
    code = ""
    env = None
    s = out.strip()
    if s.startswith("{"):
        try:
            env = json.loads(s)
        except Exception:
            env = None
    if isinstance(env, dict):
        err = env.get("error") or {}
        if isinstance(err, dict):
            code = str(err.get("code") or err.get("reason") or "")
        if CONFIRM_RE.search(s):
            return "gated_confirmation", code
        if DENIED_RE.search(s):
            return "denied_permission", code
        if env.get("success") is True and rc == 0:
            return "ok", code
        if rc == 0:
            return "ok", code
        if rc == 3:
            return "local_validation", code
        if rc == 2:
            return "auth_error", code
        if rc == 4:
            return "pat_error", code
        return "api_or_business_error", code
    # 非 JSON 输出
    if CONFIRM_RE.search(s):
        return "gated_confirmation", code
    if DENIED_RE.search(s):
        return "denied_permission", code
    if rc == 0:
        return "ok", code
    if rc == 3:
        return "local_validation", code
    if rc == 2:
        return "auth_error", code
    if rc == 4:
        return "pat_error", code
    return "api_or_business_error", code


def main():
    results_path = os.path.join(ROOT, "results" + TAG + ".jsonl")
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
            bucket, code = classify(rc, out, timed_out)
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