import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from proofrelay.render import render_report


ROOT = Path(__file__).resolve().parents[1]


class RenderTest(unittest.TestCase):
    def setUp(self):
        reports = json.loads((ROOT / 'demo/preview.json').read_text(encoding='utf-8'))
        self.reports = tuple(reports[stage] for stage in ('baseline', 'target', 'revalidated'))

    def test_review_shows_typed_paths_and_revalidation(self):
        html = render_report(*self.reports)
        self.assertNotIn('bundled sample reports', html)
        baseline, target, revalidated = (
            html.split(f'<section id="{stage}"', 1)[1].split('</section>', 1)[0]
            for stage in ('baseline', 'target', 'revalidated')
        )
        self.assertEqual(baseline.count('data-status="passed_on_target"'), 3)
        self.assertEqual(target.count('data-status="stale"'), 2)
        self.assertIn('data-status="reusable"', target)
        self.assertIn('routing.yaml', target)
        self.assertIn('DEPENDS_ON', target)
        self.assertIn('Changed digest', target)
        self.assertIn('Checks to rerun', target)
        self.assertIn('target/webhook-route-test', revalidated)
        self.assertIn('data-status="failed_on_target"', revalidated)
        self.assertIn('data-status="passed_on_target"', revalidated)
        self.assertNotIn('Checks to rerun', revalidated)

    def test_report_values_are_escaped(self):
        self.reports[1]['claims'][0]['claim'] = '<script>alert(1)</script>'
        html = render_report(*self.reports)
        self.assertNotIn('<script>', html)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', html)

    def test_incomplete_evidence_shows_escaped_diagnostics(self):
        claim = self.reports[1]['claims'][0]
        claim.update(status='unknown', diagnostics=['Unresolved dependency <router>.'], paths=[])
        html = render_report(*self.reports)
        self.assertIn('Evidence incomplete', html)
        self.assertIn('Unresolved dependency &lt;router&gt;.', html)

    def test_preview_cli_labels_its_source(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'index.html'
            subprocess.run(
                [sys.executable, '-m', 'proofrelay', 'preview', '--output', str(output)],
                cwd=ROOT,
                check=True,
                capture_output=True,
            )
            self.assertIn('bundled sample reports', output.read_text(encoding='utf-8'))

    def test_render_cli_accepts_product_json_shape(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / 'index.html'
            command = [sys.executable, '-m', 'proofrelay', 'render', '--output', str(output)]
            for stage, report in zip(('baseline', 'target', 'revalidated'), self.reports):
                source = root / f'{stage}.json'
                source.write_text(json.dumps(report), encoding='utf-8')
                command.extend((f'--{stage}', str(source)))
            subprocess.run(command, cwd=ROOT, check=True, capture_output=True)
            self.assertEqual(output.read_text(encoding='utf-8'), render_report(*self.reports))
