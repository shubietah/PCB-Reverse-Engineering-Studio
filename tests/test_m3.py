"""M3: safe measurement records, verification queue, CAD comparison, instrument import, visible copper."""
import json, tempfile, unittest
from pathlib import Path
from pcb_studio import core, netlist, instruments
import sys as _sys; _sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))  # noqa: E702
from _verify import verify, add_verified  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
try:
    import cv2, numpy  # noqa: F401
    HAVE_CV = True
except ImportError:
    HAVE_CV = False


def project():
    p = core.new_project('m3')
    for r in ('R1', 'U1', 'C1'):
        core.add_part(p, r, 'x', '', 'front', .3, .3, ['1', '2'])
    return p


class MeasurementSafety(unittest.TestCase):
    def test_resistance_on_powered_board_refused(self):
        p = project()
        for mode in core.UNPOWERED_ONLY:
            self.assertRaises(ValueError, core.add_measurement, p, 'R1:1', 'U1:1', mode, 1, 'ohm', 'probe', 'powered')
        core.add_measurement(p, 'R1:1', 'U1:1', 'voltage', 3.3, 'V', 'probe to GND', 'powered', 'DMM')
        self.assertRaises(ValueError, core.add_measurement, p, 'R1:1', 'U1:1', 'resistance', 1, 'ohm', 'x', 'maybe')

    def test_verification_needs_unpowered_reading_for_same_pair(self):
        p = project()
        cid = core.add_connection(p, 'R1:1', 'U1:1', 'visual', 'trace seen')
        unknown = core.add_measurement(p, 'R1:1', 'U1:1', 'resistance', 0.2, 'ohm', 'old record')
        other = core.add_measurement(p, 'R1:2', 'U1:1', 'resistance', 0.2, 'ohm', 'x', 'unpowered')
        self.assertRaises(ValueError, core.set_connection_state, p, cid, 'electrical', 'ok', [unknown])
        self.assertRaises(ValueError, core.set_connection_state, p, cid, 'electrical', 'ok', [other])
        good = core.add_measurement(p, 'U1:1', 'R1:1', 'resistance', 0.2, 'ohm', 'discharged, 2-wire', 'unpowered', 'Meter X')
        self.assertRaises(ValueError, core.set_connection_state, p, cid, 'electrical', 'ok', [good])  # no reviewer / inspection
        core.set_connection_state(p, cid, 'electrical', '0.2 ohm unpowered + continuous trace inspected', [good], reviewer='tech', path_inspected=True)
        self.assertEqual(core.find_connection(p, cid)['history'][-1]['measurements'], [good])
        self.assertEqual(core.validate(p)['measurements'][-1]['instrument'], 'Meter X')

    def test_v4_measurements_migrate_without_guessing_power_state(self):
        p = core.validate(json.loads((ROOT / 'tests' / 'fixtures' / 'v1_project.json').read_text(encoding='utf-8')))
        p2 = json.loads(json.dumps(p)); p2['version'] = 4
        p2['measurements'] = [{'id': 'm1', 'a': 'C1:1', 'b': 'U1:1', 'mode': 'resistance', 'value': 1.0, 'unit': 'ohm', 'conditions': 'Unpowered; meter: X', 'created': None}]
        for k in ('power_state', 'instrument', 'source', 'raw'):
            p2['measurements'][0].pop(k, None)
        m = core.validate(p2)['measurements'][0]
        self.assertEqual((m['power_state'], m['source']), ('unknown', 'manual'))


class Queue(unittest.TestCase):
    def test_order_and_contradiction_first(self):
        p = project()
        core.add_connection(p, 'R1:1', 'U1:1', 'inferred', 'guess')
        core.add_connection(p, 'R1:2', 'U1:2', 'visual', 'trace', 'vision')
        core.add_connection(p, 'C1:1', 'U1:2', 'unknown', 'unclear')
        kinds = [(i['kind'], i.get('state')) for i in core.verification_queue(p)]
        self.assertEqual(kinds[:3], [('connection', 'visual'), ('connection', 'unknown'), ('connection', 'inferred')])
        self.assertEqual(kinds[3:], [])  # no located pins -> no unresolved-pin items
        add_verified(p, 'R1:1', 'C1:2'); add_verified(p, 'C1:2', 'U1:1')
        core.set_connection_state(p, core.add_connection(p, 'C1:1', 'C1:2', 'visual', 'x'), 'visual', 'x')
        core.add_connection(p, 'R1:1', 'U1:2', 'rejected', 'open circuit')
        add_verified(p, 'U1:1', 'U1:2')
        q = core.verification_queue(p)
        self.assertEqual(q[0]['kind'], 'contradiction')
        self.assertIn('unpowered', q[1]['check'])


class Cad(unittest.TestCase):
    def test_demo_against_cad_fixture(self):
        p = core.load(ROOT / 'examples' / 'demo_board')
        cad = netlist.parse((ROOT / 'examples' / 'demo_board' / 'demo-cad.net').read_text(encoding='utf-8'))
        self.assertEqual(cad['GND'], ['C1:2', 'R1:2', 'U1:3'])
        r = netlist.compare(core.graph(p), cad, core.endpoints(p))
        self.assertEqual((r['precision'], r['true_pairs'], r['pairs_cad']), (1.0, 1, 5))
        self.assertEqual(r['false_joins'], [])
        self.assertEqual(len(r['splits']), 2)

    def test_false_join_detected_and_xml_round_trip(self):
        p = project()
        add_verified(p, 'R1:1', 'U1:1'); add_verified(p, 'U1:1', 'C1:1')
        with tempfile.TemporaryDirectory() as d:
            core.export(p, d)
            ours = netlist.parse((Path(d) / 'verified.net').read_text(encoding='utf-8'))
        self.assertEqual(list(ours.values()), [['C1:1', 'R1:1', 'U1:1']])
        cad = {'A': ['R1:1', 'U1:1'], 'B': ['C1:1', 'R1:2']}
        r = netlist.compare(core.graph(p), cad, core.endpoints(p))
        self.assertEqual(len(r['false_joins']), 1)
        self.assertAlmostEqual(r['precision'], 1 / 3)

    def test_hostile_inputs(self):
        self.assertRaises(ValueError, netlist.parse, '(export (nets (net (code 1)')
        self.assertRaises(ValueError, netlist.parse, '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><export/>')
        self.assertRaises(ValueError, netlist.parse, '(' * 100 + ')' * 100)


class Instruments(unittest.TestCase):
    def test_header_csv_with_overload_rows(self):
        data = 'Time,Reading,Unit,Function\n12:00:01,0.213,Ω,RES\n12:00:02,OL,Ω,RES\n12:00:03,3.301,V,DCV\n'
        r = instruments.parse_csv(data)
        self.assertEqual(r['skipped'], 1)
        self.assertEqual([(x['value'], x['mode']) for x in r['rows']], [(0.213, 'resistance'), (3.301, 'voltage')])
        self.assertEqual(len(r['sha256']), 64)

    def test_semicolon_decimal_comma_and_headerless(self):
        r = instruments.parse_csv('Zeit;Messwert;Einheit\n1;0,47;kΩ\n2;1,2e-3;A\n')
        self.assertEqual([x['value'] for x in r['rows']], [0.47, 0.0012])
        self.assertEqual(r['rows'][0]['unit'], 'kΩ')
        r = instruments.parse_csv('0.5\n0.7 mV\n---\n')
        self.assertEqual([(x['value'], x['unit']) for x in r['rows']], [(0.5, ''), (0.7, 'mV')])
        self.assertEqual(r['skipped'], 1)
        self.assertRaises(ValueError, instruments.parse_csv, '\n\n')


@unittest.skipUnless(HAVE_CV, 'OpenCV not installed (optional)')
class VisibleCopper(unittest.TestCase):
    def test_held_out_synthetic_links(self):
        from pcb_studio import copper
        r = copper.evaluate(range(2000, 2012))  # held out; tuning used seeds 0-14
        self.assertGreaterEqual(r['precision'], 0.9, r)
        self.assertGreaterEqual(r['recall'], 0.7, r)


if __name__ == '__main__':
    unittest.main()
