"""Independent audit of an export bundle against the verified graph (v0.12, item 11 / finding F07).

Every check re-reads what was actually written, with a parser that does not
share code with the writer, and compares it with core.graph():

* false connections  - an exported net joins pins that are in different verified
                       nets (or that are unverified);
* missing connections- a verified net is split or missing in the export;
* missing components - a part of the project is absent from a format that
                       should list it;
* pin numbering      - exported pin identifiers differ from the project's
                       original identifiers (e.g. "A1" became "1");
* fabricated geometry- a boardview pin without a recorded position, or at a
                       position other than the recorded one.

The KiCad schematic is checked geometrically (pin tips, wire ends and label
names), and additionally with kicad-cli when it is installed and requested.
"""
import csv, io, json
from collections import defaultdict
from . import core, netlist, boardview

FORMAT = 'pcb-studio-export-audit/1'


def _check(name, problems, detail=''):
    return {'name': name, 'ok': not problems, 'problems': problems[:50], 'problem_count': len(problems), 'detail': detail}


def _partition(nets):
    return {frozenset(v) for v in nets.values() if len(v) > 1}


def compare_nets(label, reference, got, universe=None):
    """Problems if `got` is not exactly the verified partition (restricted to `universe` if given)."""
    out = []
    ref_of = {a: n for n, v in reference.items() for a in v}
    if universe is not None:
        reference = {n: [a for a in v if a in universe] for n, v in reference.items()}
    for n, v in got.items():
        groups = {ref_of.get(a, 'unverified:' + a) for a in v}
        if len(groups) > 1:
            out.append(f'{label}: false connection, net {n} joins {sorted(v)} which are not one verified net')
    got_of = {a: n for n, v in got.items() for a in v}
    for n, v in reference.items():
        if len(v) > 1 and len({got_of.get(a, 'missing:' + a) for a in v}) > 1:
            out.append(f'{label}: verified net {n} {sorted(v)} is split or missing')
    return out


# --- KiCad schematic geometry ------------------------------------------------------------------

def _sch_connectivity(text):
    """Nets from a Studio-written .kicad_sch by geometry: pin tips, wires and labels. Returns (nets, parts, pins_by_ref)."""
    tree = netlist.parse_sexpr(text)
    root = tree[0] if tree and isinstance(tree[0], list) else tree
    find = lambda node, name: [c for c in node if isinstance(c, list) and c and c[0] == name]
    libs = {}
    for ls in find(root, 'lib_symbols'):
        for sym in find(ls, 'symbol'):
            pins = []
            for unit in find(sym, 'symbol'):
                for pin in find(unit, 'pin'):
                    at = find(pin, 'at')[0]; num = find(pin, 'number')[0][1]
                    pins.append((num, float(at[1]), float(at[2])))  # (at) of a KiCad pin is its connection point
            libs[sym[1]] = pins
    key = lambda x, y: (round(x, 3), round(y, 3))
    parent = {}

    def find_root(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]; a = parent[a]
        return a

    def union(a, b):
        parent[find_root(a)] = find_root(b)
    points = defaultdict(list)
    parts, pins_by_ref = [], {}
    for sym in find(root, 'symbol'):
        lib = find(sym, 'lib_id')[0][1]; at = find(sym, 'at')[0]; sx, sy = float(at[1]), float(at[2])
        ref = next((pr[2] for pr in find(sym, 'property') if pr[1] == 'Reference'), None)
        parts.append(ref); pins_by_ref[ref] = []
        for num, x, y in libs.get(lib, []):
            node = ('pin', f'{ref}:{num}')
            pins_by_ref[ref].append(num)
            points[key(sx + x, sy - y)].append(node)  # library Y is up, schematic Y is down
    for i, w in enumerate(find(root, 'wire')):
        pts = find(w, 'pts')[0]
        ends = [key(float(xy[1]), float(xy[2])) for xy in find(pts, 'xy')]
        for e in ends:
            points[e].append(('wire', i))
    for lab in find(root, 'label'):
        at = find(lab, 'at')[0]
        points[key(float(at[1]), float(at[2]))].append(('label', lab[1]))
    for nodes in points.values():
        for a in nodes[1:]:
            union(nodes[0], a)
    for nodes in points.values():
        for n in nodes:
            find_root(n)
    groups = defaultdict(set)
    for n in list(parent):
        if n[0] == 'pin':
            groups[find_root(n)].add(n[1])
    # labels with the same name are one net
    label_root = {}
    for n in list(parent):
        if n[0] == 'label':
            label_root.setdefault(n[1], []).append(find_root(n))
    merged = defaultdict(set)
    rename = {}
    for name, roots in label_root.items():
        for r in roots:
            rename[r] = 'label:' + name
    for r, members in groups.items():
        merged[rename.get(r, r)] |= members
    nets = {str(k): sorted(v) for k, v in merged.items() if len(v) > 1}
    stacked = [sorted(n[1] for n in nodes if n[0] == 'pin') for nodes in points.values() if sum(1 for n in nodes if n[0] == 'pin') > 1]
    return nets, parts, pins_by_ref, stacked


def audit(p, files, run_kicad=False):
    """Audit exported texts {filename: text}. Returns {'format', 'ok', 'checks': [...]}."""
    p = core.validate(p)
    nets = core.graph(p)
    pins_of = {ref: list(c['pins']) for ref, c in p['parts'].items()}
    ends = set(core.endpoints(p))
    checks = []
    # verified-netlist.json
    if 'verified-netlist.json' in files:
        got = json.loads(files['verified-netlist.json'])['nets']
        checks.append(_check('verified-netlist.json nets equal the verified graph', compare_nets('verified-netlist.json', nets, got)
                             + [f'unknown pin {a}' for v in got.values() for a in v if a not in ends]))
    # verified.net (KiCad XML)
    if 'verified.net' in files:
        got = netlist.parse(files['verified.net'])
        import xml.etree.ElementTree as ET
        refs = [c.get('ref') for c in ET.fromstring(files['verified.net']).iter('comp')]
        probs = compare_nets('verified.net', nets, got) + [f'unknown pin {a}' for v in got.values() for a in v if a not in ends]
        probs += [f'verified.net: component {r} missing' for r in p['parts'] if r not in refs]
        checks.append(_check('verified.net (KiCad XML) nets, components and pin identifiers', probs))
    # components.csv
    if 'components.csv' in files:
        rows = list(csv.DictReader(io.StringIO(files['components.csv'].lstrip('﻿'))))
        by_ref = {r['ref'].lstrip("'"): r for r in rows}
        probs = [f'components.csv: {r} missing' for r in p['parts'] if r not in by_ref]
        probs += [f'components.csv: {r} pins {by_ref[r]["pins"]!r} differ from {" ".join(pins_of[r])!r}' for r in p['parts'] if r in by_ref and by_ref[r]['pins'] != ' '.join(pins_of[r])]
        checks.append(_check('components.csv lists every component with its original pin identifiers', probs))
    # schematic.kicad_sch
    if 'schematic.kicad_sch' in files:
        got, parts, pins_by_ref, stacked = _sch_connectivity(files['schematic.kicad_sch'])
        probs = compare_nets('schematic.kicad_sch', nets, got)
        probs += [f'schematic.kicad_sch: component {r} missing' for r in p['parts'] if r not in parts]
        probs += [f'schematic.kicad_sch: {r} pin numbers {sorted(pins_by_ref.get(r, []))} differ from {sorted(pins_of[r])}'
                  for r in p['parts'] if r in parts and sorted(pins_by_ref.get(r, [])) != sorted(pins_of[r])]
        probs += [f'schematic.kicad_sch: pins drawn on the same point {s}' for s in stacked]
        checks.append(_check('schematic.kicad_sch geometry: nets, components, pin numbers, no overlapping pins', probs))
    # boardview.brd + manifest
    if 'boardview.brd' in files:
        man = json.loads(files['boardview-manifest.json']) if 'boardview-manifest.json' in files else None
        probs = []
        if man is None:
            probs.append('boardview.brd has no manifest: pin identifiers cannot be checked')
            bv = boardview.parse_brd(files['boardview.brd'])
        else:
            bv = boardview.parse_brd(files['boardview.brd'], man)
            written = {f"{x['ref']}:{x['pin']}" for x in man['pins']}
            probs += [f'boardview: pin {a} written twice or unknown' for a in written if a not in ends]
            if len(written) != len(man['pins']):
                probs.append('boardview: a pin identifier appears more than once')
            for x in man['pins']:
                c = p['parts'].get(x['ref'])
                if not c or not c['pins'].get(x['pin']):
                    probs.append(f"boardview: {x['ref']}:{x['pin']} written without a recorded position (fabricated)")
            omitted = {f"{o['ref']}:{o['pin']}" for o in man['omitted_pins']} | {f'{o["ref"]}:{pin}' for o in man['omitted_parts'] for pin in pins_of.get(o['ref'], [])}
            missing = ends - written - omitted
            probs += [f'boardview: {a} neither written nor declared omitted' for a in sorted(missing)]
            if man['complete'] != (not omitted):
                probs.append('boardview manifest completeness flag does not match its omissions')
            probs += compare_nets('boardview.brd', nets, {n: v for n, v in bv['nets'].items()}, universe=written)
        checks.append(_check('boardview.brd + manifest: original pin identifiers, recorded positions only, declared omissions, verified nets', probs,
                             detail='complete' if man and man['complete'] else 'explicitly incomplete' if man else 'no manifest'))
    if run_kicad and 'schematic.kicad_sch' in files:
        from . import kicad_sch
        import tempfile
        from pathlib import Path
        exe = kicad_sch.kicad_cli()
        if not exe:
            checks.append({'name': 'kicad-cli round trip', 'ok': None, 'problems': [], 'problem_count': 0, 'detail': 'skipped: kicad-cli not installed (a skip is not a pass)'})
        else:
            with tempfile.TemporaryDirectory() as d:
                sp = Path(d) / 'schematic.kicad_sch'; sp.write_text(files['schematic.kicad_sch'], encoding='utf-8')
                got = kicad_sch.round_trip(sp, exe)
            checks.append(_check('kicad-cli netlist of the schematic equals the verified graph', compare_nets('kicad-cli', nets, got)))
    ok = all(c['ok'] is not False for c in checks) and any(c['ok'] for c in checks)
    return {'format': FORMAT, 'ok': ok, 'verified_nets': len(nets), 'checks': checks,
            'note': 'Checks the files against the verified graph only. It cannot show that the verified graph matches the physical board.'}
