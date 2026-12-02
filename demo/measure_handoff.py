"""Compare three handoff policies on four labeled synthetic Git targets."""

import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from fixtures.proofrelay.create_git_fixture import create_fixture
from proofrelay.git_snapshot import git, load_commits, read_blob
from proofrelay.model import CHECKS, parse_manifest
from proofrelay.store import persist_snapshots, read_report
from proofrelay.verifier import run_verified_suite


FIXTURE = Path(__file__).resolve().parents[1] / 'fixtures' / 'proofrelay'
CHECKOUT, WEBHOOK, PRICING = ('checkout-route-test', 'webhook-route-test', 'pricing-tier-test')


def cases():
    primary = (FIXTURE / 'baseline' / 'routing.yaml').read_bytes()
    changed_catalog = {'routing.yaml': primary, 'catalog.json': b'{"tiers": ["free"]}\n'}
    incomplete = parse_manifest((FIXTURE / 'manifest.json').read_bytes())
    incomplete['components']['pricing'] = []
    return {
        'direct': (changed_catalog, [PRICING], [PRICING], [PRICING], []),
        'transitive': ({}, [WEBHOOK], [CHECKOUT, WEBHOOK], [CHECKOUT, WEBHOOK], []),
        'independent': ({'routing.yaml': primary, 'notes.txt': b'Synthetic handoff note\n'}, [], [], [], []),
        'incomplete': (
            {**changed_catalog, 'manifest.json': json.dumps(incomplete).encode()},
            [PRICING], [PRICING], [], sorted(CHECKS),
        ),
    }


def dependency_paths(manifest, node, ancestors=()):
    if node in manifest['artifacts']:
        return {(*ancestors, node)}, True
    dependencies = manifest['components'].get(node)
    if not dependencies or node in ancestors:
        return set(), False
    paths, complete = set(), True
    for child in dependencies:
        child_paths, child_complete = dependency_paths(manifest, child, (*ancestors, node))
        paths.update(child_paths)
        complete = complete and child_complete
    return paths, complete


def select_checks(source, target, changed):
    """Walk the same declared graph independently and fall back on detectable gaps."""
    selection = {}
    for claim, spec in target['claims'].items():
        check = spec['check']
        before = source['claims'].get(claim, {})
        old_paths, old_complete = dependency_paths(source, before.get('component'))
        new_paths, new_complete = dependency_paths(target, spec['component'])
        affected_paths = sorted(path for path in old_paths | new_paths if path[-1] in changed)
        if not (old_complete and new_complete):
            reason = 'incomplete dependencies'
        elif before != spec or old_paths != new_paths:
            reason = 'claim or dependency paths changed'
        elif affected_paths:
            reason = 'changed dependency'
        else:
            reason = 'no changed dependency'
        selection[check] = {
            'claim': claim, 'selected': reason != 'no changed dependency', 'reason': reason,
            'source_paths': sorted(old_paths), 'target_paths': sorted(new_paths),
            'affected_paths': affected_paths,
        }
    return selection


def executions(files, commit, manifest_digest, selected=None):
    return {
        check: {
            'commit_sha': commit, 'manifest_sha256': manifest_digest,
            'input_artifact': CHECKS[check][0], **run,
        }
        for check, run in run_verified_suite(files, selected).items()
    }


def score(target_runs, decisions, failures):
    return {
        'target_checks': len(target_runs),
        'false_greens': sorted(check for check in failures if decisions.get(check) == 'pass'),
        'unresolved': sorted(check for check in CHECKS if check not in decisions),
        'decisions': decisions,
        'target_runs': target_runs,
    }


def require(actual, expected, context):
    if actual != expected:
        raise ValueError(f'{context}: expected {expected!r}, got {actual!r}')


def measure(root, name, case):
    files, expected_failures, expected_selected, expected_proofrelay, expected_unresolved = case
    repo = root / name
    create_fixture(repo, target_files=files)
    manifest, manifest_digests, snapshots, commits = load_commits(repo, 'HEAD^', 'HEAD', 'manifest.json')
    source, target = commits['baseline'], commits['target']
    changed_digests = {}
    entries = git(repo, 'diff', '--no-renames', '--name-status', '-z', source, target).split(b'\0')[:-1]
    for status, path_bytes in zip(entries[::2], entries[1::2]):
        path = path_bytes.decode()
        if status not in (b'A', b'M'):
            raise ValueError(f'Unexpected change in synthetic fixture: {status!r} {path!r}')
        changed_digests[path] = {
            'source_sha256': sha256(read_blob(repo, source, path)).hexdigest() if status == b'M' else None,
            'target_sha256': sha256(read_blob(repo, target, path)).hexdigest(),
        }

    baseline_runs = executions(snapshots['baseline'], source, manifest_digests['baseline'])
    require(sorted(run['result'] for run in baseline_runs.values()), ['pass'] * len(CHECKS), f'{name} baseline')
    full_runs = executions(snapshots['target'], target, manifest_digests['target'])
    failures = sorted(check for check, run in full_runs.items() if run['result'] == 'fail')
    require(failures, sorted(expected_failures), f'{name} full suite')

    source_manifest = parse_manifest(read_blob(repo, source, 'manifest.json'))
    selection = select_checks(source_manifest, manifest, changed_digests)
    selected = sorted(check for check, reason in selection.items() if reason['selected'])
    require(selected, sorted(expected_selected), f'{name} transitive selection')
    selected_runs = executions(snapshots['target'], target, manifest_digests['target'], selected)

    before, after = root / f'{name}-before.rl', root / f'{name}-after.rl'
    persist_snapshots(before, manifest, manifest_digests, snapshots, commits)
    persist_snapshots(after, manifest, manifest_digests, snapshots, commits, revalidate=True)
    before_report, after_report = read_report(before, 'target'), read_report(after, 'target')
    require(before_report['checks_to_rerun'], sorted(expected_proofrelay), f'{name} ProofRelay selection')
    proof_runs, proof_decisions = {}, {}
    for claim in after_report['claims']:
        if claim['status'] in ('passed_on_target', 'failed_on_target', 'reusable'):
            run = claim['execution']
            proof_decisions[claim['check']] = run['result']
            if run['commit_sha'] == target:
                proof_runs[claim['check']] = run
    require(sorted(proof_runs), sorted(expected_proofrelay), f'{name} ProofRelay executions')

    policies = {
        'full_suite': score(full_runs, {check: run['result'] for check, run in full_runs.items()}, failures),
        'transitive': score(selected_runs, {
            check: selected_runs.get(check, run)['result'] for check, run in baseline_runs.items()
        }, failures),
        'proofrelay': score(proof_runs, proof_decisions, failures),
    }
    require(policies['proofrelay']['unresolved'], expected_unresolved, f'{name} unresolved')
    for policy, result in policies.items():
        require(result['false_greens'], [], f'{name} {policy} false greens')
        for check, decision in result['decisions'].items():
            require(decision, full_runs[check]['result'], f'{name} {policy} result for {check}')
    return {
        'case': name,
        'source_commit': source,
        'target_commit': target,
        'changed_paths': changed_digests,
        'expected': {
            'target_failures': expected_failures,
            'transitive_target_checks': expected_selected,
            'proofrelay_target_checks': expected_proofrelay,
            'proofrelay_unresolved': expected_unresolved,
        },
        'baseline_runs': baseline_runs,
        'policies': policies,
        'transitive_explanation': selection,
        'proofrelay_before': before_report,
        'proofrelay_after': after_report,
    }


def main():
    with TemporaryDirectory(prefix='proofrelay-measure-') as directory:
        results = [measure(Path(directory), name, case) for name, case in cases().items()]
    print(json.dumps(results, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
