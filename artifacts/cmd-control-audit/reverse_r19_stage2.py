#!/usr/bin/env python3
"""Stage 2: resolve remaining toolNames via identity declarations + call-site context."""
import json, os, re, subprocess
from collections import defaultdict

AUD = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(AUD))

stage1 = json.load(open(os.path.join(AUD, 'reverse_r19_stage1.json')))
d = json.load(open(os.path.join(AUD, 'schema_all.json')))

# extend index: tool identity name / canonical suffix
name_index = defaultdict(list)
for p in d['products']:
    for t in p.get('tools', []):
        entry = {'cli_path': t.get('cli_path'), 'product': t.get('product_id'),
                 'effect': t.get('effect'), 'summary': t.get('agent_summary') or t.get('title'),
                 'rpc': (t.get('interface_ref') or {}).get('rpc_name')}
        name_index[t.get('name')].append(entry)
        cp = t.get('canonical_path') or ''
        if '.' in cp:
            name_index[cp.split('.', 1)[1]].append(entry)

resolved = {}   # name -> list of entries (source tagged)
remaining = []
for n in stage1['code_hits']:
    if n in name_index:
        resolved[n] = [dict(e, source='schema_identity_name') for e in name_index[n]]
    else:
        remaining.append(n)
# also re-check no_trace against identity names
still_no_trace = []
for n in stage1['no_trace']:
    if n in name_index:
        resolved[n] = [dict(e, source='schema_identity_name') for e in name_index[n]]
    else:
        still_no_trace.append(n)

print(f"identity-name resolved={len(resolved)} remaining_code={len(remaining)} no_trace={len(still_no_trace)}")

# For remaining: grep identity Name: declarations and Tool: fields, plus call-site context
filecache = {}
def lines_of(rel):
    if rel not in filecache:
        filecache[rel] = open(os.path.join(ROOT, rel), encoding='utf-8', errors='replace').read().splitlines()
    return filecache[rel]

def context_candidates(n, hits):
    out = []
    for rel, lineno, content in hits:
        ls = lines_of(rel)
        # scan backward up to 400 lines for CLIPath / Use / Command: declarations
        back = []
        for i in range(lineno - 1, max(-1, lineno - 401), -1):
            l = ls[i]
            m = re.search(r'CLIPath:\s*"([^"]+)"', l)
            if m:
                back.append(('CLIPath', i + 1, m.group(1)))
                break
            m = re.search(r'\bUse:\s*"([^"]+)"', l)
            if m:
                back.append(('Use', i + 1, m.group(1)))
                break
        # scan forward up to 200 lines for CLIPath (declaration after call func)
        fwd = []
        for i in range(lineno, min(len(ls), lineno + 200)):
            m = re.search(r'CLIPath:\s*"([^"]+)"', ls[i])
            if m:
                fwd.append(('CLIPath', i + 1, m.group(1)))
                break
        out.append({'site': f'{rel}:{lineno}', 'back': back, 'fwd': fwd})
    return out

report = {}
for n in remaining:
    report[n] = context_candidates(n, stage1['code_hits'][n])

json.dump({'resolved': resolved, 'remaining': report, 'no_trace': still_no_trace},
          open(os.path.join(AUD, 'reverse_r19_stage2.json'), 'w'), ensure_ascii=False, indent=1)

for n, ctx in report.items():
    print('==', n)
    for c in ctx[:6]:
        print('   ', c['site'], '| back:', c['back'], '| fwd:', c['fwd'])