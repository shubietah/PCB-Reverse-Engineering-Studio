"""Training studio: licensed datasets from reviewed projects, held-out benchmarks and a local model registry.

Datasets
- Built from Studio project folders that the user is authorised to use. Every
  board needs a licence (SPDX id, "own-work" or "authorized-private") and a
  board family. Splits are made BY FAMILY, so near-identical boards never sit
  on both sides of a train/test split (leakage is checked when loading).
- Labels come only from human-reviewed data: component outlines (accepted
  boxes), confirmed identities, pin anchors, VERIFIED nets and rejected pairs
  (as negatives). Visual/inferred/unknown records and unconfirmed or AI
  identities are counted but never become labels.
- Every file is listed in dataset.json with its SHA-256; a dataset that does
  not match its manifest is refused. Datasets with any non-open licence are
  marked private (do not publish). Datasets are written to a folder the user
  chooses and are never part of the repository.

Registry
- Per-user folder of model versions (parameter sets for the built-in detector,
  or weight files such as ONNX kept with their hash), each with the dataset it
  was tuned on, its held-out test metrics and licence. Activating a version
  needs held-out test metrics, and a version that scores lower than the active
  one on the same dataset needs an explicit override. Every activation and
  rollback is logged. Only built-in-detector parameter sets run in this
  version; registered weight files are stored and verified, not executed.
"""
import datetime, hashlib, itertools, json, os, shutil
from pathlib import Path
from . import core

OPEN_LICENCES = ('CC0-1.0', 'CC-BY-4.0', 'CC-BY-SA-4.0', 'MIT', 'Apache-2.0', 'BSD-3-Clause',
                 'CERN-OHL-P-2.0', 'CERN-OHL-W-2.0', 'CERN-OHL-S-2.0')
PRIVATE_LICENCES = ('own-work', 'authorized-private')
LICENCES = OPEN_LICENCES + PRIVATE_LICENCES
FORMAT = 'pcb-studio-dataset/1'
BUILTIN_DETECTOR = {'id': 'builtin', 'kind': 'detector', 'name': 'classical-baseline-v1', 'version': 0,
                    'params': {'diff_threshold': 22, 'fill_min': 0.7, 'round_max': 0.83}, 'metrics': None}
DEFAULT_GRID = {'diff_threshold': (16, 22, 28), 'fill_min': (0.6, 0.7, 0.8), 'round_max': (0.8, 0.83, 0.88)}


def _sha(path):
    return core.sha256_file(path)


def _now():
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def _write(path, obj):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    core._atomic_write(path, json.dumps(obj, indent=2, ensure_ascii=False))


# --- labels from a reviewed project ----------------------------------------

def board_labels(p):
    """Reviewed labels of one project, plus counts of what was excluded and why."""
    nets = core.graph(p)  # raises on a contradiction: a conflicted board is not training data
    comps, excluded = [], {'parts_without_outline': 0, 'unconfirmed_identities': 0}
    for ref, c in p['parts'].items():
        meta = p['image_meta'].get(c['side']) or {}
        if not c.get('bbox') or not meta.get('width'):
            excluded['parts_without_outline'] += 1
            continue
        W, H = meta['width'], meta['height']
        b = c['bbox']; ident = c.get('identification') or {}
        if ident and ident.get('status') != 'confirmed':
            excluded['unconfirmed_identities'] += 1
        comps.append({'ref': ref, 'side': c['side'], 'kind': c['kind'], 'package': c.get('package', ''),
                      'box': [b[0] * W, b[1] * H, b[2] * W, b[3] * H],
                      'mpn': ident.get('mpn') if ident.get('status') == 'confirmed' else None,
                      'pins': {pin: ([pos[0] * W, pos[1] * H] if pos else None) for pin, pos in c['pins'].items()}})
    for s in ('visual', 'inferred', 'unknown'):
        excluded[f'{s}_records'] = sum(1 for e in p['connections'] if e['state'] == s)
    excluded['pending_ai_proposals'] = sum(1 for x in p.get('proposals', []) if x['status'] == 'pending')
    return {'components': comps, 'verified_nets': nets,
            'negative_pairs': [[e['a'], e['b']] for e in p['connections'] if e['state'] == 'rejected'], 'excluded': excluded}


def split_families(families, test_fraction=0.2, val_fraction=0.1, seed='pcb-studio'):
    """Deterministic family -> split assignment. With 2+ families at least one goes to test."""
    fams = sorted(set(families), key=lambda f: hashlib.sha256(f'{seed}:{f}'.encode()).hexdigest())
    n = len(fams)
    n_test = max(1, round(n * test_fraction)) if n >= 2 else 0
    n_val = max(1, round(n * val_fraction)) if n >= 4 else 0
    return {f: ('test' if i < n_test else 'val' if i < n_test + n_val else 'train') for i, f in enumerate(fams)}


def build_dataset(boards, out_dir, name, test_fraction=0.2, val_fraction=0.1):
    """boards: [{'folder', 'licence', 'family', 'source', 'contributor'?}]. Writes images, labels and dataset.json."""
    out = Path(out_dir)
    if out.exists() and any(out.iterdir()):
        raise FileExistsError('Dataset folder must be empty')
    if not boards:
        raise ValueError('No boards')
    for b in boards:
        if b.get('licence') not in LICENCES:
            raise ValueError(f"{b.get('folder')}: choose a licence from {', '.join(LICENCES)} (unknown licences are refused)")
        if not str(b.get('family', '')).strip() or not str(b.get('source', '')).strip():
            raise ValueError(f"{b.get('folder')}: board family and source are required")
    split = split_families([b['family'] for b in boards], test_fraction, val_fraction)
    entries, files = [], {}
    for i, b in enumerate(boards):
        folder = Path(b['folder']); p = core.load(folder)
        problems = core.verify_images(p, folder)
        if problems:
            raise ValueError(f'{folder}: source photos changed or missing: ' + '; '.join(problems))
        bid = f'b{i + 1:04d}'
        labels = board_labels(p)
        images = {}
        for side, fn in p['images'].items():
            dst = out / 'images' / f'{bid}_{side}{Path(fn).suffix.lower()}'
            dst.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(folder / fn, dst)
            meta = p['image_meta'].get(side, {})
            images[side] = {'file': dst.relative_to(out).as_posix(), 'width': meta.get('width'), 'height': meta.get('height')}
        lab = out / 'labels' / f'{bid}.json'
        _write(lab, {'board': bid, 'images': images, **labels})
        for f in [out / im['file'] for im in images.values()] + [lab]:
            files[f.relative_to(out).as_posix()] = _sha(f)
        entries.append({'id': bid, 'family': b['family'], 'split': split[b['family']], 'licence': b['licence'], 'source': b['source'],
                        'contributor': b.get('contributor', ''), 'project_name': p['name'],
                        'counts': {'components': len(labels['components']), 'verified_nets': len(labels['verified_nets']),
                                   'negative_pairs': len(labels['negative_pairs'])}, 'excluded': labels['excluded']})
    lic = sorted({e['licence'] for e in entries})
    manifest = {'format': FORMAT, 'name': name, 'version': 1, 'created': _now(), 'boards': entries, 'files': files,
                'licences': lic, 'shareable': all(x in OPEN_LICENCES for x in lic),
                'splits': {s: sorted({e['family'] for e in entries if e['split'] == s}) for s in ('train', 'val', 'test')},
                'note': 'Labels from human-reviewed outlines, confirmed identities, verified nets and rejected pairs only.'}
    _write(out / 'dataset.json', manifest)
    return load_dataset(out)


def load_dataset(folder):
    folder = Path(folder)
    m = json.loads((folder / 'dataset.json').read_text(encoding='utf-8'))
    if m.get('format') != FORMAT:
        raise ValueError('Not a PCB Studio dataset')
    for rel, sha in m['files'].items():
        f = (folder / rel).resolve()
        if folder.resolve() not in f.parents or not f.is_file() or _sha(f) != sha:
            raise ValueError(f'Dataset file missing or changed: {rel}')
    fam = {}
    for e in m['boards']:
        fam.setdefault(e['family'], set()).add(e['split'])
    leaks = [f for f, s in fam.items() if len(s) > 1]
    if leaks:
        raise ValueError('Board family appears in more than one split: ' + ', '.join(leaks))
    m['folder'] = str(folder); m['manifest_sha256'] = _sha(folder / 'dataset.json')
    return m


def synthetic_dataset(out_dir, families=None, name='synthetic-detection'):
    """CC0 dataset from procedural boards (seeds grouped into families), in the same format as real datasets."""
    from . import synthetic
    families = families or {f'syn-{k}': list(range(k * 10, k * 10 + 4)) for k in range(5)}
    out = Path(out_dir)
    if out.exists() and any(out.iterdir()):
        raise FileExistsError('Dataset folder must be empty')
    split = split_families(list(families))
    entries, files = [], {}
    for fam, seeds in families.items():
        for seed in seeds:
            im, gt = synthetic.board(seed)
            bid = f's{seed:05d}'
            img = out / 'images' / f'{bid}_front.png'; img.parent.mkdir(parents=True, exist_ok=True); im.save(img)
            comps = [{'ref': f'X{i + 1}', 'side': 'front', 'kind': c['kind'], 'package': '', 'box': c['box'], 'mpn': None, 'pins': {}}
                     for i, c in enumerate(gt['components'])]
            lab = out / 'labels' / f'{bid}.json'
            _write(lab, {'board': bid, 'images': {'front': {'file': img.relative_to(out).as_posix(), 'width': im.width, 'height': im.height}},
                         'components': comps, 'verified_nets': {}, 'negative_pairs': [], 'excluded': {}})
            for f in (img, lab):
                files[f.relative_to(out).as_posix()] = _sha(f)
            entries.append({'id': bid, 'family': fam, 'split': split[fam], 'licence': 'CC0-1.0', 'source': f'pcb_studio.synthetic.board({seed})',
                            'contributor': 'generated', 'project_name': bid, 'counts': {'components': len(comps), 'verified_nets': 0, 'negative_pairs': 0},
                            'excluded': {}})
    _write(out / 'dataset.json', {'format': FORMAT, 'name': name, 'version': 1, 'created': _now(), 'boards': entries, 'files': files,
                                  'licences': ['CC0-1.0'], 'shareable': True,
                                  'splits': {s: sorted({e['family'] for e in entries if e['split'] == s}) for s in ('train', 'val', 'test')},
                                  'note': 'Synthetic procedural boards; not representative of real photographs.'})
    return load_dataset(out)


def coco(ds, split):
    """COCO-style component annotations for one split (for external training tools)."""
    images, anns, cats = [], [], {}
    for e in ds['boards']:
        if e['split'] != split:
            continue
        lab = json.loads((Path(ds['folder']) / 'labels' / f"{e['id']}.json").read_text(encoding='utf-8'))
        for side, im in lab['images'].items():
            iid = len(images) + 1
            images.append({'id': iid, 'file_name': im['file'], 'width': im['width'], 'height': im['height'], 'license': e['licence']})
            for c in lab['components']:
                if c['side'] != side:
                    continue
                cid = cats.setdefault(c['kind'] or 'component', len(cats) + 1)
                x0, y0, x1, y1 = c['box']
                anns.append({'id': len(anns) + 1, 'image_id': iid, 'category_id': cid, 'bbox': [x0, y0, x1 - x0, y1 - y0],
                             'area': (x1 - x0) * (y1 - y0), 'iscrowd': 0})
    return {'images': images, 'annotations': anns, 'categories': [{'id': v, 'name': k} for k, v in cats.items()],
            'info': {'description': f"{ds['name']} v{ds['version']} {split}", 'licences': ds['licences']}}


# --- detector benchmark and tuning -----------------------------------------

def _split_images(ds, split):
    for e in ds['boards']:
        if e['split'] != split:
            continue
        lab = json.loads((Path(ds['folder']) / 'labels' / f"{e['id']}.json").read_text(encoding='utf-8'))
        for side, im in lab['images'].items():
            yield Path(ds['folder']) / im['file'], [c['box'] for c in lab['components'] if c['side'] == side]


def evaluate_detector(ds, split, params, threshold=0.5, _cache=None):
    import numpy as np
    from PIL import Image
    from . import detect
    TP = FP = FN = 0; n = 0
    for path, truth in _split_images(ds, split):
        if _cache is not None and path in _cache:
            arr = _cache[path]
        else:
            with Image.open(path) as im:
                arr = np.array(im.convert('RGB'))
            if _cache is not None:
                _cache[path] = arr
        tp, fp, fn = detect.match(detect.propose_components(arr, **params), truth, threshold)
        TP += tp; FP += fp; FN += fn; n += 1
    prec = TP / (TP + FP) if TP + FP else 0.0
    rec = TP / (TP + FN) if TP + FN else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return {'split': split, 'images': n, 'tp': TP, 'fp': FP, 'fn': FN, 'precision': round(prec, 4), 'recall': round(rec, 4),
            'f1': round(f1, 4), 'iou_threshold': threshold}


def tune_detector(ds, grid=None, progress=None):
    """Grid search fitted on the train split; val and the held-out test split are reported, never used for the choice."""
    grid = grid or DEFAULT_GRID
    splits = {e['split'] for e in ds['boards']}
    if 'test' not in splits or 'train' not in splits:
        raise ValueError('Dataset needs train and held-out test splits (at least two board families)')
    keys = sorted(grid); cache = {}; results = []
    combos = list(itertools.product(*(grid[k] for k in keys)))
    for i, vals in enumerate(combos):
        params = dict(zip(keys, vals))
        results.append((evaluate_detector(ds, 'train', params, _cache=cache), params))
        if progress:
            progress(i + 1, len(combos))
    best_m, best = max(results, key=lambda r: (r[0]['f1'], r[0]['precision']))
    return {'params': best, 'train': best_m, 'val': evaluate_detector(ds, 'val', best, _cache=cache) if 'val' in splits else None,
            'test': evaluate_detector(ds, 'test', best, _cache=cache),
            'baseline_test': evaluate_detector(ds, 'test', BUILTIN_DETECTOR['params'], _cache=cache), 'grid_size': len(combos)}


# --- model registry ----------------------------------------------------------

def registry_dir():
    env = os.environ.get('PCB_STUDIO_MODELS')
    if env:
        return Path(env)
    from . import knowledge
    return Path(knowledge.default_path()).parent / 'models'


def load_registry():
    f = registry_dir() / 'registry.json'
    if f.is_file():
        return json.loads(f.read_text(encoding='utf-8'))
    return {'models': [], 'active': {}, 'history': []}


def _save_registry(r):
    _write(registry_dir() / 'registry.json', r)


def register(kind, name, metrics, dataset, licence, params=None, file=None, notes=''):
    """Add a model version. metrics must include the held-out 'test' split result."""
    if not metrics or metrics.get('split') != 'test':
        raise ValueError('Register with metrics measured on the held-out test split')
    if licence not in LICENCES:
        raise ValueError('Model licence required (it inherits the most restrictive dataset/base-model terms)')
    if (params is None) == (file is None):
        raise ValueError('Give either detector parameters or a weights file')
    r = load_registry()
    version = 1 + max([m['version'] for m in r['models'] if m['kind'] == kind and m['name'] == name] or [0])
    mid = f'{kind}-{name}-v{version}'
    entry = {'id': mid, 'kind': kind, 'name': name, 'version': version, 'created': _now(), 'metrics': metrics, 'licence': licence,
             'dataset': {'name': dataset['name'], 'version': dataset['version'], 'manifest_sha256': dataset['manifest_sha256'],
                         'licences': dataset['licences'], 'shareable': dataset['shareable']}, 'notes': notes}
    if params is not None:
        entry['params'] = dict(params)
    else:
        src = Path(file); dst = registry_dir() / 'files' / f'{mid}{src.suffix}'
        dst.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(src, dst)
        entry['file'] = dst.name; entry['sha256'] = _sha(dst); entry['runnable'] = False
    r['models'].append(entry); r['history'].append({'time': _now(), 'action': 'register', 'model': mid})
    _save_registry(r)
    return mid


def get_model(mid, r=None):
    r = r or load_registry()
    if mid == 'builtin':
        return dict(BUILTIN_DETECTOR)
    m = next((x for x in r['models'] if x['id'] == mid), None)
    if m is None:
        raise ValueError('Unknown model version')
    if 'file' in m and _sha(registry_dir() / 'files' / m['file']) != m['sha256']:
        raise ValueError(f'{mid}: weights file changed or corrupted')
    return m


def activate(kind, mid, force=False, reason=''):
    """Make a version active. Refuses one without test metrics, or one that scores lower on the same dataset, unless forced."""
    r = load_registry()
    new = get_model(mid, r)
    if new['kind'] != kind:
        raise ValueError('Model kind mismatch')
    if mid != 'builtin' and not new.get('runnable', True):
        raise ValueError('This version is stored for reference; this Studio version cannot run it')
    cur_id = r['active'].get(kind)
    if cur_id and cur_id != 'builtin' and mid != 'builtin' and not force:
        cur = get_model(cur_id, r)
        if cur['dataset']['manifest_sha256'] == new['dataset']['manifest_sha256'] and new['metrics']['f1'] < cur['metrics']['f1']:
            raise PermissionError(f"{mid} scores lower on the held-out test split (F1 {new['metrics']['f1']} < {cur['metrics']['f1']}); override with a reason")
    if force and not str(reason).strip():
        raise ValueError('Give a reason for the override')
    r['active'][kind] = mid
    r['history'].append({'time': _now(), 'action': 'activate', 'kind': kind, 'from': cur_id or 'builtin', 'to': mid, 'forced': bool(force), 'reason': reason})
    _save_registry(r)


def rollback(kind):
    """Return to the version that was active before the current one."""
    r = load_registry()
    acts = [h for h in r['history'] if h['action'] in ('activate', 'rollback') and h.get('kind') == kind]
    if not acts:
        raise ValueError('Nothing to roll back')
    prev = acts[-1]['from']
    get_model(prev, r)
    cur = r['active'].get(kind, 'builtin')
    r['active'][kind] = prev
    r['history'].append({'time': _now(), 'action': 'rollback', 'kind': kind, 'from': cur, 'to': prev})
    _save_registry(r)
    return prev


def active_detector():
    """(model id, parameters) for the detector to use; the built-in baseline when nothing else is active or valid."""
    try:
        r = load_registry(); mid = r['active'].get('detector', 'builtin')
        m = get_model(mid, r)
        return mid if mid != 'builtin' else BUILTIN_DETECTOR['name'], dict(m.get('params') or BUILTIN_DETECTOR['params'])
    except Exception:
        return BUILTIN_DETECTOR['name'], dict(BUILTIN_DETECTOR['params'])
