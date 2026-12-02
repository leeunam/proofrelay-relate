"""Create a local Git service fixture from the two bundled demo states."""

import argparse
import os
import shutil
import subprocess
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('repo', type=Path, help='New directory for the fixture repository.')
    args = parser.parse_args()
    create_fixture(args.repo.resolve())


def create_fixture(repo, *, target_files=None):
    fixture = Path(__file__).resolve().parent
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_')}
    env.update(
        GIT_CONFIG_NOSYSTEM='1',
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_AUTHOR_DATE='2026-11-01T12:00:00Z',
        GIT_COMMITTER_DATE='2026-11-01T12:00:00Z',
    )

    def git(*command):
        subprocess.run(
            ['git', '-C', str(repo), '-c', 'user.name=ProofRelay Fixture',
             '-c', 'user.email=fixture@example.invalid', '-c', f'core.hooksPath={os.devnull}',
             '-c', 'commit.gpgSign=false', '-c', 'core.autocrlf=false', *command],
            env=env, check=True,
        )

    repo.mkdir()
    git('init', '--quiet', '--template=', '--object-format=sha1', '--initial-branch=handoff')
    shutil.copyfile(fixture / 'manifest.json', repo / 'manifest.json')
    for snapshot in ('baseline', 'target'):
        for file in sorted((fixture / snapshot).iterdir()):
            shutil.copyfile(file, repo / file.name)
        overrides = (target_files or {}) if snapshot == 'target' else {}
        for name, content in overrides.items():
            (repo / name).write_bytes(content)
        git('add', '--', *sorted({'manifest.json', 'catalog.json', 'routing.yaml', *overrides}))
        git('commit', '--quiet', '-m', f'fixture: {snapshot}')


if __name__ == '__main__':
    main()
