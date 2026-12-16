"""M4: native KiCad schematic, engineering rule checks, boardview exchange."""
import json, os, tempfile, unittest
from pathlib import Path
from pcb_studio import core, kicad_sch, boardview, netlist
import sys as _sys; _sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))  # noqa: E702
from _verify import verify, add_verified  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
if os.environ.get('PCB_STUDIO_REQUIRE_KICAD') == '1' and not kicad_sch.kicad_cli():
    raise RuntimeError('PCB_STUDIO_REQUIRE_KICAD=1 but kicad-cli was not found')


def board():
    p = core.new_project('m4')
    core.add_part(p, 'U1', 'regulator', 'X1', 'front', .5, .5, ['1', '2', '3'])
    core.add_part(p, 'C1', 'capacitor', '', 'front', .2, .3, ['1', '2'])
    core.add_part(p, 'R1', 'resistor', '', 'front', .8, .3, ['1', '2'])
    for i, (ref, pin) in enumerate([('U1', '1'), ('U1', '2'), ('U1', '3'), ('C1', '1'), ('C1', '2'), ('R1', '1'), ('R1', '2')]):
        core.set_pin_position(p, ref, pin, [.1 + .1 * i, .4])
    ok = lambda a, b: verify(p, core.add_connection(p, a, b, 'visual', 'trace'))
    ok('U1:1', 'C1:1'); ok('U1:2', 'R1:1')
    core.add_connection(p, 'U1:3', 'R1:2', 'inferred', 'guess')
    core.add_connection(p, 'C1:2', 'R1:2', 'visual', 'trace seen')
    return p


class Schematic(unittest.TestCase):
    def test_only_verified_nets_drawn_and_unverified_listed(self):
        p = board()
        text, info = kicad_sch.schematic(p)
        self.assertTrue(text.startswith('(kicad_sch (version 20230121)'))
        self.assertEqual(text.count('(label '), 4)  # 2 nets x 2 pins
        self.assertEqual(sorted(info['unresolved']), ['C1:2', 'R1:2', 'U1:3'])
        self.assertEqual(info['unverified_records'], 2)
        self.assertIn('U1:3 - R1:2: Inferred', text.replace('inferred', 'Inferred'))
        self.assertNotIn('no_connect', text)  # unknown is never drawn as "no connect"
        self.assertEqual(text.count('('), text.count(')'))
        self.assertEqual(text, kicad_sch.schematic(p)[0])  # deterministic UUIDs

    def test_candidate_pin_names_marked(self):
        p = board()
        core.set_identification(p, 'U1', 'LDO-123', package='SOT-23')
        core.apply_pin_names(p, 'U1', [{'pin': '1', 'name': 'VIN'}, {'pin': '2', 'name': 'VOUT'}, {'pin': '3', 'name': 'GND'}])
        self.assertIn('"VIN?"', kicad_sch.schematic(p)[0])
        core.confirm_identification(p, 'U1', 'full marking and package match')
        t = kicad_sch.schematic(p)[0]
        self.assertIn('"VIN"', t); self.assertNotIn('"VIN?"', t); self.assertIn('"LDO-123"', t)

    def test_nets_equal(self):
        self.assertTrue(kicad_sch.nets_equal({'a': ['X:1', 'Y:1']}, {'/N1': ['Y:1', 'X:1']}))
        self.assertFalse(kicad_sch.nets_equal({'a': ['X:1', 'Y:1']}, {'/N1': ['Y:1', 'X:2']}))

    @unittest.skipUnless(kicad_sch.kicad_cli(), 'kicad-cli not installed')
    def test_kicad_round_trip_matches_verified_graph(self):
        for p in (board(), core.load(ROOT / 'examples' / 'demo_board')):
            with tempfile.TemporaryDirectory() as d:
                sch = Path(d) / 't.kicad_sch'; sch.write_text(kicad_sch.schematic(p)[0], encoding='utf-8')
                rt = kicad_sch.round_trip(sch)
            self.assertTrue(kicad_sch.nets_equal(core.graph(p), rt), (core.graph(p), rt))

    def test_contradiction_blocks_schematic(self):
        p = board()
        verify(p, core.add_connection(p, 'C1:1', 'R1:2', 'visual', 'x'))
        core.add_connection(p, 'U1:1', 'R1:2', 'rejected', 'measured open')
        self.assertRaises(ValueError, kicad_sch.schematic, p)


class Boardview(unittest.TestCase):
    def test_export_parse_round_trip(self):
        p = board()
        text, info = boardview.export_brd(p, 'complete')
        self.assertEqual(len(info['parts']), 3); self.assertEqual(len(info['pins']), 7); self.assertTrue(info['complete'])
        bv = boardview.parse_brd(text, info)
        self.assertEqual(bv['pin_identity'], 'manifest')
        self.assertEqual([x['name'] for x in bv['parts']], list(p['parts']))
        self.assertTrue(kicad_sch.nets_equal(bv['nets'], core.graph(p)))  # UNRESOLVED_* nets are single-pin, never merged
        self.assertEqual(sum(1 for x in bv['parts'] for q in x['pins'] if q['net'].startswith('UNRESOLVED_')), 3)
        r = netlist.compare(core.graph(p), bv['nets'], core.endpoints(p))
        self.assertEqual((r['precision'], r['recall'], r['false_joins']), (1.0, 1.0, []))

    def test_demo_board_back_parts_mapped(self):
        p = core.load(ROOT / 'examples' / 'demo_board')
        text, info = boardview.export_brd(p, 'complete')
        self.assertEqual((info['omitted_parts'], info['omitted_pins']), ([], []))
        self.assertEqual(len(info['parts']), len(p['parts']))
        self.assertIsNotNone(info['registration']['rms_px'])

    def test_back_part_without_registration_omitted(self):
        p = board(); core.add_part(p, 'Q1', 'transistor', '', 'back', .5, .5, ['1', '2', '3'])
        _, info = boardview.export_brd(p)
        self.assertEqual(len(info['parts']), 3); self.assertFalse(info['complete'])
        self.assertEqual([o['ref'] for o in info['omitted_parts']], ['Q1'])
        self.assertRaises(ValueError, boardview.export_brd, p, 'complete')

    def test_malformed_input_rejected(self):
        self.assertRaises(ValueError, boardview.parse_brd, 'hello')
        self.assertRaises(ValueError, boardview.parse_brd, 'str_length:\nvar_data:\n0 1 1 0\nParts:\nU1 5 1\nPins:\n1 2 -99 7 GND\nNails:\n')
        self.assertRaises(ValueError, boardview.parse_brd, 'str_length:\nvar_data:\n0 2 0 0\nParts:\nU1 5 0\nPins:\nNails:\n')


class Erc(unittest.TestCase):
    def test_supply_to_ground_severity_follows_identification(self):
        p = board()
        core.set_identification(p, 'U1', 'LDO-123')
        core.apply_pin_names(p, 'U1', [{'pin': '1', 'name': 'VIN'}, {'pin': '2', 'name': 'VOUT'}, {'pin': '3', 'name': 'GND'}])
        verify(p, core.add_connection(p, 'U1:1', 'U1:3', 'visual', 'x'))
        issues = core.erc(p)
        s2g = [i for i in issues if i['code'] == 'supply_to_ground']
        self.assertEqual(s2g[0]['severity'], 'warning')
        self.assertIn('part_pins_joined', {i['code'] for i in issues})
        core.confirm_identification(p, 'U1', 'marking matched')
        self.assertEqual(core.erc(p)[0]['code'], 'supply_to_ground'); self.assertEqual(core.erc(p)[0]['severity'], 'error')

    def test_high_resistance_refused_and_exception_flagged(self):
        p = board()
        cid = core.add_connection(p, 'C1:2', 'U1:3', 'visual', 'trace')
        m = core.add_measurement(p, 'C1:2', 'U1:3', 'resistance', 4.7, 'kΩ', 'unpowered, discharged', 'unpowered')
        self.assertRaises(ValueError, core.set_connection_state, p, cid, 'electrical', 'measured', [m], reviewer='t', path_inspected=True,
                          exception='looks fine')  # 4.7 kΩ is never direct copper, exception or not
        m3 = core.add_measurement(p, 'R1:1', 'U1:2', 'resistance', 4.7, 'Ω', 'unpowered, discharged', 'unpowered')
        c3 = next(e['id'] for e in p['connections'] if {e['a'], e['b']} == {'R1:1', 'U1:2'})
        core.set_connection_state(p, c3, 'visual', 're-check: long thin trace')
        self.assertRaises(ValueError, core.set_connection_state, p, c3, 'electrical', 'measured', [m3], reviewer='t', path_inspected=True)
        core.set_connection_state(p, c3, 'electrical', 'measured', [m3], reviewer='t', path_inspected=True,
                                  exception='120 mm 0.15 mm trace; 2-wire meter, leads not nulled')
        self.assertIn('verified_by_exception', {i['code'] for i in core.erc(p)})
        self.assertEqual([i for i in core.erc(p) if i['code'] == 'verified_by_exception' and 'R1:2' in i['items']], [])

    def test_megaohm_scale(self):
        self.assertEqual(core.OHM_SCALE['MΩ'], 1e6)

    def test_contradiction_reported_not_raised(self):
        p = board()
        verify(p, core.add_connection(p, 'C1:1', 'R1:2', 'visual', 'x'))
        core.add_connection(p, 'U1:1', 'R1:2', 'rejected', 'open')
        self.assertEqual(core.erc(p)[0]['code'], 'contradiction')


class ExportFiles(unittest.TestCase):
    def test_export_writes_schematic_boardview_and_erc(self):
        p = board()
        with tempfile.TemporaryDirectory() as d:
            core.export(p, d)
            for f in ('schematic.kicad_sch', 'boardview.brd', 'erc-report.json'):
                self.assertTrue((Path(d) / f).is_file(), f)
            self.assertIsInstance(json.loads((Path(d) / 'erc-report.json').read_text(encoding='utf-8')), (list, dict))
            self.assertRaises(FileExistsError, core.export, p, d)


if __name__ == '__main__':
    unittest.main()
