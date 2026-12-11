"""Project data and conservative electrical graph. No network dependencies."""
import json, re, math, csv, html, os, uuid
from pathlib import Path
from collections import defaultdict
STATES=('inferred','visual','electrical','rejected')
def new_project(name='Untitled'):
    return {'version':1,'name':name,'images':{},'parts':{},'connections':[],'measurements':[],'notes':'','ai_reviews':[]}
def finite(x):
    x=float(x)
    if not math.isfinite(x): raise ValueError('Non-finite number')
    return x

def add_part(p,ref,kind,mark,side,x,y,pins):
    ref=ref.strip().upper(); pins=[str(v).strip() for v in pins]
    if not re.fullmatch(r'[A-Z][A-Z0-9_-]{0,39}',ref) or ref in p['parts']: raise ValueError('Unique reference required, e.g. U1')
    if side not in ('front','back') or not pins or len(pins)>256 or len(set(pins))!=len(pins) or any(not v or ':' in v for v in pins): raise ValueError('Invalid side or pins')
    x,y=finite(x),finite(y)
    if not 0<=x<=1 or not 0<=y<=1: raise ValueError('Coordinates outside image')
    p['parts'][ref]={'kind':kind,'mark':mark,'side':side,'x':x,'y':y,'pins':{v:None for v in pins}}
    return ref

def endpoints(p): return [f'{ref}:{pin}' for ref,c in p['parts'].items() for pin in c['pins']]
def add_connection(p,a,b,state,evidence):
    if a==b or a not in endpoints(p) or b not in endpoints(p) or state not in STATES: raise ValueError('Invalid connection')
    if not evidence.strip(): raise ValueError('Record evidence or reason')
    if any({e['a'],e['b']}=={a,b} for e in p['connections']): raise ValueError('Connection already exists; remove or edit it first')
    p['connections'].append({'a':a,'b':b,'state':state,'evidence':evidence})
def add_measurement(p,a,b,mode,value,unit,conditions):
    if a not in endpoints(p) or b not in endpoints(p) or a==b or not conditions.strip(): raise ValueError('Two distinct endpoints and conditions required')
    p['measurements'].append(dict(a=a,b=b,mode=mode,value=finite(value),unit=unit,conditions=conditions))
def graph(p):
    parent={a:a for a in endpoints(p)}
    def root(a):
        while parent[a]!=a: parent[a]=parent[parent[a]]; a=parent[a]
        return a
    for e in p['connections']:
        if e['state']=='electrical': parent[root(e['a'])]=root(e['b'])
    conflicts=[e for e in p['connections'] if e['state']=='rejected' and root(e['a'])==root(e['b'])]
    if conflicts: raise ValueError('Conflicting rejected connection inside verified net: '+str(conflicts[0]))
    groups=defaultdict(list)
    for a in parent: groups[root(a)].append(a)
    return {f'N{i:03}':sorted(v) for i,v in enumerate(sorted([v for v in groups.values() if len(v)>1],key=lambda v:sorted(v)),1)}
def validate(p):
    if p.get('version')!=1: raise ValueError('Unsupported project version')
    q=new_project(str(p['name']))
    for ref,c in p['parts'].items():
        add_part(q,ref,c['kind'],c['mark'],c['side'],c['x'],c['y'],list(c['pins']))
        for pin,pos in c['pins'].items():
            if pos is not None:
                if len(pos)!=2 or any(not 0<=finite(v)<=1 for v in pos): raise ValueError('Invalid pin position')
                q['parts'][ref]['pins'][pin]=pos
    for e in p['connections']: add_connection(q,**e)
    for m in p['measurements']: add_measurement(q,**m)
    for key in ('images','notes','ai_reviews'): q[key]=p.get(key,q[key])
    for side,path in q['images'].items():
        if side not in ('front','back') or Path(path).name!=path: raise ValueError('Unsafe project image path')
    return q

def save(p,folder):
    folder=Path(folder); folder.mkdir(parents=True,exist_ok=True); tmp=folder/'project.tmp'; tmp.write_text(json.dumps(validate(p),indent=2,ensure_ascii=False),encoding='utf-8'); os.replace(tmp,folder/'project.json')
def load(folder): return validate(json.loads((Path(folder)/'project.json').read_text(encoding='utf-8')))
def export(p,folder):
    folder=Path(folder); folder.mkdir(parents=True,exist_ok=True); nets=graph(p); lookup={a:n for n,v in nets.items() for a in v}
    (folder/'verified-netlist.json').write_text(json.dumps({'nets':nets,'unconnected_or_unresolved':[a for a in endpoints(p) if a not in lookup]},indent=2),encoding='utf-8')
    for name,heads,rows in [('components.csv',['ref','kind','mark','side','x','y','pins'],[[r,c['kind'],c['mark'],c['side'],c['x'],c['y'],' '.join(c['pins'])] for r,c in p['parts'].items()]),('connections.csv',['a','b','state','evidence'],[[e[k] for k in ['a','b','state','evidence']] for e in p['connections']]),('measurements.csv',['a','b','mode','value','unit','conditions'],[[m[k] for k in ['a','b','mode','value','unit','conditions']] for m in p['measurements']])]:
        with (folder/name).open('w',encoding='utf-8-sig',newline='') as f:
            w=csv.writer(f);w.writerow(heads);w.writerows([["'"+x if isinstance(x,str) and x.startswith(('=','+','-','@','\t','\r')) else x for x in row] for row in rows])
    # A readable net-labelled drawing; generic boxes do not assert component pin functions.
    esc=lambda x:html.escape(str(x)); y=70; body=[]
    for r,c in p['parts'].items():
        h=max(70,32+22*len(c['pins'])); body.append(f'<rect x="30" y="{y}" width="220" height="{h}" rx="5" fill="#e9f2ed" stroke="#24664c"/><text x="42" y="{y+19}" font-weight="bold">{esc(r)} — {esc(c["mark"] or c["kind"])}</text>')
        for i,pin in enumerate(c['pins']):
            py=y+37+22*i; a=f'{r}:{pin}'; n=lookup.get(a); body.append(f'<text x="50" y="{py+4}">Pin {esc(pin)}</text><path d="M250 {py} H290" stroke="{("#24664c" if n else "#b47c24")}"/><text x="300" y="{py+4}">{esc(n or "UNRESOLVED")}</text>')
        y+=h+25
    (folder/'schematic.svg').write_text(f'<svg xmlns="http://www.w3.org/2000/svg" width="760" height="{y+30}" viewBox="0 0 760 {y+30}"><rect width="760" height="100%" fill="white"/><g font-family="sans-serif" font-size="13" fill="#182c25"><text x="30" y="25" font-size="18" font-weight="bold">{esc(p["name"])}</text><text x="30" y="45">Verified net labels only — generic pin blocks; not manufacturing-ready.</text>{"".join(body)}</g></svg>',encoding='utf-8')
    # KiCad XML netlist exchange (not a native editable schematic).
    import xml.etree.ElementTree as ET
    root=ET.Element('export',version='D'); comps=ET.SubElement(root,'components')
    for r,c in p['parts'].items(): ET.SubElement(ET.SubElement(comps,'comp',ref=r),'value').text=c['mark'] or c['kind']
    ns=ET.SubElement(root,'nets')
    for i,(n,ls) in enumerate(nets.items(),1):
        el=ET.SubElement(ns,'net',code=str(i),name=n)
        for a in ls: r,pin=a.split(':',1);ET.SubElement(el,'node',ref=r,pin=pin)
    ET.ElementTree(root).write(folder/'verified.net',encoding='utf-8',xml_declaration=True)
    (folder/'project-snapshot.json').write_text(json.dumps(p,indent=2,ensure_ascii=False),encoding='utf-8')
    return nets
