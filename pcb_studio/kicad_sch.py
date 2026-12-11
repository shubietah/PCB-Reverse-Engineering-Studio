"""Native, editable KiCad schematic (.kicad_sch, KiCad 7 format) from the VERIFIED graph.

Each component gets its own embedded generic rectangular symbol whose pin
numbers are exactly the annotated pins (no library lookup, no invented pin
functions). Pin names appear only when identified: confirmed names as-is,
candidate names with a trailing '?'. Verified nets are drawn as short wires
with net labels; unresolved pins are left unconnected so KiCad's ERC shows
them; unverified candidate records are listed in a text note and NOT
connected. Positions are on the 1.27 mm grid.
"""
import uuid as _uuid
from . import core

FORMAT_VERSION = '20230121'  # KiCad 7.0
GRID = 2.54
FONT = '(effects (font (size 1.27 1.27)))'


def _q(s):
    return '"' + str(s).replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n') + '"'


def _u(seed=None):
    return str(_uuid.uuid5(_uuid.NAMESPACE_URL, seed)) if seed else str(_uuid.uuid4())


def _fmt(v):
    return f'{round(v, 4):g}'


def _layout_pins(pins):
    """Split pins left/right like a DIP outline. Returns [(pin, side, row)]."""
    n = len(pins)
    left = (n + 1) // 2
    out = []
    for i, pin in enumerate(pins):
        if i < left:
            out.append((pin, 'L', i))
        else:
            out.append((pin, 'R', i - left))  # right column top-to-bottom
    return out, max(left, n - left)


def _symbol_def(lib_name, short, c, ref):
    pins = list(c['pins'])
    lay, rows = _layout_pins(pins)
    half_h = GRID * (rows + 1) / 2
    half_h = round(half_h / 1.27) * 1.27
    w = 7.62
    ident = c.get('identification') or {}
    lines = [f'(symbol {_q(lib_name)} (pin_names (offset 1.016)) (in_bom yes) (on_board yes)',
             f'  (property "Reference" {_q(ref.rstrip("0123456789") or "X")} (at 0 {_fmt(half_h + 1.27)} 0) {FONT})',
             f'  (property "Value" {_q(c["mark"] or c["kind"] or "?")} (at 0 {_fmt(-half_h - 1.27)} 0) {FONT})',
             f'  (property "Footprint" {_q(c.get("package", ""))} (at 0 0 0) (effects (font (size 1.27 1.27)) hide))',
             f'  (property "Datasheet" "" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))',
             f'  (symbol {_q(short + "_0_1")} (rectangle (start {_fmt(-w)} {_fmt(half_h)}) (end {_fmt(w)} {_fmt(-half_h)}) (stroke (width 0.254) (type default)) (fill (type background))))',
             f'  (symbol {_q(short + "_1_1")}']
    pin_pos = {}
    for pin, side, row in lay:
        y = half_h - GRID * (row + 1)
        x = -w - GRID if side == 'L' else w + GRID
        ang = 0 if side == 'L' else 180
        name = core.pin_label(c, pin) or '~'
        lines.append(f'    (pin passive line (at {_fmt(x)} {_fmt(y)} {ang}) (length {_fmt(GRID)}) (name {_q(name)} {FONT}) (number {_q(pin)} {FONT}))')
        pin_pos[pin] = (x, y, side)
    lines.append('  )')
    lines.append(')')
    return '\n'.join(lines), pin_pos, half_h, ident


def schematic(p, title=None, project_name='pcb-studio'):
    """Return (kicad_sch_text, info). info lists nets and unresolved pins drawn."""
    p = core.validate(p)
    nets = core.graph(p)
    net_of = {a: n for n, v in nets.items() for a in v}
    root = _u(f'pcb-studio:{p["name"]}:root')
    lib, body = [], []
    x0, y0, col_w = 38.1, 38.1, 50.8
    x, y, row_h = x0, y0, 0.0
    max_x = 330.0
    unresolved = []
    for ref, c in p['parts'].items():
        short = f'{ref}'
        lib_name = f'PCBStudio:{short}'
        sdef, pin_pos, half_h, ident = _symbol_def(lib_name, short, c, ref)
        lib.append(sdef)
        h = 2 * half_h + 10.16
        if x > max_x:
            x, y, row_h = x0, y + row_h + 12.7, 0.0
        row_h = max(row_h, h)
        sx, sy = round(x / 1.27) * 1.27, round((y + half_h) / 1.27) * 1.27
        su = _u(f'{root}:{ref}')
        props = [f'  (property "Reference" {_q(ref)} (at {_fmt(sx)} {_fmt(sy - half_h - 1.27)} 0) {FONT})',
                 f'  (property "Value" {_q(c["mark"] or c["kind"] or "?")} (at {_fmt(sx)} {_fmt(sy + half_h + 1.27)} 0) {FONT})',
                 f'  (property "Footprint" {_q(c.get("package", ""))} (at {_fmt(sx)} {_fmt(sy)} 0) (effects (font (size 1.27 1.27)) hide))',
                 f'  (property "Datasheet" "" (at {_fmt(sx)} {_fmt(sy)} 0) (effects (font (size 1.27 1.27)) hide))',
                 f'  (property "MPN" {_q(ident.get("mpn", ""))} (at {_fmt(sx)} {_fmt(sy)} 0) (effects (font (size 1.27 1.27)) hide))',
                 f'  (property "Identification" {_q(ident.get("status", "unidentified"))} (at {_fmt(sx)} {_fmt(sy)} 0) (effects (font (size 1.27 1.27)) hide))',
                 f'  (property "Board side" {_q(c["side"])} (at {_fmt(sx)} {_fmt(sy)} 0) (effects (font (size 1.27 1.27)) hide))']
        pins_txt = ' '.join(f'(pin {_q(pin)} (uuid {_u(su + ":" + pin)}))' for pin in c['pins'])
        body.append(f'(symbol (lib_id {_q(lib_name)}) (at {_fmt(sx)} {_fmt(sy)} 0) (unit 1) (in_bom yes) (on_board yes) (dnp no) (fields_autoplaced) (uuid {su})\n'
                    + '\n'.join(props) + f'\n  {pins_txt}\n'
                    f'  (instances (project {_q(project_name)} (path {_q("/" + root)} (reference {_q(ref)}) (unit 1))))\n)')
        for pin, (px, py, side) in pin_pos.items():
            a = f'{ref}:{pin}'
            cx, cy = sx + px, sy - py  # library Y is up, schematic Y is down
            n = net_of.get(a)
            if not n:
                unresolved.append(a)
                continue
            ex = cx - 5.08 if side == 'L' else cx + 5.08
            body.append(f'(wire (pts (xy {_fmt(cx)} {_fmt(cy)}) (xy {_fmt(ex)} {_fmt(cy)})) (stroke (width 0) (type default)) (uuid {_u(su + ":w:" + pin)}))')
            just = 'right bottom' if side == 'L' else 'left bottom'
            body.append(f'(label {_q(n)} (at {_fmt(ex)} {_fmt(cy)} 0) (fields_autoplaced) (effects (font (size 1.27 1.27)) (justify {just})) (uuid {_u(su + ":l:" + pin)}))')
        x += col_w
    cands = [e for e in p['connections'] if e['state'] != 'electrical']
    note = ['UNVERIFIED RECORDS (not connected in this schematic):'] + [f"{e['a']} - {e['b']}: {core.STATE_LABELS[e['state']]}" for e in cands[:60]]
    if len(cands) > 60:
        note.append(f'... {len(cands) - 60} more (see connectivity-report.json)')
    note.append('Unconnected pins are UNRESOLVED (unknown), not "no connect". Generic symbols: pin names only where identified (? = candidate).')
    ny = round((y + row_h + 20) / 1.27) * 1.27
    body.append(f'(text {_q(chr(10).join(note))} (at {_fmt(x0)} {_fmt(ny)} 0) (effects (font (size 1.27 1.27)) (justify left top)) (uuid {_u(root + ":note")}))')
    paper = 'A3' if ny < 260 else 'A2' if ny < 380 else 'A1'
    text = (f'(kicad_sch (version {FORMAT_VERSION}) (generator pcb_studio)\n'
            f'(uuid {root})\n(paper {_q(paper)})\n'
            f'(title_block (title {_q(title or p["name"])}) (comment 1 "Generated by PCB Reverse Engineering Studio from VERIFIED connections only") '
            f'(comment 2 "Reverse-engineered; validate against the physical board before use"))\n'
            '(lib_symbols\n' + '\n'.join(lib) + '\n)\n' + '\n'.join(body) +
            '\n(sheet_instances (path "/" (page "1")))\n)\n')
    return text, {'nets': nets, 'unresolved': unresolved, 'unverified_records': len(cands)}


def kicad_cli():
    import shutil, os
    exe = shutil.which('kicad-cli')
    if exe:
        return exe
    if os.name == 'nt':
        from pathlib import Path
        for base in (os.environ.get('ProgramFiles', r'C:\Program Files'),):
            for ver in ('9.0', '8.0', '7.0'):
                p = Path(base) / 'KiCad' / ver / 'bin' / 'kicad-cli.exe'
                if p.is_file():
                    return str(p)
    return None


def round_trip(sch_path, exe=None, timeout=120):
    """Export a netlist from the schematic with kicad-cli and parse it. Returns nets {name: [REF:PIN]}."""
    import subprocess, tempfile
    from pathlib import Path
    from . import netlist
    exe = exe or kicad_cli()
    if not exe:
        raise RuntimeError('kicad-cli not found; install KiCad 7 or newer')
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / 'rt.net'
        subprocess.run([exe, 'sch', 'export', 'netlist', '--format', 'kicadsexpr', '--output', str(out), str(sch_path)],
                       check=True, capture_output=True, text=True, timeout=timeout)
        return netlist.parse(out.read_text(encoding='utf-8'))


def nets_equal(a, b):
    """Compare two netlists by membership only (net names may differ)."""
    return {frozenset(v) for v in a.values()} == {frozenset(v) for v in b.values()}
