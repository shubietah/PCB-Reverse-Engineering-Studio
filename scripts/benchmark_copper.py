"""Benchmark visible-copper pad-to-pad candidates on synthetic routed boards.

Tuning seeds 0-14; held-out seeds 2000-2039 (default). Scored against the
connections drawn on the photographed surface. SYNTHETIC images only.

Usage: python scripts/benchmark_copper.py [--seeds 2000-2039]
"""
import argparse, json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pcb_studio import copper


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--seeds', default='2000-2039')
    a = ap.parse_args(); lo, hi = (int(v) for v in a.seeds.split('-'))
    t = time.perf_counter(); r = copper.evaluate(range(lo, hi + 1))
    r['seconds_per_board'] = round((time.perf_counter() - t) / (hi - lo + 1), 3)
    print(json.dumps(r, indent=2))


if __name__ == '__main__':
    main()
