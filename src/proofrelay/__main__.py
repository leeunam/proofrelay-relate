"""Run the local ProofRelay evidence handoff demo."""

import argparse
import json
from pathlib import Path

from .git_snapshot import load_commits
from .render import render_report
from .store import create_store, persist_snapshots, read_report, rerun_stale


DEFAULT_FIXTURE = Path('fixtures/proofrelay')
STAGES = ('baseline', 'target', 'revalidated')


def load_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def main():
    parser = argparse.ArgumentParser(
        prog='proofrelay',
        description=__doc__,
        epilog='Smoke example: PYTHONPATH=src python3 -m proofrelay demo --store /tmp/proofrelay.rl',
    )
    commands = parser.add_subparsers(dest='command', required=True)
    demo = commands.add_parser('demo', help='Build a persistent Relate store and print the target report.')
    demo.add_argument('--store', required=True, type=Path)
    demo.add_argument('--fixture', type=Path, default=DEFAULT_FIXTURE)
    handoff = commands.add_parser('git-handoff', help='Compare two local Git commits in a new Relate store.')
    handoff.add_argument('--repo', required=True, type=Path)
    handoff.add_argument('--source', required=True)
    handoff.add_argument('--target', required=True)
    handoff.add_argument('--manifest', default='manifest.json', help='Git path relative to the repository root.')
    handoff.add_argument('--store', required=True, type=Path)
    handoff.add_argument('--revalidate', action='store_true', help='Run the checks affected on the target commit.')
    report = commands.add_parser('report', help='Open an existing store read-only and print a report.')
    report.add_argument('--store', required=True, type=Path)
    report.add_argument('--snapshot', choices=('baseline', 'target'), default='target')
    rerun = commands.add_parser('rerun', help='Run stale checks and print the revalidated target report.')
    rerun.add_argument('--store', required=True, type=Path)
    rerun.add_argument('--fixture', type=Path, default=DEFAULT_FIXTURE)
    render = commands.add_parser('render', help='Render the three JSON reports as standalone HTML.')
    for stage in STAGES:
        render.add_argument(f'--{stage}', required=True, type=Path)
    render.add_argument('--output', required=True, type=Path)
    preview = commands.add_parser('preview', help='Render explicitly labeled sample reports without Relate.')
    preview.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.command == 'demo':
            create_store(args.store, args.fixture)
        if args.command == 'git-handoff':
            persist_snapshots(
                args.store, *load_commits(args.repo, args.source, args.target, args.manifest),
                revalidate=args.revalidate,
            )
        if args.command in ('render', 'preview'):
            is_preview = args.command == 'preview'
            if is_preview:
                sample = load_json(Path('demo/preview.json'))
                reports = [sample[stage] for stage in STAGES]
            else:
                reports = [load_json(getattr(args, stage)) for stage in STAGES]
            html = render_report(*reports, preview=is_preview)
            args.output.write_text(html, encoding='utf-8')
            return
        if args.command == 'rerun':
            result = rerun_stale(args.store, args.fixture)
        else:
            result = read_report(args.store, getattr(args, 'snapshot', 'target'))
    except (KeyError, OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f'proofrelay: {error}\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
