"""Benchmark the component-proposal baseline (the detector that exists today) before any new model is introduced.

Two data sources:
  * synthetic (default): procedurally generated boards. Training/tuning seeds 0-19 were used to choose the
    built-in parameters; seeds 1000-1039 are held out and only evaluated. SYNTHETIC RESULTS SAY NOTHING ABOUT
    REAL-BOARD ACCURACY.
  * --dataset FOLDER: a pcb-studio-dataset/1 folder built from reviewed real projects (Tools -> Training studio,
    see docs/VALIDATION_PLAN.md). Only the chosen split is evaluated (default: test).

Reports precision/recall/F1 at IoU 0.5 and 0.75, recall per ground-truth class (the baseline is class-agnostic,
so precision per class is not defined), score calibration (precision per score band), latency per image
(mean, p95) and peak Python/NumPy memory, plus the environment and the data provenance.

Usage:
  python scripts/benchmark_detection.py [--seeds 1000-1039] [--report out.json]
  python scripts/benchmark_detection.py --dataset path/to/dataset --split test --report real-baseline.json
"""
import argparse, json, platform, statistics, subprocess, sys, time, tracemalloc
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pcb_studio import __version__, detect  # noqa: E402

BANDS = (0.0, 0.2, 0.4, 0.6, 0.8, 1.0001)


def _match_pairs(props, truth, threshold):
    """Greedy one-to-one matching by score (same rule as detect.match). Returns [(proposal_index, truth_index or None)]."""
    used, out = set(), []
    order = sorted(range(len(props)), key=lambda i: -props[i]['score'])
    for i in order:
        best, bi = 0.0, None
        for j, t in enumerate(truth):
            if j not in used:
                v = detect.iou(props[i]['box'], t['box'])
                if v > best:
                    best, bi = v, j
        if best >= threshold:
            used.add(bi); out.append((i, bi))
        else:
            out.append((i, None))
    return out


def _samples_synthetic(seeds):
    import numpy as np
    from pcb_studio import synthetic
    for seed in seeds:
        im, gt = synthetic.board(seed)
        yield f'synthetic-{seed}', np.array(im), [{'box': c['box'], 'kind': c['kind']} for c in gt['components']]


def _samples_dataset(folder, split):
    import numpy as np
    from PIL import Image
    from pcb_studio import training
    ds = training.load_dataset(folder)
    for e in ds['boards']:
        if e['split'] != split:
            continue
        lab = json.loads((Path(ds['folder']) / 'labels' / f"{e['id']}.json").read_text(encoding='utf-8'))
        for side, meta in lab['images'].items():
            with Image.open(Path(ds['folder']) / meta['file']) as im:
                arr = np.array(im.convert('RGB'))
            yield f"{e['id']}:{side}", arr, [{'box': c['box'], 'kind': c.get('kind') or 'unknown'} for c in lab['components'] if c['side'] == side]


def run(samples, params=None):
    params = params or {}
    stats = {t: {'tp': 0, 'fp': 0, 'fn': 0} for t in (0.5, 0.75)}
    per_class = {}
    bands = [[0, 0] for _ in BANDS[:-1]]
    latencies, images = [], 0
    tracemalloc.start()
    for _, arr, truth in samples:
        t0 = time.perf_counter()
        props = detect.propose_components(arr, **params)
        latencies.append(time.perf_counter() - t0)
        images += 1
        for thr, st in stats.items():
            pairs = _match_pairs(props, truth, thr)
            tp = sum(1 for _, j in pairs if j is not None)
            st['tp'] += tp; st['fp'] += len(props) - tp; st['fn'] += len(truth) - tp
            if thr == 0.5:
                hit = {j for _, j in pairs if j is not None}
                for j, t in enumerate(truth):
                    c = per_class.setdefault(t['kind'], [0, 0]); c[0 if j in hit else 1] += 1
                for i, j in pairs:
                    s = props[i]['score']
                    k = next(n for n in range(len(BANDS) - 1) if BANDS[n] <= s < BANDS[n + 1]) if 0 <= s <= 1 else len(bands) - 1
                    bands[k][0] += 1; bands[k][1] += j is not None
    _, peak = tracemalloc.get_traced_memory(); tracemalloc.stop()

    def prf(st):
        p = st['tp'] / (st['tp'] + st['fp']) if st['tp'] + st['fp'] else None
        r = st['tp'] / (st['tp'] + st['fn']) if st['tp'] + st['fn'] else None
        f = 2 * p * r / (p + r) if p and r else None
        return dict(st, precision=None if p is None else round(p, 4), recall=None if r is None else round(r, 4), f1=None if f is None else round(f, 4))
    lat = sorted(latencies)
    return {'images': images, 'at_iou_0.5': prf(stats[0.5]), 'at_iou_0.75': prf(stats[0.75]),
            'recall_by_class_iou_0.5': {k: {'truth': v[0] + v[1], 'recall': round(v[0] / (v[0] + v[1]), 4)} for k, v in sorted(per_class.items())},
            'precision_by_class': 'not defined: the baseline proposes class-agnostic boxes',
            'score_calibration_iou_0.5': [{'score_band': [BANDS[n], min(BANDS[n + 1], 1.0)], 'proposals': b[0],
                                           'precision': round(b[1] / b[0], 4) if b[0] else None} for n, b in enumerate(bands)],
            'latency_s': {'mean': round(statistics.mean(lat), 4) if lat else None, 'p95': round(lat[max(0, int(0.95 * len(lat)) - 1)], 4) if lat else None},
            'peak_python_numpy_memory_mb': round(peak / 1e6, 1),
            'memory_note': 'tracemalloc covers Python and NumPy allocations, not OpenCV-internal buffers'}


def environment():
    env = {'studio': __version__, 'python': platform.python_version(), 'platform': platform.platform(), 'machine': platform.machine(),
           'processor': platform.processor() or None}
    for mod in ('cv2', 'numpy', 'PIL'):
        try:
            env[mod] = __import__(mod).__version__
        except Exception:
            env[mod] = None
    try:
        env['git_commit'] = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True, text=True, timeout=10).stdout.strip() or None
    except Exception:
        env['git_commit'] = None
    return env


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--seeds', default='1000-1039', help='held-out synthetic seeds (ignored with --dataset)')
    ap.add_argument('--dataset', help='pcb-studio-dataset/1 folder of reviewed boards')
    ap.add_argument('--split', default='test')
    ap.add_argument('--report', help='write the JSON report here as well as to stdout')
    a = ap.parse_args()
    if a.dataset:
        from pcb_studio import training
        ds = training.load_dataset(a.dataset)
        source = {'kind': 'dataset', 'name': ds.get('name'), 'folder': str(Path(a.dataset).resolve()), 'split': a.split,
                  'boards': sum(1 for e in ds['boards'] if e['split'] == a.split),
                  'licences': sorted({str(e.get('licence')) for e in ds['boards']}),
                  'notice': 'Accuracy on this dataset only; it is real-board evidence only if the dataset is made of real, independently labelled boards.'}
        samples = _samples_dataset(a.dataset, a.split)
    else:
        lo, hi = (int(v) for v in a.seeds.split('-'))
        source = {'kind': 'synthetic', 'seeds': f'{lo}-{hi}', 'boards': hi - lo + 1,
                  'notice': 'SYNTHETIC boards only. These numbers are NOT real-world accuracy.'}
        samples = _samples_synthetic(range(lo, hi + 1))
    r = {'benchmark': 'pcb-studio-detector-baseline/1', 'detector': detect.DETECTOR_NAME, 'params': 'built-in defaults',
         'source': source, 'environment': environment(), 'results': run(samples)}
    text = json.dumps(r, indent=2)
    print(text)
    if a.report:
        Path(a.report).write_text(text + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
