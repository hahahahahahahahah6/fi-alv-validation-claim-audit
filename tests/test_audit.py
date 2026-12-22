import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from fi_alv_validation_claim_audit.audit import audit, claims, evidence, prose


class AuditTests(unittest.TestCase):
    def test_claims(self):
        for subject in ('Finnish ALV', 'Finland ALV', 'FI ALV', 'fi.alv', 'ALV nro', 'Arvonlisaveronumero', 'Finnish VAT number', 'Finland VAT number'):
            with self.subTest(subject=subject):
                self.assertEqual(claims('We validate ' + subject), (True, False))
                self.assertEqual(claims(subject + ' is verified'), (True, False))
                self.assertEqual(claims('We do not check ' + subject), (False, True))
        for text in ('We validate ALV', 'We check VAT number'):
            self.assertEqual(claims(text), (False, False))
        self.assertEqual(claims(prose('```\nvalidate Finnish ALV\n```\n~~~\ncheck FI ALV\n~~~')), (False, False))

    def test_evidence(self):
        for source in ('import stdnum.fi.alv\nstdnum.fi.alv.validate(x)', 'import stdnum.fi.alv as c\nc.is_valid(x)', 'from stdnum.fi import alv as c\nc.validate(x)', 'from stdnum.fi.alv import validate as v\nv(x)', 'validate_fi_alv(x)', 'is_valid_finnish_alv(x)', 'check_finland_alv(x)'):
            self.assertTrue(evidence(source), source)
        for source in ('validate_alv(x)', 'from stdnum.fi.alv import validate\nvalidate = other\nvalidate(x)', 'from stdnum.fi import alv as c\nc = other\nc.validate(x)', 'broken !'):
            self.assertFalse(evidence(source), source)
        for module in ('stdnum.fi.hetu', 'stdnum.fi.ytunnus', 'stdnum.de.vat'):
            for source in (f'import {module}\n{module}.validate(x)', f'import {module} as c\nc.is_valid(x)', f'from {module} import validate as validate_fi_alv\nvalidate_fi_alv(x)'):
                self.assertFalse(evidence(source), source)

    def test_findings_and_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'README.md').write_text('We validate Finnish ALV.\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'HIGH')
            (root / 'tests').mkdir()
            (root / 'tests/test_sample.py').write_text('from stdnum.fi.alv import validate\nvalidate(x)\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'MEDIUM')
            cmd = [sys.executable, '-m', 'fi_alv_validation_claim_audit', 'audit', temp]
            env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTHONDONTWRITEBYTECODE='1')
            def run(*args):
                return subprocess.run(cmd + list(args), env=env, text=True, capture_output=True)
            finding = 'documented-fi-alv-validation-claim-false'
            self.assertEqual(run().returncode, 2)
            self.assertEqual(run('--fail-on', finding).returncode, 1)
            self.assertEqual(run('--ignore', finding).returncode, 0)
            self.assertEqual(json.loads(run('--json', '--verbose').stdout)['findings'][0]['id'], finding)
            (root / 'README.md').write_text('It does not validate Finnish ALV.\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'MEDIUM')
            (root / 'app.py').write_text('from stdnum.fi.alv import is_valid\nis_valid(x)\n')
            self.assertEqual(audit(root)['findings'][0]['id'], 'documented-no-fi-alv-validation-claim-false')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'HIGH')
            (root / 'README.md').write_text('We check Finnish ALV.\n')
            self.assertFalse(audit(root)['findings'])
            self.assertEqual(run('--bad').returncode, 1)
            self.assertEqual(subprocess.run(cmd[:-1] + [str(root / 'missing')], env=env, capture_output=True).returncode, 1)

    def test_self_audit_and_version(self):
        self.assertFalse(audit(ROOT)['findings'])
        self.assertEqual(claims(prose((ROOT / 'README.md').read_text())), (False, False))
        env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTHONDONTWRITEBYTECODE='1')
        result = subprocess.run([sys.executable, '-m', 'fi_alv_validation_claim_audit', '--version'], env=env, text=True, capture_output=True)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, '0.1.0'))
        for args in (['audit', str(ROOT)], [str(ROOT)]):
            result = subprocess.run([sys.executable, '-m', 'fi_alv_validation_claim_audit'] + args, env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


@unittest.skipUnless(importlib.util.find_spec('stdnum'), 'python-stdnum not installed')
class LiveFacts(unittest.TestCase):
    def test_interface(self):
        import pkgutil
        import stdnum.fi
        from stdnum.fi import alv
        self.assertEqual({m.name for m in pkgutil.iter_modules(stdnum.fi.__path__)}, {'alv', 'associationid', 'hetu', 'veronumero', 'ytunnus'})
        for name in ('compact', 'checksum', 'validate', 'is_valid'):
            self.assertTrue(callable(getattr(alv, name)))
        for name in ('format', 'calc_check_digit', 'calc_check_digits', 'info', 'split', 'mask', 'get_type'):
            self.assertFalse(hasattr(alv, name))

    def test_values(self):
        from stdnum.fi import alv
        for value in ('FI 20774740', '20774740', 'FI20774740', 'fi20774740', '2077 4740', '2077-4740', 'FI-20774740', '  FI20774740  ', '２０７７４７４０'):
            with self.subTest(value=value):
                self.assertEqual(alv.compact(value), '20774740')
                self.assertEqual(alv.validate(value), '20774740')
                self.assertTrue(alv.is_valid(value))
        self.assertEqual(alv.validate('00000000'), '00000000')
        self.assertEqual(alv.compact('2077.4740'), '2077.4740')
        for value in ('', '2077474', '207747400', '20774740'):
            self.assertEqual(alv.checksum(value), 0)
        self.assertEqual(alv.checksum('20774741'), 1)

    def test_errors(self):
        from stdnum.fi import alv
        from stdnum.exceptions import InvalidFormat, InvalidLength, InvalidChecksum
        for error, values in ((InvalidFormat, ('', 'FI', '2077474A', 'FI FI20774740', 'ＦＩ20774740', '20774740FI', '2077.4740', '12A')), (InvalidLength, ('2077474', '207747400')), (InvalidChecksum, ('FI20774741', '12345679'))):
            for value in values:
                with self.subTest(value=value):
                    with self.assertRaises(error):
                        alv.validate(value)
                    self.assertFalse(alv.is_valid(value))
