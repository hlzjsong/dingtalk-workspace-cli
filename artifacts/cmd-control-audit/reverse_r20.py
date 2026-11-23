#!/usr/bin/env python3
"""Reverse-map server toolNames (r20 list) -> dws CLI commands.

Stage 1: schema interface_ref.rpc_name index (declaration side).
Stage 2: identity name / canonical suffix index for the rest.
Stage 3: grep rpc string literals in internal/ + pkg/ (implementation side),
         attribute call sites via nearest Command:/Service: (shortcut) or
         backward Use + forward CLIPath (helpers).
"""
import json, os, re, subprocess
from collections import defaultdict

AUD = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(AUD))

names = [l.strip() for l in open(os.path.join(AUD, 'toolnames_r20.txt')) if l.strip()]
d = json.load(open(os.path.join(AUD, 'schema_all_r20.json')))

rpc_index = defaultdict(list)
name_index = defaultdict(list)
for p in d['products']:
    for t in p.get('tools', []):
        ir = t.get('interface_ref') or {}
        entry = {
            'cli_path': t.get('cli_path'),
            'product': t.get('product_id'),
            'service': ir.get('product_id'),
            'effect': t.get('effect'),
            'summary': t.get('agent_summary') or t.get('title'),
            'rpc': ir.get('rpc_name'),
        }
        if ir.get('rpc_name'):
            rpc_index[ir['rpc_name']].append(entry)
        name_index[t.get('name')].append(entry)
        cp = t.get('canonical_path') or ''
        if '.' in cp:
            name_index[cp.split('.', 1)[1]].append(entry)

matched, identity, unmatched = {}, {}, []
for n in names:
    if n in rpc_index:
        matched[n] = [dict(e, source='schema_rpc') for e in rpc_index[n]]
    elif n in name_index:
        identity[n] = [dict(e, source='schema_identity_name') for e in name_index[n]]
    else:
        unmatched.append(n)
print(f"total={len(names)} schema_rpc={len(matched)} identity_name={len(identity)} unmatched={len(unmatched)}")

# Stage 3: bulk grep literals for unmatched names
hits = defaultdict(list)
for i in range(0, len(unmatched), 60):
    chunk = unmatched[i:i+60]
    pat = '|'.join(re.escape(n) for n in chunk)
    r = subprocess.run(['grep', '-rn', '-E', pat,
                        os.path.join(ROOT, 'internal'), os.path.join(ROOT, 'pkg')],
                       capture_output=True, text=True)
    for line in r.stdout.splitlines():
        if '_test.go:' in line:
            continue
        m = re.match(r'^(.*?):(\d+):(.*)$', line)
        if not m:
            continue
        path, lineno, content = m.group(1), int(m.group(2)), m.group(3)
        for n in chunk:
            if re.search(r'["`]' + re.escape(n) + r'["`]', content):
                hits[n].append((os.path.relpath(path, ROOT), lineno, content.strip()[:160]))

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
    return f'{svc or "?"} {cmd}' if cmd else None

def helper_attr(rel, lineno):
    ls = lines_of(rel)
    use = clip = None
    for i in range(lineno - 1, max(-1, lineno - 401), -1):
        m = re.search(r'\bUse:\s*"([^"]+)"', ls[i])
        if m:
            use = (i + 1, m.group(1))
            break
    for i in range(lineno, min(len(ls), lineno + 250)):
        m = re.search(r'CLIPath:\s*"([^"]+)"', ls[i])
        if m:
            clip = (i + 1, m.group(1))
            break
    return {'use': use, 'clipath': clip}

code_attr = {}
for n in unmatched:
    if n not in hits:
        continue
    cands, seen = [], set()
    for rel, lineno, content in hits[n]:
        if '/shortcut/' in rel:
            a = shortcut_attr(rel, lineno)
            kind = 'shortcut'
        else:
            a = helper_attr(rel, lineno)
            kind = 'helper'
        key = json.dumps(a, ensure_ascii=False)
        if key in seen:
            continue
        seen.add(key)
        cands.append({'site': f'{rel}:{lineno}', 'kind': kind, 'attr': a, 'line': content})
    code_attr[n] = cands

no_trace = [n for n in unmatched if n not in hits]
result = {'matched': matched, 'identity': identity, 'code_attr': code_attr, 'no_trace': no_trace}
json.dump(result, open(os.path.join(AUD, 'reverse_r20.json'), 'w'), ensure_ascii=False, indent=1)
print(f"code_attr={len(code_attr)} no_trace={len(no_trace)}")
print('--- no_trace ---')
for n in no_trace:
    print(n)
print('--- code_attr candidates ---')
for n, cands in code_attr.items():
    print('==', n)
    for c in cands[:8]:
        print('   ', c['site'], c['kind'], c['attr'])