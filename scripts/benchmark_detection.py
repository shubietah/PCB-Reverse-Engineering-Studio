"""Benchmark the component-proposal baseline on synthetic boards.

Training/tuning seeds 0-19 were used to choose parameters; seeds 1000-1039
are held out and only evaluated. Results apply to SYNTHETIC images only.

Usage: python scripts/benchmark_detection.py [--seeds 1000-1039] [--iou 0.5]
"""
import argparse, json, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pcb_studio import detect


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--seeds', default='1000-1039')
    ap.add_argument('--iou', type=float, default=0.5)
    a = ap.parse_args()
    lo, hi = (int(v) for v in a.seeds.split('-'))
    t = time.perf_counter()
    r = detect.evaluate(range(lo, hi + 1), a.iou)
    r['seconds_per_board'] = round((time.perf_counter() - t) / (hi - lo + 1), 3)
    r['detector'] = detect.DETECTOR_NAME
    print(json.dumps(r, indent=2))


if __name__ == '__main__':
    main()
