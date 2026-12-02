import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from proofrelay.model import classify, load_fixture, run_suite
from proofrelay.store import connect, create_store, read_report, rerun_stale


FIXTURE = Path(__file__).resolve().parents[1] / 'fixtures' / 'proofrelay'
HAS_RELATE = importlib.util.find_spec('relate') is not None


def evidence_row(claim, check, path, *, changed=False):
    return {
        'claim': claim, 'check': check, 'path': path, 'artifact': path[-1],
        'relationship_types': ['DEPENDS_ON'] * (len(path) - 1),
        'verified_digest': 'old', 'target_digest': 'new' if changed else 'old',
        'verified_snapshot': 'baseline', 'run': f'baseline/{check}',
        'result': 'pass', 'run_manifest': 'manifest-v1', 'target_manifest': 'manifest-v1',
    }


class ReportTest(unittest.TestCase):
    def test_fixture_and_freshness(self):
        _, _, snapshots = load_fixture(FIXTURE)
        baseline, target = snapshots['baseline'], snapshots['target']
        self.assertEqual(set(run_suite(baseline).values()), {'pass'})
        self.assertEqual(run_suite(target)['webhook-route-test'], 'fail')
        self.assertEqual({key for key in baseline if baseline[key] != target[key]}, {'routing.yaml'})
        self.assert_impact(classify('target', [
            evidence_row('checkout-routes', 'checkout-route-test', ['checkout', 'router', 'routing.yaml'], changed=True),
            evidence_row('webhook-routes', 'webhook-route-test', ['webhook', 'router', 'routing.yaml'], changed=True),
            evidence_row('pricing-keeps-tiers', 'pricing-tier-test', ['pricing', 'catalog.json']),
        ]))

    def test_absent_digest_is_indeterminate(self):
        row = evidence_row('pricing-keeps-tiers', 'pricing-tier-test', ['pricing', 'catalog.json'])
        row['target_digest'] = None
        self.assertEqual(classify('target', [row])['claims'][0]['status'], 'unknown')

    def test_selected_checks_only_need_their_own_files(self):
        files = {'routing.yaml': b'route: canary\n'}
        self.assertEqual(run_suite(files, ['checkout-route-test', 'webhook-route-test']), {
            'checkout-route-test': 'pass',
            'webhook-route-test': 'fail',
        })

    @unittest.skipUnless(HAS_RELATE, 'Relate dependency unavailable')
    def test_persist_and_reopen_with_real_relate(self):
        with tempfile.TemporaryDirectory() as directory:
            store = Path(directory) / 'proofrelay.rl'
            create_store(store, FIXTURE)
            self.assertTrue(store.is_file())
            self.assertEqual(read_report(store, 'baseline')['checks_to_rerun'], [])
            self.assert_impact(read_report(store, 'target'))
            changed_fixture = Path(directory) / 'changed-fixture'
            shutil.copytree(FIXTURE, changed_fixture)
            (changed_fixture / 'target' / 'routing.yaml').write_text('route: secondary\n', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'do not match'):
                rerun_stale(store, changed_fixture)
            self.assert_impact(read_report(store, 'target'))
            revalidated = rerun_stale(store, FIXTURE)
            self.assertEqual(revalidated['checks_to_rerun'], [])
            self.assertEqual({item['claim']: item['status'] for item in revalidated['claims']}, {
                'checkout-routes': 'passed_on_target',
                'pricing-keeps-tiers': 'reusable',
                'webhook-routes': 'failed_on_target',
            })
            self.assertEqual(rerun_stale(store, FIXTURE), revalidated)
            self.assertEqual(read_report(store, 'target'), revalidated)
            with self.assertRaisesRegex(ValueError, 'fresh file'):
                create_store(store, FIXTURE)

    def assert_impact(self, report):
        self.assertEqual(report['checks_to_rerun'], ['checkout-route-test', 'webhook-route-test'])
        claims = {item['claim']: item for item in report['claims']}
        self.assertEqual({key: item['status'] for key, item in claims.items()}, {
            'checkout-routes': 'stale', 'pricing-keeps-tiers': 'reusable', 'webhook-routes': 'stale',
        })
        for prefix in ('checkout', 'webhook'):
            path = claims[f'{prefix}-routes']['paths'][0]
            self.assertEqual(path['path'], [prefix, 'router', 'routing.yaml'])
            self.assertEqual(path['relationship_types'], ['DEPENDS_ON', 'DEPENDS_ON'])
            self.assertNotEqual(path['verified_digest'], path['target_digest'])
        control = claims['pricing-keeps-tiers']['paths'][0]
        self.assertEqual(control['path'], ['pricing', 'catalog.json'])
        self.assertEqual(control['verified_digest'], control['target_digest'])


class ManifestTest(unittest.TestCase):
    def test_invalid_manifest_fails_explicitly_with_no_store(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory)
            store = fixture / 'broken.rl'
            for contents in ('{', '[]'):
                with self.subTest(contents=contents):
                    (fixture / 'manifest.json').write_text(contents, encoding='utf-8')
                    result = subprocess.run(
                        [sys.executable, '-m', 'proofrelay', 'demo', '--fixture', str(fixture), '--store', str(store)],
                        capture_output=True, text=True,
                    )
                    self.assertEqual(result.returncode, 1)
                    self.assertIn('proofrelay: Invalid fixture manifest:', result.stderr)
                    self.assertFalse(store.exists())


@unittest.skipUnless(HAS_RELATE, 'Relate dependency unavailable')
class NativeTopologyTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.fixture = self.root / 'fixture'
        shutil.copytree(FIXTURE, self.fixture)
        self.manifest_path = self.fixture / 'manifest.json'
        self.manifest = json.loads(self.manifest_path.read_text(encoding='utf-8'))

    def report(self, name):
        self.manifest_path.write_text(json.dumps(self.manifest), encoding='utf-8')
        store = self.root / f'{name}.rl'
        create_store(store, self.fixture)
        report = read_report(store, 'target')
        claims = {item['claim']: item for item in report['claims']}
        self.assertEqual(set(claims), set(self.manifest['claims']))
        return report, claims

    def test_unresolved_dependency_keeps_checkout_indeterminate(self):
        for sibling in ([], ['catalog.json']):
            with self.subTest(sibling=sibling):
                self.manifest['components']['checkout'] = ['ruter', *sibling]
                report, claims = self.report(f'typo-{len(sibling)}')
                checkout = claims['checkout-routes']
                self.assertEqual(checkout['status'], 'unknown')
                self.assertIn("Unresolved dependency 'ruter' declared by 'checkout'.", checkout['diagnostics'])
                self.assertEqual(report['checks_to_rerun'], ['webhook-route-test'])
                self.assertEqual(claims['pricing-keeps-tiers']['status'], 'reusable')

    def test_missing_component_keeps_claim_visible(self):
        self.manifest['claims']['checkout-routes']['component'] = 'missing-checkout'
        _, claims = self.report('missing-component')
        checkout = claims['checkout-routes']
        self.assertEqual(checkout['status'], 'unknown')
        self.assertIn("Declared component 'missing-checkout' is unavailable.", checkout['diagnostics'])

    def test_long_changed_path_is_stale_or_fails_closed_at_search_limit(self):
        self.manifest['components']['checkout'] = ['catalog.json', 'hop-1']
        for length in (9, 33):
            with self.subTest(length=length):
                hops = [f'hop-{index}' for index in range(1, length)]
                path = ['checkout', *hops, 'routing.yaml']
                self.manifest['components'].update({parent: [child] for parent, child in zip(hops, path[2:])})
                report, claims = self.report(f'path-{length}')
                checkout = claims['checkout-routes']
                paths = {item['artifact']: item for item in checkout['paths']}
                self.assertEqual(paths['catalog.json']['verified_digest'], paths['catalog.json']['target_digest'])
                if length == 9:
                    self.assertEqual(checkout['status'], 'stale')
                    self.assertEqual(paths['routing.yaml']['path'], path)
                    self.assertEqual(paths['routing.yaml']['relationship_types'], ['DEPENDS_ON'] * length)
                    self.assertNotEqual(paths['routing.yaml']['verified_digest'], paths['routing.yaml']['target_digest'])
                    self.assertEqual(report['checks_to_rerun'], ['checkout-route-test', 'webhook-route-test'])
                else:
                    self.assertEqual(checkout['status'], 'unknown')
                    self.assertIn("Could not resolve a bounded evidence path to 'routing.yaml'.", checkout['diagnostics'])
                    self.assertEqual(report['checks_to_rerun'], ['webhook-route-test'])

    def test_reachable_cycle_is_explicit_and_finite(self):
        self.manifest['components']['checkout'] = ['router', 'loop']
        self.manifest['components']['loop'] = ['checkout']
        report, claims = self.report('cycle')
        checkout = claims['checkout-routes']
        self.assertEqual(checkout['status'], 'unknown')
        self.assertIn("Dependency cycle via 'loop' -> 'checkout'.", checkout['diagnostics'])
        self.assertEqual(checkout['paths'][0]['path'], ['checkout', 'router', 'routing.yaml'])
        self.assertEqual(report['checks_to_rerun'], ['webhook-route-test'])

    def test_legacy_topology_requires_rebuild_before_reuse(self):
        store = self.root / 'legacy.rl'
        create_store(store, self.fixture)
        with connect(store) as connection:
            connection.execute('MATCH (snapshot:Snapshot) REMOVE snapshot.topology_recorded')
        report = read_report(store, 'target')
        self.assertEqual({item['status'] for item in report['claims']}, {'unknown'})
        self.assertEqual(report['checks_to_rerun'], [])
        for item in report['claims']:
            self.assertTrue(item['paths'])
            self.assertIn('Rebuild it from the fixture.', ' '.join(item['diagnostics']))
