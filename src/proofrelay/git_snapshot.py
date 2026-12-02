"""Read committed files as raw blobs using local Git plumbing."""

import os
import re
import subprocess
from hashlib import sha256

from .model import parse_manifest


def git(repo, *args):
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    env.update(
        GIT_CONFIG_NOSYSTEM='1',
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_NO_LAZY_FETCH='1',
        GIT_ALLOW_PROTOCOL='',
    )
    try:
        result = subprocess.run(
            ['git', '--no-replace-objects', '--literal-pathspecs', '-C', str(repo), *args],
            stdin=subprocess.DEVNULL, capture_output=True, env=env, check=True,
        )
    except FileNotFoundError as error:
        raise ValueError('Git is required for a Git handoff.') from error
    except subprocess.CalledProcessError as error:
        detail = error.stderr.decode(errors='replace').strip()
        raise ValueError(f'Git {args[0]} failed in {str(repo)!r}: {detail}') from error
    return result.stdout


def resolve_commit(repo, revision):
    try:
        commit = git(repo, 'rev-parse', '--verify', '--end-of-options', f'{revision}^{{commit}}').strip()
    except ValueError as error:
        raise ValueError(f'Could not resolve revision {revision!r} to a commit. {error}') from error
    if not re.fullmatch(rb'[0-9a-f]{40}(?:[0-9a-f]{24})?', commit):
        raise ValueError(f'Revision {revision!r} did not resolve to a full commit SHA.')
    return commit.decode('ascii')


def path_parts(path):
    parts = path.split('/')
    if '\x00' in path or any(part in ('', '.', '..') for part in parts):
        raise ValueError(f'Expected a relative Git file path without traversal, got {path!r}.')
    return parts


def read_blob(repo, commit, path):
    entry = git(repo, 'ls-tree', '--full-tree', '-z', commit, '--', path)
    if not entry:
        raise ValueError(f'Missing file {path!r} in commit {commit}.')
    metadata, name = entry[:-1].split(b'\t', 1)
    mode, kind, oid = metadata.split()
    if name != os.fsencode(path) or mode not in (b'100644', b'100755') or kind != b'blob':
        raise ValueError(f'Expected a regular committed file at {path!r} in commit {commit}.')
    return git(repo, 'cat-file', 'blob', oid.decode('ascii'))


def load_commits(repo, source, target, manifest_path):
    directory = path_parts(manifest_path)[:-1]
    commits = {name: resolve_commit(repo, revision)
               for name, revision in (('baseline', source), ('target', target))}
    manifest_ids, snapshots = {}, {}
    for name, commit in commits.items():
        data = read_blob(repo, commit, manifest_path)
        try:
            manifest = parse_manifest(data)
            for artifact in manifest['artifacts']:
                path_parts(artifact)
        except ValueError as error:
            raise ValueError(f'{manifest_path!r} in commit {commit}: {error}') from error
        manifest_ids[name] = sha256(data).hexdigest()
        snapshots[name] = {
            artifact: read_blob(repo, commit, '/'.join([*directory, artifact]))
            for artifact in manifest['artifacts']
        }
    return manifest, manifest_ids, snapshots, commits
