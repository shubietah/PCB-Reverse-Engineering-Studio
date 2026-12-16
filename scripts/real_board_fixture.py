"""Check a real-board validation fixture, and optionally score a Studio project against it.

  python scripts/real_board_fixture.py check FIXTURE_FOLDER
  python scripts/real_board_fixture.py score FIXTURE_FOLDER PROJECT_FOLDER [--report score.json]

Format and procedure: docs/VALIDATION_PLAN.md and docs/schemas/real-board-fixture.schema.json.
Exit code 1 when the fixture is unusable (or, for score, when any false join is found).
"""
import argparse, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pcb_studio import core, fixtures  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='cmd', required=True)
    c = sub.add_parser('check'); c.add_argument('fixture')
    s = sub.add_parser('score'); s.add_argument('fixture'); s.add_argument('project'); s.add_argument('--report')
    a = ap.parse_args()
    if a.cmd == 'check':
        problems, warnings, summary = fixtures.check(a.fixture)
        print(json.dumps({'usable': not problems, 'problems': problems, 'warnings': warnings, 'summary': summary}, indent=2))
        return 1 if problems else 0
    r = fixtures.score(a.fixture, core.load(a.project))
    text = json.dumps(r, indent=2)
    print(text)
    if a.report:
        Path(a.report).write_text(text + '\n', encoding='utf-8')
    return 0 if r['gate']['zero_false_joins'] else 1


if __name__ == '__main__':
    sys.exit(main())
