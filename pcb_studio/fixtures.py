"""Real-board validation fixtures (docs/VALIDATION_PLAN.md): format check and scoring of a Studio project against them.

A fixture is a folder an owner prepares from a board they are authorised to use:

    fixture.json              metadata (format pcb-studio-real-board-fixture/1, see docs/schemas/)
    photos/...                the original photographs (front/back, close-ups)
    truth/netlist.(net|json)  INDEPENDENT ground-truth connectivity: an authorised CAD export or a
                              netlist measured without Studio, prepared and reviewed by named people
    truth/components.json     reference, kind, marking, package, side, pin coordinates (px) or null

Nothing in this module produces ground truth; it only checks that a fixture is complete and
self-consistent, and scores a reconstruction against it. Unknown or unresolved pins are reported
as coverage gaps and are never counted as correct.
"""
import hashlib, json, re
from pathlib import Path
from . import core, netlist

FORMAT = 'pcb-studio-real-board-fixture/1'
CATEGORIES = ('simple-2-layer', 'ecu', 'laptop', 'mobile', 'industrial', 'other')
TRUTH_SOURCES = ('authorized-cad', 'independent-measurement', 'both')
SPLITS = ('train', 'val', 'test')
SAFE = re.compile(r'^[A-Za-z0-9._/-]{1,200}$')


def _sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _file(folder, rel, problems, what, sha=None):
    if not isinstance(rel, str) or not SAFE.match(rel) or '..' in rel.split('/') or rel.startswith('/'):
        problems.append(f'{what}: unsafe or missing path {rel!r}'); return None
    path = Path(folder) / rel
    if not path.is_file():
        problems.append(f'{what}: {rel} not found'); return None
    if sha is not None and _sha(path) != sha:
        problems.append(f'{what}: {rel} SHA-256 does not match fixture.json')
    if sha is None:
        problems.append(f'{what}: {rel} has no sha256 in fixture.json')
    return path


def load_truth_netlist(path):
    text = Path(path).read_text(encoding='utf-8')
    if path.suffix.lower() == '.json':
        nets = json.loads(text)
        if not isinstance(nets, dict) or not all(isinstance(v, list) for v in nets.values()):
            raise ValueError('truth netlist JSON must be {net: ["REF:PIN", ...]}')
        return {str(k): sorted(str(x) for x in v) for k, v in nets.items() if len(v) > 1}
    return netlist.parse(text)


def check(folder):
    """Return (problems, warnings, summary) for a fixture folder. problems = the fixture is not usable."""
    folder = Path(folder)
    problems, warnings = [], []
    try:
        meta = json.loads((folder / 'fixture.json').read_text(encoding='utf-8'))
    except (OSError, ValueError) as e:
        return [f'fixture.json unreadable: {e}'], [], {}
    if meta.get('format') != FORMAT:
        problems.append(f'format must be {FORMAT}')
    for k in ('id', 'family'):
        if not re.fullmatch(r'[A-Za-z0-9._-]{1,80}', str(meta.get(k, ''))):
            problems.append(f'{k} missing or not a simple identifier')
    if meta.get('category') not in CATEGORIES:
        problems.append(f'category must be one of {CATEGORIES}')
    if meta.get('split') not in SPLITS:
        problems.append(f'split must be one of {SPLITS} (assign by family so one design never spans splits)')
    board = meta.get('board') or {}
    if not str(board.get('name', '')).strip() or not str(board.get('revision', '')).strip():
        problems.append('board.name and board.revision are required (write "unknown" only if truly unmarked)')
    auth = meta.get('authorization') or {}
    if not str(auth.get('owner', '')).strip() or not str(auth.get('statement', '')).strip() or not str(auth.get('licence', '')).strip():
        problems.append('authorization.owner, .statement and .licence are required')
    if 'shareable' not in auth or not isinstance(auth.get('shareable'), bool):
        problems.append('authorization.shareable must be true or false (false = never publish or commit)')
    photos = meta.get('photos') or []
    sides = set()
    for i, ph in enumerate(photos):
        _file(folder, ph.get('file'), problems, f'photos[{i}]', ph.get('sha256'))
        if ph.get('side') not in ('front', 'back', 'detail'):
            problems.append(f'photos[{i}].side must be front, back or detail')
        sides.add(ph.get('side'))
        for k in ('width', 'height'):
            if not isinstance(ph.get(k), int) or ph[k] <= 0:
                problems.append(f'photos[{i}].{k} must be a positive integer (pixels)')
        for k in ('camera', 'lighting', 'scale_reference'):
            if not str(ph.get(k, '')).strip():
                warnings.append(f'photos[{i}].{k} not recorded')
    if not {'front', 'back'} <= sides:
        problems.append('at least one front and one back photograph are required')
    truth = meta.get('truth') or {}
    nets, comps = None, None
    if truth.get('source') not in TRUTH_SOURCES:
        problems.append(f'truth.source must be one of {TRUTH_SOURCES}; Studio output is never ground truth')
    for k in ('prepared_by', 'reviewed_by', 'date'):
        if not str(truth.get(k, '')).strip():
            problems.append(f'truth.{k} is required')
    if truth.get('prepared_by') and truth.get('prepared_by') == truth.get('reviewed_by'):
        warnings.append('truth was reviewed by the person who prepared it; an independent reviewer is recommended')
    if not isinstance(truth.get('partially_observable'), bool):
        problems.append('truth.partially_observable must be true or false (multilayer boards: true unless CAD covers every net)')
    p = _file(folder, truth.get('netlist'), problems, 'truth.netlist', truth.get('netlist_sha256'))
    if p:
        try:
            nets = load_truth_netlist(p)
        except ValueError as e:
            problems.append(f'truth.netlist: {e}')
    p = _file(folder, truth.get('components'), problems, 'truth.components', truth.get('components_sha256'))
    if p:
        try:
            comps = json.loads(p.read_text(encoding='utf-8'))
            refs = set()
            for c in comps:
                ref = str(c['ref']).upper()
                if ref in refs:
                    problems.append(f'truth.components: duplicate reference {ref}')
                refs.add(ref)
                if c.get('side') not in core.SIDES or not isinstance(c.get('pins'), dict) or not c['pins']:
                    problems.append(f'truth.components: {ref} needs side and a pins table')
            pins = {f"{str(c['ref']).upper()}:{pin}" for c in comps for pin in c['pins']}
            if nets is not None:
                unknown = sorted({a for v in nets.values() for a in v} - pins)
                if unknown:
                    problems.append('truth netlist names pins that are not in truth.components: ' + ', '.join(unknown[:20]))
        except (OSError, ValueError, KeyError, TypeError) as e:
            problems.append(f'truth.components malformed: {e}')
    summary = {'id': meta.get('id'), 'family': meta.get('family'), 'category': meta.get('category'), 'split': meta.get('split'),
               'photos': len(photos), 'truth_nets': len(nets or {}), 'truth_components': len(comps or []),
               'partially_observable': truth.get('partially_observable')}
    return problems, warnings, summary


def score(fixture_folder, project):
    """Score a Studio project (dict) against a fixture. Returns a report dict; raises ValueError if the fixture is unusable."""
    problems, warnings, summary = check(fixture_folder)
    if problems:
        raise ValueError('Fixture is not usable:\n- ' + '\n- '.join(problems))
    meta = json.loads((Path(fixture_folder) / 'fixture.json').read_text(encoding='utf-8'))
    truth_nets = load_truth_netlist(Path(fixture_folder) / meta['truth']['netlist'])
    comps = json.loads((Path(fixture_folder) / meta['truth']['components']).read_text(encoding='utf-8'))
    truth_pins = {f"{str(c['ref']).upper()}:{pin}" for c in comps for pin in c['pins']}
    p = core.validate(project)
    nets = core.graph(p)
    proj_pins = set(core.endpoints(p))
    cmp = netlist.compare(nets, truth_nets, sorted(proj_pins))
    verified = {a for v in nets.values() for a in v}
    truth_connected = {a for v in truth_nets.values() for a in v}
    refs_truth = {str(c['ref']).upper() for c in comps}
    pin_ids = {}
    for c in comps:
        ref = str(c['ref']).upper()
        if ref in p['parts']:
            want, got = set(map(str, c['pins'])), set(p['parts'][ref]['pins'])
            if want != got:
                pin_ids[ref] = {'truth': sorted(want), 'project': sorted(got)}
    return {
        'format': 'pcb-studio-real-board-score/1', 'fixture': summary, 'fixture_warnings': warnings,
        'components': {'truth': len(refs_truth), 'in_project': len(refs_truth & set(p['parts'])),
                       'missing_in_project': sorted(refs_truth - set(p['parts'])), 'not_in_truth': sorted(set(p['parts']) - refs_truth),
                       'pin_identifier_mismatches': pin_ids},
        'connectivity': {'verified_pair_precision': cmp['precision'], 'verified_pair_recall': cmp['recall'],
                         'false_joins': cmp['false_joins'], 'false_join_count': len(cmp['false_joins']),
                         'coverage_connected_truth_pins_verified': round(len(verified & truth_connected) / len(truth_connected), 4) if truth_connected else None,
                         'unresolved_truth_pins': len((truth_pins & proj_pins) - verified),
                         'splits': len(cmp['splits'])},
        'counting_rule': 'Unknown, unverified or quarantined links count as not found; they are never scored as correct.',
        'gate': {'zero_false_joins': not cmp['false_joins'], 'exact_pin_identifiers': not pin_ids},
    }
