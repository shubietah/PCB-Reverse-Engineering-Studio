"""Independent CAD netlist import and comparison against the reconstructed (verified) graph.

Supports KiCad netlists: the s-expression format written by KiCad (.net) and
the XML "export version D" format (also written by Studio's verified.net).
Parsing is bounded (size, depth, token count) and never evaluates content.
"""
import itertools, re
import xml.etree.ElementTree as ET
from collections import defaultdict

MAX_BYTES = 50 * 1024 * 1024
MAX_DEPTH = 64


def _tokens(text):
    for m in re.finditer(r'\(|\)|"((?:[^"\\]|\\.)*)"|[^\s()"]+', text):
        t = m.group(0)
        yield ('str', m.group(1).replace('\\"', '"')) if m.group(1) is not None else ('sym', t)


def parse_sexpr(text):
    stack, cur = [], []
    for kind, tok in _tokens(text):
        if kind == 'sym' and tok == '(':
            stack.append(cur); cur = []
            if len(stack) > MAX_DEPTH:
                raise ValueError('Netlist nesting too deep')
        elif kind == 'sym' and tok == ')':
            if not stack:
                raise ValueError('Unbalanced parentheses')
            done, cur = cur, stack.pop(); cur.append(done)
        else:
            cur.append(tok)
    if stack:
        raise ValueError('Unbalanced parentheses')
    return cur


def _find(node, name):
    return [c for c in node if isinstance(c, list) and c and c[0] == name]


def _val(node, name):
    f = _find(node, name)
    return f[0][1] if f and len(f[0]) > 1 else None


def parse(text):
    """Return {net_name: sorted ['REF:PIN', ...]} for nets with 2+ nodes (single-node nets are not connections)."""
    if len(text) > MAX_BYTES:
        raise ValueError('Netlist too large')
    nets = {}
    s = text.lstrip()
    if s.startswith('<'):
        if '<!DOCTYPE' in s.upper() or '<!ENTITY' in s.upper():
            raise ValueError('DTD/entities are not accepted in netlists')
        root = ET.fromstring(s)
        for net in root.iter('net'):
            name = net.get('name') or net.get('code')
            nodes = sorted({f"{n.get('ref', '').upper()}:{n.get('pin', '')}" for n in net.iter('node')})
            if len(nodes) > 1:
                nets[name] = nodes
        return nets
    tree = parse_sexpr(s)
    for top in tree:
        for nets_node in _find(top, 'nets') if isinstance(top, list) else []:
            for net in _find(nets_node, 'net'):
                name = _val(net, 'name') or _val(net, 'code')
                nodes = sorted({f"{str(_val(n, 'ref')).upper()}:{_val(n, 'pin')}" for n in _find(net, 'node')})
                if len(nodes) > 1:
                    nets[name] = nodes
    return nets


def _pairs(nets, universe):
    out = set()
    for nodes in nets.values():
        nodes = [n for n in nodes if n in universe]
        out.update(frozenset(p) for p in itertools.combinations(sorted(nodes), 2))
    return out


def compare(project_nets, cad_nets, endpoints=None):
    """Compare reconstructed nets with an independent CAD netlist.

    Only endpoints present in both (or in `endpoints`, the project's pins) are
    scored. Returns pairwise precision/recall of same-net pin pairs, plus:
      false_joins - project nets that merge pins CAD keeps apart (serious),
      splits      - CAD nets whose pins the project has not (yet) joined,
      missing_in_project / missing_in_cad - pins only one side knows.
    """
    proj_pins = {a for v in project_nets.values() for a in v} | set(endpoints or ())
    cad_pins = {a for v in cad_nets.values() for a in v}
    universe = (set(endpoints) if endpoints is not None else proj_pins) & cad_pins
    pp, cp = _pairs(project_nets, universe), _pairs(cad_nets, universe)
    tp = len(pp & cp)
    cad_of = {a: n for n, v in cad_nets.items() for a in v}
    false_joins = []
    for n, v in project_nets.items():
        groups = defaultdict(list)
        for a in v:
            if a in universe:
                groups[cad_of.get(a)].append(a)
        if len(groups) > 1:
            false_joins.append({'project_net': n, 'cad_nets': {str(k): sorted(g) for k, g in groups.items()}})
    proj_of = {a: n for n, v in project_nets.items() for a in v}
    splits = []
    for n, v in cad_nets.items():
        groups = defaultdict(list)
        for a in v:
            if a in universe:
                groups[proj_of.get(a, 'unconnected:' + a)].append(a)
        if len(groups) > 1:
            splits.append({'cad_net': n, 'project_groups': {k: sorted(g) for k, g in groups.items()}})
    return {'pairs_project': len(pp), 'pairs_cad': len(cp), 'true_pairs': tp,
            'precision': tp / len(pp) if pp else None, 'recall': tp / len(cp) if cp else None,
            'false_joins': false_joins, 'splits': splits,
            'missing_in_cad': sorted(proj_pins - cad_pins), 'missing_in_project': sorted(cad_pins - (set(endpoints) if endpoints is not None else proj_pins)),
            'scored_endpoints': len(universe)}
