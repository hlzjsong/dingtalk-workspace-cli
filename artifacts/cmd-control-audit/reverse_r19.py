#!/usr/bin/env python3
"""Reverse-map server toolNames -> dws CLI commands.

Stage 1: schema interface_ref.rpc_name index (declaration side).
Stage 2: grep rpc string literals in internal/ + pkg/ (implementation side),
         report file:line call sites for unmatched names.
"""
import json, os, re, subprocess, sys
from collections import defaultdict

AUD = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(AUD))  # workspace root

names = [l.strip() for l in open(os.path.join(AUD, 'toolnames_r19.txt')) if l.strip()]

d = json.load(open(os.path.join(AUD, 'schema_all.json')))
rpc_index = defaultdict(list)
for p in d['products']:
    for t in p.get('tools', []):
        ir = t.get('interface_ref') or {}
        rpc = ir.get('rpc_name')
        if rpc:
            rpc_index[rpc].append({
                'cli_path': t.get('cli_path'),
                'product': t.get('product_id'),
                'service': ir.get('product_id'),
                'effect': t.get('effect'),
                'summary': t.get('agent_summary') or t.get('title'),
            })

matched, unmatched = {}, []
for n in names:
    if n in rpc_index:
        matched[n] = rpc_index[n]
    else:
        unmatched.append(n)

print(f"total={len(names)} schema_matched={len(matched)} unmatched={len(unmatched)}")

# Stage 2: bulk grep literals for unmatched names
hits = defaultdict(list)
if unmatched:
    # chunk to keep regex manageable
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
                if re.search(r'["`]' + re.escape(n) + r'["`]', content) or f'"{n}"' in content:
                    rel = os.path.relpath(path, ROOT)
                    hits[n].append((rel, lineno, content.strip()[:160]))

result = {'matched': matched,
          'code_hits': {n: hits[n] for n in unmatched if n in hits},
          'no_trace': [n for n in unmatched if n not in hits]}
json.dump(result, open(os.path.join(AUD, 'reverse_r19_stage1.json'), 'w'),
          ensure_ascii=False, indent=1)
print(f"code_hits={len(result['code_hits'])} no_trace={len(result['no_trace'])}")
print('--- no_trace ---')
for n in result['no_trace']:
    print(n)