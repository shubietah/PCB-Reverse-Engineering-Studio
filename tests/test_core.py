import unittest,tempfile,json
from pathlib import Path
from pcb_studio import core,ai
import sys as _sys; _sys.path.insert(0, str(__import__('pathlib').Path(__file__).resolve().parent))  # noqa: E702
from _verify import verify, add_verified  # noqa: E402
class Tests(unittest.TestCase):
 def setUp(self):
  self.p=core.new_project('Test <board>')
  for r in ['R1','U1','C1']:core.add_part(self.p,r,'unknown','', 'front',.2,.3,['1','2'])
 def test_candidate_excluded(self):
  core.add_connection(self.p,'R1:1','U1:1','visual','visible candidate');self.assertEqual(core.graph(self.p),{})
 def test_transitive(self):
  add_verified(self.p, 'R1:1', 'U1:1');add_verified(self.p, 'U1:1', 'C1:1');self.assertEqual(len(next(iter(core.graph(self.p).values()))),3)
 def test_conflict(self):
  self.test_transitive();core.add_connection(self.p,'C1:1','R1:1','rejected','conflict');self.assertRaises(ValueError,core.graph,self.p)
 def test_export(self):
  self.test_transitive();core.add_connection(self.p,'C1:2','U1:2','inferred','guess');
  with tempfile.TemporaryDirectory() as f:
   core.save(self.p,f);self.assertEqual(core.load(f),self.p);core.export(self.p,f);d=json.loads((Path(f)/'verified-netlist.json').read_text());self.assertIn('C1:2',d['unconnected_or_unresolved']);self.assertIn('&lt;board&gt;',(Path(f)/'schematic.svg').read_text());self.assertTrue((Path(f)/'verified.net').is_file())
 def test_invalid(self):
  self.assertRaises(ValueError,core.add_connection,self.p,'R1:1','Z1:1','electrical','checked');self.assertRaises(ValueError,core.add_measurement,self.p,'R1:1','R1:2','voltage',float('nan'),'V','test')
 def test_handover(self):
  with tempfile.TemporaryDirectory() as f:ai.handover(self.p,f,'check');self.assertIn('never', (Path(f)/'AGENT_TASK.md').read_text().lower())
if __name__=='__main__':unittest.main()
