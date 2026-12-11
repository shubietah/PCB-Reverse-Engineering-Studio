"""M8: command-line entry points used by installers, bundled-resource lookup and packaging metadata."""
import io, json, os, re, subprocess, sys, unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock
from pcb_studio import __version__, cli, resources

ROOT = Path(__file__).resolve().parent.parent


class Resources(unittest.TestCase):
    def test_source_root_has_docs(self):
        self.assertEqual(resources.root(), ROOT)
        self.assertTrue(resources.doc('AI_ENGINEERING_PROTOCOL.md').is_file())

    def test_frozen_root_uses_bundle_dir(self):
        with mock.patch.object(sys, '_MEIPASS', '/opt/pcb-studio/_internal', create=True):
            self.assertEqual(resources.root(), Path('/opt/pcb-studio/_internal'))


class SetupReport(unittest.TestCase):
    def test_install_kind_and_release_link(self):
        from pcb_studio import setup
        self.assertIn('source checkout', setup.install_kind())
        with mock.patch.object(sys, 'frozen', True, create=True):
            self.assertIn('installed build', setup.install_kind())
        self.assertTrue(any('releases' in u and 'PCB-Reverse' in u for u in setup.LINKS.values()))
        self.assertIn('Installation:', setup.environment_report())


class Cli(unittest.TestCase):
    def test_version(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli.main(['--version']), 0)
        self.assertEqual(out.getvalue().strip(), __version__)

    def test_selftest_passes(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli.main(['--selftest']), 0)
        self.assertIn('SELFTEST PASSED', out.getvalue())

    def test_selftest_reports_failure(self):
        out = io.StringIO()
        with mock.patch('pcb_studio.core.graph', return_value={}), redirect_stdout(out):
            self.assertEqual(cli.main(['--selftest']), 1)
        self.assertIn('SELFTEST FAILED', out.getvalue())

    def test_module_entry_point(self):
        r = subprocess.run([sys.executable, '-m', 'pcb_studio', '--version'], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, __version__))

    @unittest.skipUnless(os.environ.get('DISPLAY') or os.environ.get('PCB_STUDIO_REQUIRE_GUI'), 'no display')
    def test_gui_smoke(self):
        r = subprocess.run([sys.executable, '-m', 'pcb_studio', '--gui-smoke', '0.5'], cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout.strip().splitlines()[-1])['gui'], 'ok')


class Packaging(unittest.TestCase):
    def test_spec_bundles_docs_and_both_executables(self):
        spec = (ROOT / 'packaging' / 'pcb-studio.spec').read_text()
        for needle in ("'docs'", "'examples'", 'LICENSE', "name='pcb-studio'", "name='pcb-studio-cli'"):
            self.assertIn(needle, spec)

    def test_installer_is_per_user_with_uninstaller(self):
        iss = (ROOT / 'packaging' / 'installer.iss').read_text()
        self.assertIn('PrivilegesRequired=lowest', iss)
        self.assertRegex(iss, r'Uninstallable|UninstallDisplayIcon')

    def test_build_pins_tools_and_never_bundles_weights(self):
        req = (ROOT / 'requirements-build.txt').read_text()
        self.assertRegex(req, r'pyinstaller==\d')
        self.assertIn('opencv-python-headless', (ROOT / 'requirements-vision.txt').read_text())
        spec = (ROOT / 'packaging' / 'pcb-studio.spec').read_text()
        self.assertIsNone(re.search(r'\.(gguf|onnx|safetensors|pt)\b', spec))


if __name__ == '__main__':
    unittest.main()
