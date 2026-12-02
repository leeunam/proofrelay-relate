import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from proofrelay.git_snapshot import load_commits
from proofrelay.store import connect, create_store


FIXTURE = Path(__file__).resolve().parents[1] / 'fixtures' / 'proofrelay'
HAS_RELATE = importlib.util.find_spec('relate') is not None


@unittest.skipUnless(shutil.which('git'), 'Git unavailable')
class GitHandoffTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.repo = self.root / 'service'
        self.store = self.root / 'handoff.rl'
        self.env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
        self.env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull)
        subprocess.run([sys.executable, str(FIXTURE / 'create_git_fixture.py'), str(self.repo)], check=True)

    def git(self, *args):
        return subprocess.check_output(
            ['git', '-C', str(self.repo), '-c', 'user.name=ProofRelay Test',
             '-c', 'user.email=test@example.invalid', *args],
            env=self.env,
        ).decode().strip()

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, '-m', 'proofrelay', *args, '--store', str(self.store)],
            capture_output=True, text=True, env=self.env,
        )

    def handoff(self, source='HEAD^', target='HEAD', *, revalidate=False):
        args = ('--revalidate',) if revalidate else ()
        return self.cli('git-handoff', '--repo', str(self.repo), f'--source={source}', f'--target={target}', *args)

    def dirty_worktree(self):
        routing = self.repo / 'routing.yaml'
        routing.write_bytes(b'route: staged\n')
        self.git('add', 'routing.yaml')
        routing.write_bytes(b'route: unstaged\n')
        (self.repo / 'manifest.json').write_bytes(b'invalid worktree manifest')

    def test_reader_ignores_worktree_index_filters_and_hooks(self):
        attributes = 'routing.yaml filter=marker\n'
        (self.repo / '.gitattributes').write_text(attributes, encoding='utf-8')
        self.git('add', '.gitattributes')
        self.git('commit', '--quiet', '-m', 'Configure a checkout filter')
        source, target = self.git('rev-parse', 'HEAD~2'), self.git('rev-parse', 'HEAD')
        marker = 'touch executed; cat'
        hook = self.repo / '.git' / 'hooks' / 'post-checkout'
        hook.parent.mkdir(exist_ok=True)
        hook.write_text(f'#!/bin/sh\n{marker}\n', encoding='utf-8')
        hook.chmod(0o755)
        self.dirty_worktree()
        self.git('config', 'filter.marker.clean', 'cat')
        self.git('config', 'filter.marker.smudge', marker)
        self.git('config', 'filter.marker.required', 'true')
        before = self.git('status', '--porcelain')
        _, manifest_ids, snapshots, commits = load_commits(self.repo, source[:12], 'HEAD', 'manifest.json')
        self.assertEqual(commits, {'baseline': source, 'target': target})
        self.assertEqual(manifest_ids['baseline'], manifest_ids['target'])
        for name, snapshot in snapshots.items():
            for artifact, content in snapshot.items():
                self.assertEqual(content, (FIXTURE / name / artifact).read_bytes())
        self.assertEqual(self.git('status', '--porcelain'), before)
        self.assertFalse((self.repo / 'executed').exists())

    def test_invalid_revision_missing_file_and_symlink_have_diagnostics(self):
        for revision in ('missing-revision', '--help'):
            with self.subTest(revision=revision):
                result = self.handoff(target=revision)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn(f'Could not resolve revision {revision!r}', result.stderr)
        self.git('rm', 'routing.yaml')
        self.git('commit', '--quiet', '-m', 'Remove routing')
        result = self.handoff()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(f"Missing file 'routing.yaml' in commit {self.git('rev-parse', 'HEAD')}", result.stderr)
        (self.repo / 'routing.yaml').symlink_to('catalog.json')
        self.git('add', 'routing.yaml')
        self.git('commit', '--quiet', '-m', 'Link routing')
        result = self.handoff(source='HEAD~2')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("Expected a regular committed file at 'routing.yaml'", result.stderr)
        (self.repo / 'manifest.json').write_text('{', encoding='utf-8')
        self.git('add', 'manifest.json')
        self.git('commit', '--quiet', '-m', 'Break manifest')
        result = self.handoff(source='HEAD~3')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('Invalid fixture manifest:', result.stderr)
        self.assertIn(self.git('rev-parse', 'HEAD'), result.stderr)
        self.assertFalse(self.store.exists())

    def test_invalid_baseline_check_input_has_a_diagnostic(self):
        (self.repo / 'catalog.json').write_text('null', encoding='utf-8')
        self.git('add', 'catalog.json')
        self.git('commit', '--quiet', '-m', 'Break catalog')
        result = self.handoff(source='HEAD', target='HEAD^')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("Invalid input 'catalog.json' for check 'pricing-tier-test'", result.stderr)
        self.assertFalse(self.store.exists())

    @unittest.skipUnless(HAS_RELATE, 'Relate dependency unavailable')
    def test_cli_persists_commits_paths_and_digests(self):
        self.dirty_worktree()
        completed = self.handoff(source=self.git('rev-parse', '--short', 'HEAD^'), revalidate=True)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        report = json.loads(completed.stdout)
        self.assertEqual(report['source_commit'], self.git('rev-parse', 'HEAD^'))
        self.assertEqual(report['target_commit'], self.git('rev-parse', 'HEAD'))
        baseline = self.cli('report', '--snapshot', 'baseline')
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        baseline_claims = {item['claim']: item for item in json.loads(baseline.stdout)['claims']}
        self.assertEqual(report['checks_to_rerun'], [])
        package = FIXTURE.parents[1] / 'src' / 'proofrelay'
        digests = {
            'manifest_sha256': sha256((FIXTURE / 'manifest.json').read_bytes()).hexdigest(),
            'test_sha256': sha256((package / 'verifier.py').read_bytes()).hexdigest(),
            'service_sha256': sha256((package / 'synthetic_service.py').read_bytes()).hexdigest(),
        }
        for claim, status, snapshot, result, path in (
            ('checkout-routes', 'passed_on_target', 'target', 'pass', ['checkout', 'router', 'routing.yaml']),
            ('webhook-routes', 'failed_on_target', 'target', 'fail', ['webhook', 'router', 'routing.yaml']),
            ('pricing-keeps-tiers', 'reusable', 'baseline', 'pass', ['pricing', 'catalog.json']),
        ):
            item = next(item for item in report['claims'] if item['claim'] == claim)
            self.assertEqual(item['status'], status)
            current = baseline_claims[claim]
            self.assertEqual(current['status'], 'passed_on_target')
            self.assertEqual(current['execution'], {
                **digests, 'commit_sha': report['source_commit'], 'result': 'pass', 'input_artifact': path[-1],
                'input_sha256': sha256((FIXTURE / 'baseline' / path[-1]).read_bytes()).hexdigest(),
            })
            verified = sha256((FIXTURE / snapshot / path[-1]).read_bytes()).hexdigest()
            self.assertEqual(item['execution'], {
                **digests, 'commit_sha': report['target_commit' if snapshot == 'target' else 'source_commit'],
                'result': result, 'input_artifact': path[-1], 'input_sha256': verified,
            })
            self.assertEqual(item['paths'], [{
                'artifact': path[-1],
                'path': path,
                'relationship_types': ['DEPENDS_ON'] * (len(path) - 1),
                'verified_digest': verified,
                'target_digest': sha256((FIXTURE / 'target' / path[-1]).read_bytes()).hexdigest(),
            }])
        shutil.rmtree(self.repo)
        reopened = self.cli('report')
        self.assertEqual(reopened.returncode, 0, reopened.stderr)
        self.assertEqual(reopened.stdout, completed.stdout)

    @unittest.skipUnless(HAS_RELATE, 'Relate dependency unavailable')
    def test_legacy_git_runs_require_a_rebuilt_handoff(self):
        create_store(self.store, FIXTURE)
        with connect(self.store) as connection:
            for snapshot, revision in (('baseline', 'HEAD^'), ('target', 'HEAD')):
                connection.execute('''
                    MATCH (snapshot:Snapshot {id: $snapshot})
                    SET snapshot.commit_sha = $commit
                ''', {'snapshot': snapshot, 'commit': self.git('rev-parse', revision)})
        for snapshot in ('baseline', 'target'):
            reopened = self.cli('report', '--snapshot', snapshot)
            self.assertEqual(reopened.returncode, 0, reopened.stderr)
            report = json.loads(reopened.stdout)
            self.assertEqual(report['checks_to_rerun'], [])
            self.assertEqual({item['status'] for item in report['claims']}, {'unknown'})
            for item in report['claims']:
                self.assertTrue(item['paths'])
                self.assertNotIn('execution', item)
                self.assertIn('Rebuild the Git handoff', ' '.join(item['diagnostics']))

    @unittest.skipUnless(HAS_RELATE, 'Relate dependency unavailable')
    def test_missing_verifier_digests_block_reuse(self):
        completed = self.handoff()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(completed.stdout)['checks_to_rerun'], [
            'checkout-route-test', 'webhook-route-test',
        ])
        with connect(self.store) as connection:
            connection.execute('''
                MATCH (run:Run {id: 'baseline/pricing-tier-test'})
                REMOVE run.test_sha256
            ''')
            connection.execute('''
                MATCH (run:Run {id: 'baseline/checkout-route-test'})
                REMOVE run.service_sha256
            ''')
        reopened = self.cli('report')
        self.assertEqual(reopened.returncode, 0, reopened.stderr)
        claims = {item['claim']: item for item in json.loads(reopened.stdout)['claims']}
        for name in ('pricing-keeps-tiers', 'checkout-routes'):
            self.assertEqual(claims[name]['status'], 'unknown')
            self.assertNotIn('execution', claims[name])
            self.assertIn('Rebuild the Git handoff', ' '.join(claims[name]['diagnostics']))
        self.assertEqual(claims['webhook-routes']['status'], 'stale')

    @unittest.skipUnless(HAS_RELATE, 'Relate dependency unavailable')
    def test_git_code_and_commands_are_inert(self):
        marker = self.root / 'executed'
        (self.repo / 'synthetic_service.py').write_text(
            f'from pathlib import Path\nPath({str(marker)!r}).touch()\n', encoding='utf-8',
        )
        (self.repo / 'routing.yaml').write_text(f'touch "{marker}"\n', encoding='utf-8')
        self.git('add', 'synthetic_service.py', 'routing.yaml')
        self.git('commit', '--quiet', '-m', 'Add untrusted code and command')
        completed = self.handoff(source='HEAD~2', revalidate=True)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertFalse(marker.exists())
        claims = {item['claim']: item for item in json.loads(completed.stdout)['claims']}
        self.assertEqual(claims['checkout-routes']['status'], 'failed_on_target')
        self.assertEqual(claims['webhook-routes']['status'], 'failed_on_target')
        self.assertEqual(claims['pricing-keeps-tiers']['status'], 'reusable')

    @unittest.skipUnless(HAS_RELATE, 'Relate dependency unavailable')
    def test_a_different_committed_manifest_makes_coverage_indeterminate(self):
        manifest = self.repo / 'manifest.json'
        manifest.write_bytes(manifest.read_bytes() + b'\n')
        self.git('add', 'manifest.json')
        self.git('commit', '--quiet', '-m', 'Change manifest bytes')
        completed = self.handoff(source='HEAD~2')
        self.assertEqual(completed.returncode, 0, completed.stderr)
        claims = json.loads(completed.stdout)['claims']
        self.assertEqual({item['status'] for item in claims}, {'unknown'})
        for item in claims:
            self.assertIn('The commits declare different manifests.', ' '.join(item['diagnostics']))

    @unittest.skipUnless(HAS_RELATE, 'Relate dependency unavailable')
    def test_matching_unreviewed_manifests_do_not_run_checks(self):
        manifest = self.repo / 'manifest.json'
        value = json.loads(manifest.read_bytes())
        value['command'] = 'touch executed'
        manifest.write_text(json.dumps(value), encoding='utf-8')
        (self.repo / 'catalog.json').write_text('null', encoding='utf-8')
        self.git('add', 'manifest.json', 'catalog.json')
        self.git('commit', '--quiet', '-m', 'Use unreviewed manifest and invalid catalog')
        (self.repo / 'routing.yaml').write_text('route: primary\n', encoding='utf-8')
        self.git('add', 'routing.yaml')
        self.git('commit', '--quiet', '-m', 'Change route')
        completed = self.handoff(revalidate=True)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        for item in json.loads(completed.stdout)['claims']:
            self.assertEqual(item['status'], 'unknown')
            self.assertIsNone(item['run'])
            self.assertIn('outside the reviewed synthetic fixture', ' '.join(item['diagnostics']))
        self.assertFalse((self.repo / 'executed').exists())
