# SPDX-FileCopyrightText: 2026 Polymath Robotics, Inc.
# SPDX-License-Identifier: Apache-2.0
"""Tests for the ansible checker group.

Beyond running ansible-lint, this group installs what a repo declares in
ansible/requirements.yml, because ansible-lint will not: it only auto-installs
from paths ansible_compat hardcodes, resolved against its notion of the project
root -- which is the directory of the --config file we pass, i.e. a path inside
this package.
"""

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from polymath_code_standard import runner
from polymath_code_standard.checker import Result
from polymath_code_standard.checkers import ansible as ansible_checker

_PROJECT_ROOT = Path(__file__).parent.parent


def _write_manifest(root: Path, fqcn: str, dependencies: dict) -> None:
    """Fake a collection installed by ansible-galaxy, which records deps in MANIFEST.json."""
    namespace, name = fqcn.split('.')
    path = root / 'ansible_collections' / namespace / name
    path.mkdir(parents=True)
    (path / 'MANIFEST.json').write_text(
        json.dumps({'collection_info': {'namespace': namespace, 'name': name, 'dependencies': dependencies}})
    )


@pytest.mark.network
def test_ansible_installs_requirements(tmp_path, monkeypatch):
    """A downstream repo declaring requirements.yml gets them installed, then linted.

    The fixture playbook imports a role and a module from a collection, neither of
    which ansible-lint resolves on its own.
    """
    shutil.copytree(_PROJECT_ROOT / 'test_files' / 'ansible', tmp_path / 'ansible')
    monkeypatch.chdir(tmp_path)

    assert runner.main(['ansible', 'ansible/playbook.yml']) == 0

    # A passing lint already proves the syntax-check child resolved both, but assert
    # the layout too, so moving these paths fails loudly instead of silently
    # depending on some other collections path that happens to be populated.
    assert (tmp_path / ansible_checker.COLLECTIONS_DIR / 'ansible_collections' / 'ansible' / 'posix').is_dir()
    assert (tmp_path / ansible_checker.ROLES_DIR / 'geerlingguy.docker').is_dir()

    # The cache hides itself, so consuming repos need no .gitignore edit.
    assert (tmp_path / ansible_checker.CACHE_DIR / '.gitignore').read_text().strip() == '*'

    # Second run installs nothing: re-cloning on every commit would be far too slow.
    assert ansible_checker.AnsibleGroup._install_requirements() == []


def test_ansible_resolves_repo_collection(tmp_path, monkeypatch):
    """A playbook resolves a collection the repo develops under ansible/collections."""
    role = tmp_path / 'ansible' / 'collections' / 'ansible_collections' / 'acme' / 'local' / 'roles' / 'greet'
    (role / 'tasks').mkdir(parents=True)
    (role / 'tasks' / 'main.yml').write_text('---\n- name: Greet\n  ansible.builtin.debug:\n    msg: hello\n')
    # Ansible finds a collections/ directory beside the playbook by itself, so nest the playbook away from it.
    scenario = tmp_path / 'ansible' / 'scenarios' / 'greet'
    scenario.mkdir(parents=True)
    (scenario / 'converge.yml').write_text(
        '---\n- name: Greet some computer\n  hosts: all\n  roles:\n    - role: acme.local.greet\n'
    )
    monkeypatch.chdir(tmp_path)

    assert runner.main(['ansible', 'ansible/scenarios/greet/converge.yml']) == 0


def test_ansible_stamp_tracks_requirements(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'ansible').mkdir()
    requirements = tmp_path / ansible_checker.REQUIREMENTS
    requirements.write_text('---\ncollections:\n  - name: ansible.posix\n')

    stamp = tmp_path / ansible_checker.STAMP
    stamp.parent.mkdir(parents=True)
    stamp.write_text(hashlib.sha256(requirements.read_bytes()).hexdigest())
    assert ansible_checker.AnsibleGroup._install_requirements() == []

    # Editing requirements.yml invalidates the stamp so the install runs again.
    requirements.write_text('---\nroles:\n  - name: geerlingguy.docker\n')
    assert ansible_checker.AnsibleGroup._install_requirements() != []


def test_ansible_installs_without_galaxy_response_cache(tmp_path, monkeypatch):
    """Collection installs skip the galaxy response cache, so a retried request is not read back as empty."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'ansible').mkdir()
    (tmp_path / ansible_checker.REQUIREMENTS).write_text(
        '---\ncollections:\n  - name: ansible.posix\nroles:\n  - name: geerlingguy.docker\n'
    )

    calls = []
    monkeypatch.setattr(
        ansible_checker.AnsibleGroup,
        '_check',
        classmethod(lambda cls, tool, args, files, **kw: calls.append(args) or Result(name=tool, passed=True)),
    )

    ansible_checker.AnsibleGroup._install_requirements()

    collection, role = calls
    assert collection[:2] == ['collection', 'install']
    assert '--no-cache' in collection
    # `role install` never uses the cache and rejects the flag.
    assert role[:2] == ['role', 'install']
    assert '--no-cache' not in role


def test_ansible_without_requirements_installs_nothing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert ansible_checker.AnsibleGroup._install_requirements() == []
    assert not (tmp_path / ansible_checker.CACHE_DIR).exists()


def test_ansible_git_dependencies_detected_from_manifest(tmp_path, monkeypatch):
    """Unmet dependencies of an installed collection are found, met ones ignored."""
    monkeypatch.chdir(tmp_path)
    cache = tmp_path / ansible_checker.COLLECTIONS_DIR
    _write_manifest(cache, 'polymath.core', {'community.general': '>=10.4', 'amazon.aws': '*'})
    _write_manifest(cache, 'amazon.aws', {})

    calls = []
    monkeypatch.setattr(
        ansible_checker.AnsibleGroup,
        '_check',
        classmethod(lambda cls, tool, args, files, **kw: calls.append(args) or Result(name=tool, passed=True)),
    )

    git_entry = [{'name': 'git@github.com:polymathrobotics/polymath_core.git', 'type': 'git'}]
    assert ansible_checker.AnsibleGroup._install_git_dependencies(git_entry) == [
        Result(name='ansible-galaxy', passed=True)
    ]

    # amazon.aws is already installed; a '*' spec is passed as a bare name.
    assert calls == [
        ['collection', 'install', 'community.general:>=10.4', '-p', str(ansible_checker.COLLECTIONS_DIR), '--no-cache']
    ]


def test_ansible_registry_only_requirements_skip_dependency_pass(tmp_path, monkeypatch):
    """galaxy resolves dependencies itself for non-git sources, so we stay out of it."""
    monkeypatch.chdir(tmp_path)
    _write_manifest(tmp_path / ansible_checker.COLLECTIONS_DIR, 'polymath.core', {'community.general': '>=10.4'})
    assert ansible_checker.AnsibleGroup._install_git_dependencies([{'name': 'ansible.posix'}]) == []


def _commit_collection(root: Path, fqcn: str, dependencies: dict) -> str:
    """Create a git repository holding a collection, and return the URL to install it from."""
    namespace, name = fqcn.split('.')
    repo = root / fqcn
    repo.mkdir()
    galaxy = {
        'namespace': namespace,
        'name': name,
        'version': '1.0.0',
        'readme': 'README.md',
        'authors': ['Acme'],
        'dependencies': dependencies,
    }
    (repo / 'galaxy.yml').write_text(yaml.safe_dump(galaxy))
    (repo / 'README.md').write_text(fqcn)
    git = ['git', '-C', str(repo), '-c', 'user.name=test', '-c', 'user.email=test@example.com']
    subprocess.run([*git, 'init', '-q', '-b', 'main'], check=True)
    subprocess.run([*git, 'add', '.'], check=True)
    subprocess.run([*git, 'commit', '-q', '-m', 'initial'], check=True)
    return f'git+file://{repo}'


def test_ansible_git_installs_keep_the_index_of_the_commit(tmp_path, monkeypatch):
    """Installing from git during `git commit` leaves the index being committed alone."""
    url = _commit_collection(tmp_path, 'acme.base', {})
    consumer = tmp_path / 'consumer'
    (consumer / 'ansible').mkdir(parents=True)
    (consumer / ansible_checker.REQUIREMENTS).write_text(
        yaml.safe_dump({'collections': [{'name': url, 'type': 'git', 'version': 'main'}]})
    )
    monkeypatch.chdir(consumer)
    subprocess.run(['git', 'init', '-q'], check=True)
    subprocess.run(['git', 'add', '.'], check=True)
    index = consumer / '.git' / 'index'
    staged = index.read_bytes()
    # What git exports to the hooks of a commit in a worktree
    monkeypatch.setenv('GIT_DIR', str(consumer / '.git'))
    monkeypatch.setenv('GIT_INDEX_FILE', str(index))

    results = ansible_checker.AnsibleGroup._install_requirements()

    assert index.read_bytes() == staged
    assert [r.passed for r in results] == [True], results
