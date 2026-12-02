"""Persist the fixture and recover typed evidence through Relate."""

from collections import defaultdict
from contextlib import closing
from hashlib import sha256
from re import fullmatch

from .model import CHECKS, classify, load_fixture, run_suite
from .verifier import APPROVED_MANIFEST, run_verified_suite


DEPENDENCY_EDGE = {
    'component': '''
        MATCH (parent:Component {id: $parent}), (child:Component {id: $child})
        CREATE (parent)-[:DEPENDS_ON]->(child)
    ''',
    'artifact': '''
        MATCH (parent:Component {id: $parent}), (child:Artifact {id: $child})
        CREATE (parent)-[:DEPENDS_ON]->(child)
    ''',
    'unresolved': '''
        MATCH (parent:Component {id: $parent})
        CREATE (parent)-[:DEPENDS_ON]->(:UnresolvedDependency {id: $child})
    ''',
}

CLAIM_RUNS = '''
MATCH (claim:Claim)-[:ACCEPTED_BY]->(check:Check)
MATCH (target:Snapshot {id: $target})
OPTIONAL MATCH (check)-[:COVERS]->(component:Component)
OPTIONAL MATCH (check)-[:HAS_RUN]->(targetRun:Run)-[:ON_SNAPSHOT]->(target)
OPTIONAL MATCH (check)-[:HAS_RUN]->(baselineRun:Run)-[:ON_SNAPSHOT]->(baseline:Snapshot {id: 'baseline'})
WITH claim, check, component, target,
     coalesce(targetRun, baselineRun) AS run,
     CASE WHEN targetRun IS NULL THEN baseline ELSE target END AS verified
RETURN claim.id AS claim, check.id AS check, component.id AS component,
       check.declared_component AS declared_component, run.id AS run,
       verified.id AS verified_snapshot, run.result AS result, run.manifest AS run_manifest,
       verified.commit_sha AS verified_commit, run.commit_sha AS run_commit,
       run.input_sha256 AS input_sha256, run.test_sha256 AS test_sha256,
       run.service_sha256 AS service_sha256,
       target.manifest AS target_manifest, target.topology_recorded AS topology_recorded
'''

DEPENDENCIES = '''
MATCH (parent:Component)-[:DEPENDS_ON]->(child)
RETURN parent.id AS parent, child.id AS child, labels(child) AS labels
'''

EVIDENCE = '''
UNWIND $requests AS request
MATCH (component:Component {id: request.component}), (artifact:Artifact {id: request.artifact}),
      (target:Snapshot {id: $target})
MATCH p = shortestPath((component)-[:DEPENDS_ON*1..32]->(artifact))
OPTIONAL MATCH (target)-[current:OBSERVED]->(artifact)
OPTIONAL MATCH (verified:Snapshot {id: request.verified})-[recorded:OBSERVED]->(artifact)
RETURN request.claim AS claim, artifact.id AS artifact, recorded.digest AS verified_digest,
       current.digest AS target_digest, [node IN nodes(p) | node.id] AS path,
       [edge IN relationships(p) | type(edge)] AS relationship_types
'''


def reachable_artifacts(component, dependencies):
    """Enumerate endpoints and detect incomplete topology without enumerating paths."""
    artifacts, diagnostics = set(), set()
    active, visited = {component}, {component}
    pending = [(component, iter(dependencies[component]))]
    if not dependencies[component]:
        diagnostics.add(f'Component {component!r} declares no dependencies.')
    while pending:
        parent, children = pending[-1]
        edge = next(children, None)
        if edge is None:
            active.remove(parent)
            pending.pop()
            continue
        child, labels = edge
        if 'Artifact' in labels:
            artifacts.add(child)
        elif 'Component' not in labels:
            diagnostics.add(f'Unresolved dependency {child!r} declared by {parent!r}.')
        elif child in active:
            diagnostics.add(f'Dependency cycle via {parent!r} -> {child!r}.')
        elif child not in visited:
            visited.add(child)
            active.add(child)
            if not dependencies[child]:
                diagnostics.add(f'Component {child!r} declares no dependencies.')
            pending.append((child, iter(dependencies[child])))
    return artifacts, diagnostics


def connect(path, *, read_only=False):
    try:
        import relate
    except ModuleNotFoundError as error:
        if error.name != 'relate':
            raise
        raise RuntimeError('Install the pinned Relate client with pip install -r requirements.txt.') from error
    return closing(relate.connect(str(path), read_only=read_only))


def create_store(path, fixture):
    manifest, manifest_id, snapshots = load_fixture(fixture)
    persist_snapshots(path, manifest, dict.fromkeys(snapshots, manifest_id), snapshots)


def persist_snapshots(path, manifest, manifest_ids, snapshots, commits=None, *, revalidate=False):
    if path.suffix != '.rl' or path.exists() or path.is_symlink():
        raise ValueError('Choose a fresh file path with the .rl extension.')
    if not path.parent.is_dir():
        raise ValueError('Create the store directory first.')
    commits = commits or {}
    available = snapshots['baseline']
    declared_checks = {spec['check'] for spec in manifest['claims'].values()}
    selected = [check for check, (artifact, _) in CHECKS.items() if check in declared_checks and artifact in available]
    manifests_match = manifest_ids['baseline'] == manifest_ids['target']
    approved = manifests_match and manifest_ids['baseline'] == APPROVED_MANIFEST
    baseline = run_suite(available, selected) if not commits and manifests_match else {}
    verified_runs = run_verified_suite(available) if commits and approved else {}
    artifacts = sorted(set().union(*snapshots.values()))
    with connect(path) as connection:
        connection.autocommit = False
        for artifact in artifacts:
            connection.execute('CREATE (:Artifact {id: $id})', {'id': artifact})
        for component in manifest['components']:
            connection.execute('CREATE (:Component {id: $id})', {'id': component})
        for parent, children in manifest['components'].items():
            for child in children:
                kind = 'unresolved'
                if child in manifest['components']:
                    kind = 'component'
                elif child in manifest['artifacts']:
                    kind = 'artifact'
                connection.execute(DEPENDENCY_EDGE[kind], {'parent': parent, 'child': child})
        for claim, spec in manifest['claims'].items():
            parameters = {'claim': claim, 'check': spec['check'], 'component': spec['component']}
            connection.execute('''
                CREATE (:Claim {id: $claim})-[:ACCEPTED_BY]->(:Check {id: $check, declared_component: $component})
            ''', parameters)
            connection.execute('''
                MATCH (:Claim {id: $claim})-[:ACCEPTED_BY]->(check:Check), (component:Component {id: $component})
                CREATE (check)-[:COVERS]->(component)
            ''', parameters)
        for snapshot, files in snapshots.items():
            connection.execute('''
                CREATE (:Snapshot {id: $id, manifest: $manifest, topology_recorded: true, commit_sha: $commit})
            ''', {
                'id': snapshot, 'manifest': manifest_ids[snapshot], 'commit': commits.get(snapshot, ''),
            })
            for artifact, content in files.items():
                connection.execute('''
                    MATCH (snapshot:Snapshot {id: $snapshot}), (artifact:Artifact {id: $artifact})
                    CREATE (snapshot)-[:OBSERVED {digest: $digest}]->(artifact)
                ''', {'snapshot': snapshot, 'artifact': artifact, 'digest': sha256(content).hexdigest()})
        for check, result in baseline.items():
            record_run(connection, 'baseline', check, result)
        for check, execution in verified_runs.items():
            record_verified_run(connection, 'baseline', check, execution)
        if commits and approved and revalidate:
            selected = query_report(connection, 'target')['checks_to_rerun']
            for check, execution in run_verified_suite(snapshots['target'], selected).items():
                record_verified_run(connection, 'target', check, execution)
        connection.commit()


def record_verified_run(connection, snapshot, check, execution):
    connection.execute('''
        MATCH (check:Check {id: $check}), (snapshot:Snapshot {id: $snapshot})
        CREATE (check)-[:HAS_RUN]->(:Run {
            id: $id, result: $result, manifest: snapshot.manifest, commit_sha: snapshot.commit_sha,
            input_sha256: $input_sha256, test_sha256: $test_sha256, service_sha256: $service_sha256
        })-[:ON_SNAPSHOT]->(snapshot)
    ''', {'id': f'{snapshot}/{check}', 'snapshot': snapshot, 'check': check, **execution})


def record_run(connection, snapshot, check, result):
    connection.execute('''
        MATCH (check:Check {id: $check}), (snapshot:Snapshot {id: $snapshot})
        CREATE (check)-[:HAS_RUN]->(:Run {id: $id, result: $result, manifest: snapshot.manifest})
               -[:ON_SNAPSHOT]->(snapshot)
    ''', {'id': f'{snapshot}/{check}', 'snapshot': snapshot, 'check': check, 'result': result})


def read_report(path, target):
    if not path.is_file():
        raise ValueError('Store file does not exist.')
    with connect(path, read_only=True) as connection:
        return query_report(connection, target)


def query_report(connection, target):
    claims = [dict(row) for row in connection.execute(CLAIM_RUNS, {'target': target})]
    if not claims:
        raise ValueError(f'No claims for snapshot {target!r}.')
    git_snapshots = {row['id']: dict(row) for row in connection.execute('''
        MATCH (snapshot:Snapshot)
        RETURN snapshot.id AS id, snapshot.commit_sha AS commit_sha, snapshot.manifest AS manifest
    ''') if row['commit_sha']}
    different_manifests = (
        git_snapshots and git_snapshots['baseline']['manifest'] != git_snapshots['target']['manifest']
    )
    dependencies = defaultdict(list)
    for edge in connection.execute(DEPENDENCIES):
        dependencies[edge['parent']].append((edge['child'], edge['labels']))

    requests, expected = [], {}
    for claim in claims:
        component = claim['component']
        if component is None:
            artifacts = set()
            diagnostics = {f"Declared component {claim['declared_component']!r} is unavailable."}
        else:
            artifacts, diagnostics = reachable_artifacts(component, dependencies)
        if not claim['topology_recorded']:
            diagnostics.add('This store predates complete dependency recording. Rebuild it from the fixture.')
        if different_manifests:
            diagnostics.add('The commits declare different manifests. Baseline coverage cannot be verified.')
        check = CHECKS.get(claim['check'])
        if check and check[0] not in artifacts:
            diagnostics.add(f'The check input {check[0]!r} is not reachable.')
        claim['diagnostics'] = diagnostics
        expected[claim['claim']] = artifacts
        requests.extend({
            'claim': claim['claim'], 'component': component, 'artifact': artifact,
            'verified': claim['verified_snapshot'] or ('baseline' if git_snapshots else None),
        } for artifact in sorted(artifacts))

    paths = defaultdict(list)
    if requests:
        for path in connection.execute(EVIDENCE, {'target': target, 'requests': requests}):
            paths[path['claim']].append(dict(path))

    rows, executions = [], {}
    for claim in claims:
        claim_id = claim['claim']
        evidence = paths[claim_id]
        missing = expected[claim_id] - {path['artifact'] for path in evidence}
        diagnostics = claim['diagnostics']
        for artifact in missing:
            diagnostics.add(f'Could not resolve a bounded evidence path to {artifact!r}.')
        if git_snapshots:
            if claim['target_manifest'] != APPROVED_MANIFEST:
                diagnostics.add('The Git manifest is outside the reviewed synthetic fixture.')
            if claim['run']:
                execution = verified_execution(claim, evidence)
                if execution is None:
                    diagnostics.add(
                        'Python verifier provenance is missing or invalid. Rebuild the Git handoff with git-handoff.'
                    )
                else:
                    executions[claim_id] = execution
        claim['diagnostics'] = sorted(diagnostics)
        rows.extend({**claim, **path} for path in evidence or [{}])
    report = classify(target, rows)
    if git_snapshots:
        report['source_commit'] = git_snapshots['baseline']['commit_sha']
        report['target_commit'] = git_snapshots[target]['commit_sha']
        for claim in report['claims']:
            if claim['claim'] in executions:
                claim['execution'] = executions[claim['claim']]
    return report


def verified_execution(claim, evidence):
    """Recover a run only if its provenance agrees with the observed snapshot."""
    check = CHECKS.get(claim['check'])
    if check is None or claim['result'] not in ('pass', 'fail') or claim['run_manifest'] != APPROVED_MANIFEST:
        return None
    commit = claim['run_commit']
    if (
        commit != claim['verified_commit']
        or not isinstance(commit, str)
        or not fullmatch(r'[0-9a-f]{40}(?:[0-9a-f]{24})?', commit)
    ):
        return None
    digests = {key: claim[key] for key in ('input_sha256', 'test_sha256', 'service_sha256')}
    if not all(isinstance(value, str) and fullmatch(r'[0-9a-f]{64}', value) for value in digests.values()):
        return None
    artifact, _ = check
    if not any(
        path['artifact'] == artifact and path['verified_digest'] == digests['input_sha256']
        for path in evidence
    ):
        return None
    return {
        'commit_sha': commit, 'manifest_sha256': claim['run_manifest'],
        'result': claim['result'], 'input_artifact': artifact, **digests,
    }


def rerun_stale(path, fixture):
    """Run stale checks once against the target fixture and record their results."""
    if not path.is_file():
        raise ValueError('Store file does not exist.')
    _, manifest_id, snapshots = load_fixture(fixture)
    files = snapshots['target']
    with connect(path) as connection:
        connection.autocommit = False
        observed = connection.execute('''
            MATCH (target:Snapshot {id: 'target'})-[observation:OBSERVED]->(artifact:Artifact)
            RETURN target.manifest AS manifest, target.commit_sha AS commit_sha,
                   artifact.id AS artifact, observation.digest AS digest
        ''').fetchall()
        if any(row['commit_sha'] for row in observed):
            raise ValueError('Use git-handoff with a fresh store to verify Git snapshots.')
        expected = {(manifest_id, name, sha256(content).hexdigest()) for name, content in files.items()}
        recorded = {(row['manifest'], row['artifact'], row['digest']) for row in observed}
        if recorded != expected:
            raise ValueError('The fixture manifest or contents do not match the stored target snapshot.')

        selected = query_report(connection, 'target')['checks_to_rerun']
        for check, result in run_suite(files, selected).items():
            record_run(connection, 'target', check, result)
        connection.commit()
    return read_report(path, 'target')
