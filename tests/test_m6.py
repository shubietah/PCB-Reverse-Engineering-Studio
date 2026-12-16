"""M6: functional analysis from verified topology, diagnosis log with safety gates, reports."""
import json, tempfile, unittest
from pathlib import Path
from pcb_studio import core, analysis, report
import sys as _sys; _sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))  # noqa: E702
from _verify import verify, add_verified  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def ldo_board(confirm=True):
    """Synthetic adjustable-LDO circuit: U1 (VIN, GND, VOUT, ADJ), C1/C2 decoupling, R1/R2 feedback, R3 pull-up to U2."""
    p = core.new_project('ldo')
    core.add_part(p, 'U1', 'regulator', 'LDO', 'front', .5, .5, ['1', '2', '3', '4'])
    core.add_part(p, 'U2', 'MCU', '', 'front', .8, .5, ['1', '2'])
    for ref, mark in (('C1', ''), ('C2', ''), ('R1', '240R'), ('R2', '720R'), ('R3', '10K')):
        core.add_part(p, ref, 'capacitor' if ref[0] == 'C' else 'resistor', mark, 'front', .3, .3, ['1', '2'])
    core.set_identification(p, 'U1', 'TESTLDO-ADJ', package='SOT-223')
    core.apply_pin_names(p, 'U1', [{'pin': '1', 'name': 'VIN'}, {'pin': '2', 'name': 'GND'}, {'pin': '3', 'name': 'VOUT'}, {'pin': '4', 'name': 'ADJ'}])
    core.set_identification(p, 'U2', 'TESTMCU'); core.apply_pin_names(p, 'U2', [{'pin': '1', 'name': 'RESET'}, {'pin': '2', 'name': 'VSS'}])
    if confirm:
        core.confirm_identification(p, 'U1', 'full marking, package and logo matched'); core.confirm_identification(p, 'U2', 'marking matched')
    v = lambda a, b: verify(p, core.add_connection(p, a, b, 'visual', 'trace'))
    for a, b in [('U1:1', 'C1:1'), ('U1:2', 'C1:2'), ('U1:2', 'C2:2'), ('U1:3', 'C2:1'), ('U1:3', 'R1:1'), ('R1:2', 'R2:1'), ('R2:1', 'U1:4'),
                 ('R2:2', 'U1:2'), ('R3:1', 'U1:3'), ('R3:2', 'U2:1'), ('U2:2', 'U1:2')]:
        v(a, b)
    return p


class Helpers(unittest.TestCase):
    def test_value_and_voltage_parsing(self):
        self.assertEqual(analysis.resistor_value('4K7'), 4700); self.assertEqual(analysis.resistor_value('470R'), 470)
        self.assertEqual(analysis.resistor_value('1M'), 1e6); self.assertEqual(analysis.resistor_value('2.2k'), 2200)
        self.assertIsNone(analysis.resistor_value('103'))  # EIA code: ambiguous, not decoded
        self.assertEqual(analysis.nominal_voltage('3V3'), 3.3); self.assertEqual(analysis.nominal_voltage('+12V'), 12.0)
        self.assertEqual(analysis.nominal_voltage('5V?'), 5.0); self.assertIsNone(analysis.nominal_voltage('VCC'))


class Analysis(unittest.TestCase):
    def test_ldo_rails_power_tree_and_blocks(self):
        p = ldo_board()
        core.add_measurement(p, 'U1:3', 'U1:2', 'voltage', 1.25 / 0.25 * 0.25 + 3.75, 'V', 'DMM, board on bench supply', 'powered', 'DMM')
        a = analysis.analyse(p)
        self.assertTrue(a['ok'])
        kinds = {r['names'][0] if r['names'] else r['net']: r['kind'] for r in a['rails'].values()}
        self.assertEqual(kinds['VIN'], 'supply'); self.assertEqual(kinds['VOUT'], 'supply'); self.assertIn('ground', kinds.values())
        vout = next(r for r in a['rails'].values() if 'VOUT' in r['names'])
        self.assertEqual(vout['measured_v'][0]['value'], 5.0)
        st = a['power_tree'][0]
        self.assertEqual(st['part'], 'U1'); self.assertTrue(st['status'].startswith('supported'))
        self.assertEqual(st['feedback'][0]['name'], 'ADJ')
        types = sorted(h['type'] for h in a['blocks'])
        self.assertEqual(types, ['decoupling / bulk capacitor', 'decoupling / bulk capacitor', 'feedback divider', 'pull-up resistor'])
        fb = next(h for h in a['blocks'] if h['type'] == 'feedback divider')
        self.assertEqual(fb['parts'], ['R1', 'R2']); self.assertAlmostEqual(fb['ratio'], 0.75)
        self.assertTrue(any('EXACT datasheet' in x for x in fb['assumptions']))
        self.assertTrue(all(h['status'] == 'hypothesis' and h['checks'] for h in a['blocks']))
        self.assertIn('feedback divider', analysis.summary_text(a))

    def test_only_verified_links_and_candidate_names_marked(self):
        p = ldo_board(confirm=False)
        a = analysis.analyse(p)
        self.assertFalse(next(r for r in a['rails'].values() if 'VIN' in r['names'])['confirmed'])
        self.assertIn('candidate', a['power_tree'][0]['status'])
        q = ldo_board()
        e = next(x for x in q['connections'] if {x['a'], x['b']} == {'R3:2', 'U2:1'})
        core.set_connection_state(q, e['id'], 'inferred', 'not re-checked')
        b = analysis.analyse(q)
        self.assertNotIn('pull-up resistor', [h['type'] for h in b['blocks']])  # inferred link is not used

    def test_incomplete_stage_and_contradiction(self):
        p = ldo_board()
        core.delete_connection(p, next(x['id'] for x in p['connections'] if {x['a'], x['b']} == {'U1:1', 'C1:1'}))
        st = analysis.analyse(p)['power_tree'][0]
        self.assertIn('unresolved U1:1', st['status'])
        core.add_connection(p, 'C2:1', 'R3:1', 'rejected', 'measured open')
        a = analysis.analyse(p)
        self.assertFalse(a['ok']); self.assertIn('stopped', analysis.summary_text(a))


class Diagnosis(unittest.TestCase):
    def test_safety_gate_and_outcome(self):
        p = ldo_board()
        m = core.add_measurement(p, 'U1:3', 'U1:2', 'voltage', 0.0, 'V', 'bench supply 12 V, 100 mA limit', 'powered')
        self.assertRaises(ValueError, core.add_diagnosis, p, 'no output', 'mains')
        did = core.add_diagnosis(p, 'No 5 V output', 'mains', [m], ['LDO damaged', 'output shorted', 'no input'], 'Unpowered: resistance VOUT-GND', safety_ack=True)
        self.assertRaises(ValueError, core.update_diagnosis, p, did, status='resolved')
        self.assertEqual(core.validate(p)['diagnosis'][0]['status'], 'open')
        core.update_diagnosis(p, did, status='resolved', outcome='C2 shorted; replaced; 5.0 V measured, unit boots')
        self.assertEqual(p['diagnosis'][0]['history'][-1]['status'], 'resolved')
        self.assertRaises(ValueError, core.add_diagnosis, p, '', 'low-voltage')
        self.assertRaises(ValueError, core.add_diagnosis, p, 'x', 'low-voltage', ['nope'])
        core.delete_part(p, 'U1')
        self.assertEqual(p['diagnosis'][0]['observations'], [])
        core.validate(p)


class Reports(unittest.TestCase):
    def test_html_and_markdown(self):
        p = ldo_board(); p['name'] = 'Board <script>'
        core.add_connection(p, 'C1:1', 'R1:1', 'inferred', 'AI guess', source='ai')
        core.add_diagnosis(p, 'Intermittent reset', 'low-voltage', hypotheses=['R3 open'], next_check='Unpowered: R3 out of circuit')
        doc, a = report.build(p)
        self.assertTrue(doc.startswith('<!DOCTYPE html>')); self.assertNotIn('<script>', doc); self.assertIn('&lt;script&gt;', doc)
        for h in ('Verified nets', 'Block hypotheses', 'Unverified and rejected records', 'Diagnosis log', 'Independent review', 'not a repair-safety statement'):
            self.assertIn(h, doc)
        self.assertIn('AI guess', doc)
        md, _ = report.build(p, 'md')
        self.assertIn('## Power stages', md); self.assertIn('| U1 | TESTLDO-ADJ |', md)

    def test_export_includes_report_and_analysis(self):
        p = ldo_board()
        with tempfile.TemporaryDirectory() as d:
            core.export(p, d)
            self.assertIn('Power stages', (Path(d) / 'report.html').read_text(encoding='utf-8'))
            self.assertTrue(json.loads((Path(d) / 'analysis.json').read_text(encoding='utf-8'))['ok'])
        report.build(core.load(ROOT / 'examples' / 'demo_board'))


if __name__ == '__main__':
    unittest.main()
