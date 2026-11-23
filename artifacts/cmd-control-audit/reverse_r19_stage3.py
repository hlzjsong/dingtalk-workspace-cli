#!/usr/bin/env python3
"""Stage 3: attribute shortcut call sites via nearest preceding Command: field;
helpers sites via backward Use + forward CLIPath; print consolidated candidates."""
import json, os, re
from collections import defaultdict

AUD = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(AUD))
stage1 = json.load(open(os.path.join(AUD, 'reverse_r19_stage1.json')))
stage2 = json.load(open(os.path.join(AUD, 'reverse_r19_stage2.json')))

filecache = {}
def lines_of(rel):
    if rel not in filecache:
        filecache[rel] = open(os.path.join(ROOT, rel), encoding='utf-8', errors='replace').read().splitlines()
    return filecache[rel]

def shortcut_attr(rel, lineno):
    ls = lines_of(rel)
    cmd = svc = None
    for i in range(lineno - 1, -1, -1):
        if cmd is None:
            m = re.search(r'^\s*Command:\s*"([^"]+)"', ls[i])
            if m:
                cmd = m.group(1)
        if svc is None:
            m = re.search(r'^\s*Service:\s*"([^"]+)"', ls[i])
            if m:
                svc = m.group(1)
        if cmd and svc:
            break
        # stop if we hit a top-level func unrelated? keep simple
    return f'{svc or "?"} {cmd}' if cmd else None

def helper_attr(rel, lineno):
    ls = lines_of(rel)
    use = None
    for i in range(lineno - 1, max(-1, lineno - 401), -1):
        m = re.search(r'\bUse:\s*"([^"]+)"', ls[i])
        if m:
            use = (i + 1, m.group(1))
            break
    clip = None
    for i in range(lineno, min(len(ls), lineno + 250)):
        m = re.search(r'CLIPath:\s*"([^"]+)"', ls[i])
        if m:
            clip = (i + 1, m.group(1))
            break
    return use, clip

out = {}
for n, hits in stage1['code_hits'].items():
    if n in stage2['resolved']:
        continue
    cands = []
    for rel, lineno, content in hits:
        if '/shortcut/' in rel:
            a = shortcut_attr(rel, lineno)
            cands.append((f'{rel}:{lineno}', 'shortcut', a))
        else:
            use, clip = helper_attr(rel, lineno)
            cands.append((f'{rel}:{lineno}', 'helper', {'use': use, 'clipath': clip}))
    out[n] = cands

json.dump(out, open(os.path.join(AUD, 'reverse_r19_stage3.json'), 'w'), ensure_ascii=False, indent=1)
for n, cands in out.items():
    print('==', n)
    seen = set()
    for site, kind, a in cands:
        key = json.dumps(a, ensure_ascii=False)
        if key in seen:
            continue
        seen.add(key)
        print('   ', site, kind, a)