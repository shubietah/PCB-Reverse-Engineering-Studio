import copy, json, tempfile, unittest
from pathlib import Path
from pcb_studio import core, knowledge
from pcb_studio.knowledge import KnowledgeBase

PACK = Path(__file__).resolve().parent.parent / 'examples' / 'knowledge' / 'example-pack.json'


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.kb = KnowledgeBase(':memory:')
        self.stats = self.kb.import_pack(PACK)

    def tearDown(self):
        self.kb.close()

    def test_import_counts_and_duplicate_guard(self):
        self.assertEqual(self.stats, {'parts': 3, 'pinouts': 5, 'markings': 4, 'sources': 3, 'documents': 2})
        self.assertRaises(ValueError, self.kb.import_pack, PACK)
        self.kb.import_pack(PACK, replace=True)
        self.assertEqual(self.kb.stats()['parts'], 3)
        self.kb.remove_pack('example-fictional')
        self.assertEqual(self.kb.stats(), {'parts': 0, 'pinouts': 0, 'markings': 0, 'sources': 0, 'documents': 0})

    def test_uncited_facts_rejected(self):
        pack = json.loads(PACK.read_text(encoding='utf-8'))
        bad = copy.deepcopy(pack); bad['markings'][0]['source'] = 'nope'
        self.assertRaises(ValueError, KnowledgeBase.validate_pack, bad)
        bad = copy.deepcopy(pack); del bad['sources'][0]['licence']
        self.assertRaises(ValueError, KnowledgeBase.validate_pack, bad)
        bad = copy.deepcopy(pack); bad['parts'][0]['pinouts'][0]['pin_count'] = 5
        self.assertRaises(ValueError, KnowledgeBase.validate_pack, bad)
        bad = copy.deepcopy(pack); bad['format'] = 'other'
        self.assertRaises(ValueError, KnowledgeBase.validate_pack, bad)

    def test_same_marking_different_packages_never_merged(self):
        r = self.kb.lookup_marking('A1')
        self.assertEqual(sorted(c['mpn'] for c in r['candidates']), ['EXAMPLE-DIODE2', 'EXAMPLE-NPN7'])
        r = self.kb.lookup_marking('a 1', package='sot23')
        self.assertEqual([c['mpn'] for c in r['candidates']], ['EXAMPLE-NPN7'])
        self.assertEqual([c['mpn'] for c in r['excluded']], ['EXAMPLE-DIODE2'])
        self.assertTrue(r['candidates'][0]['citation']['title'].startswith('Example SMD marking'))
        self.assertEqual(r['candidates'][0]['citation']['page'], '7')

    def test_ocr_confusions_rank_below_exact(self):
        r = self.kb.lookup_marking('I33')  # OCR read L as I
        self.assertEqual(r['candidates'][0]['mpn'], 'EXAMPLE-LDO100-33')
        self.assertEqual(r['candidates'][0]['match'], 'ocr-variant')
        r = self.kb.lookup_marking('100')
        self.assertEqual(r['candidates'][0]['read_as'], '1O0')
        self.assertIn('1O0', knowledge.ocr_variants('100'))
        self.assertLessEqual(len(knowledge.ocr_variants('0O0O0O0O0O0O', limit=50)), 50)

    def test_pinout_conflict_reported(self):
        po = self.kb.pinouts('EXAMPLE-LDO100-33', 'SOT-23')
        self.assertEqual(len(po['tables']), 2)
        self.assertEqual(po['conflicts'][0]['pins'], ['2', '3'])
        self.assertIn('CONFLICT', self.kb.context_for('L33', 'EXAMPLE-LDO100-33', 'SOT-23'))
        self.assertEqual(self.kb.pinouts('EXAMPLE-LDO100-33', 'SOT-223')['conflicts'], [])

    def test_search_cites_page(self):
        res = self.kb.search('VOUT')
        self.assertEqual(res[0]['citation']['page'], '2')
        self.assertEqual(self.kb.search('   '), [])
        self.assertEqual(self.kb.search('"; DROP TABLE parts; --'), [])

    def test_file_database_persists(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'kb.sqlite'
            with KnowledgeBase(path) as kb:
                kb.import_pack(PACK)
            with KnowledgeBase(path) as kb:
                self.assertEqual(kb.stats()['markings'], 4)
                self.assertEqual(len(kb.packs()[0]['file_sha256']), 64)


class IdentificationTests(unittest.TestCase):
    def setUp(self):
        self.p = core.new_project('id')
        core.add_part(self.p, 'U1', 'regulator', 'L33', 'front', .5, .5, ['1', '2', '3'])
        core.add_part(self.p, 'R1', 'resistor', '', 'front', .2, .5, ['1', '2'])
        with KnowledgeBase(':memory:') as kb:
            kb.import_pack(PACK)
            self.po = kb.pinouts('EXAMPLE-LDO100-33', 'SOT-23')

    def test_candidate_then_confirm(self):
        core.set_identification(self.p, 'U1', 'EXAMPLE-LDO100-33', 'Example', 'SOT-23', [self.po['tables'][0]['citation']], 'knowledgebase')
        c = self.p['parts']['U1']
        self.assertEqual(c['identification']['status'], 'candidate'); self.assertEqual(c['package'], 'SOT-23')
        core.apply_pin_names(self.p, 'U1', self.po['tables'][0]['pins'], self.po['tables'][0]['citation'])
        self.assertEqual(core.pin_label(c, '2'), 'VOUT?')  # unconfirmed
        self.assertRaises(ValueError, core.confirm_identification, self.p, 'U1', '  ')
        core.confirm_identification(self.p, 'U1', 'Full marking L33 + logo + SOT-23 match datasheet rev A')
        self.assertEqual(core.pin_label(c, '2'), 'VOUT')
        self.assertEqual(self.p['connections'], [])  # identification never creates connectivity
        q = core.validate(self.p)
        self.assertEqual(q['parts']['U1']['pin_names']['3']['name'], 'VIN')

    def test_pin_mismatch_and_guards(self):
        self.assertRaises(ValueError, core.apply_pin_names, self.p, 'U1', self.po['tables'][0]['pins'])  # no identification yet
        core.set_identification(self.p, 'R1', 'EXAMPLE-LDO100-33', source='ai')
        self.assertRaises(ValueError, core.apply_pin_names, self.p, 'R1', self.po['tables'][0]['pins'])
        self.assertRaises(ValueError, core.set_identification, self.p, 'R1', 'X', source='magic')
        self.p['parts']['R1']['identification']['status'] = 'confirmed'
        self.assertRaises(ValueError, core.validate, self.p)  # confirmed without evidence

    def test_export_includes_identification(self):
        core.set_identification(self.p, 'U1', 'EXAMPLE-LDO100-33', 'Example', 'SOT-23', source='knowledgebase')
        core.apply_pin_names(self.p, 'U1', self.po['tables'][0]['pins'])
        with tempfile.TemporaryDirectory() as d:
            core.export(self.p, d)
            csv_text = (Path(d) / 'components.csv').read_text(encoding='utf-8-sig')
            self.assertIn('EXAMPLE-LDO100-33,candidate', csv_text)
            self.assertIn('2=VOUT?', csv_text)
            self.assertIn('<footprint>SOT-23</footprint>', (Path(d) / 'verified.net').read_text(encoding='utf-8'))


def _tiny_pdf(text):
    """Minimal one-page PDF with a text object (for extraction tests)."""
    stream = f'BT /F1 12 Tf 72 720 Td ({text}) Tj ET'.encode()
    objs = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
            b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>',
            b'<< /Length %d >>\nstream\n' % len(stream) + stream + b'\nendstream', b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    out = bytearray(b'%PDF-1.4\n'); offs = []
    for i, o in enumerate(objs, 1):
        offs.append(len(out)); out += b'%d 0 obj\n' % i + o + b'\nendobj\n'
    x = len(out); out += b'xref\n0 %d\n0000000000 65535 f \n' % (len(objs) + 1) + b''.join(b'%010d 00000 n \n' % o for o in offs)
    out += b'trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % (len(objs) + 1, x)
    return bytes(out)


try:
    import pypdf  # noqa: F401
    HAVE_PYPDF = True
except ImportError:
    HAVE_PYPDF = False


@unittest.skipUnless(HAVE_PYPDF, 'pypdf not installed (optional)')
class PdfTests(unittest.TestCase):
    def test_pdf_pages_become_searchable_documents(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / 'ds.pdf'; f.write_bytes(_tiny_pdf('Pin 4 FB feedback input'))
            docs = knowledge.pdf_to_documents(f, 'ds1')
            self.assertEqual(docs[0]['page'], '1')
            pack = {'format': knowledge.PACK_FORMAT, 'version': 1, 'id': 'pdf-test', 'sources': [{'id': 'ds1', 'title': 'Test datasheet', 'licence': 'test'}], 'documents': docs}
            with KnowledgeBase(':memory:') as kb:
                kb.import_pack(pack)
                self.assertEqual(kb.search('feedback')[0]['citation']['title'], 'Test datasheet')


if __name__ == '__main__':
    unittest.main()
