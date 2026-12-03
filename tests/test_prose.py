# SPDX-FileCopyrightText: 2026 Polymath Robotics, Inc.
# SPDX-License-Identifier: Apache-2.0
"""Tests for the prose checker group and its Vale install."""

import argparse
import hashlib
import io
import tarfile
from pathlib import Path

import pytest

from polymath_code_standard.checker import Result
from polymath_code_standard.checkers import prose as prose_checker
from polymath_code_standard.checkers.prose import _vale


def _args(*files: Path) -> argparse.Namespace:
    return argparse.Namespace(files=[str(f) for f in files])


# --- install ---


def test_target_platform_maps_machine_names(monkeypatch):
    for machine, arch in [('x86_64', '64-bit'), ('amd64', '64-bit'), ('aarch64', 'arm64'), ('arm64', 'arm64')]:
        monkeypatch.setattr(_vale.platform, 'machine', lambda m=machine: m)
        monkeypatch.setattr(_vale.platform, 'system', lambda: 'Linux')
        assert _vale.target_platform() == ('Linux', arch)

    monkeypatch.setattr(_vale.platform, 'system', lambda: 'Darwin')
    monkeypatch.setattr(_vale.platform, 'machine', lambda: 'arm64')
    assert _vale.target_platform() == ('macOS', 'arm64')


def test_every_supported_platform_has_a_checksum():
    assert set(_vale.CHECKSUMS) == {(os_name, arch) for os_name in ('Linux', 'macOS') for arch in ('64-bit', 'arm64')}


def test_unsupported_platform_returns_failed_result(tmp_path, monkeypatch):
    monkeypatch.setattr(_vale.platform, 'system', lambda: 'Windows')
    monkeypatch.setattr(_vale.platform, 'machine', lambda: 'AMD64')
    result = _vale.ensure_vale(install_root=tmp_path / 'install')
    assert isinstance(result, Result)
    assert not result.passed
    assert 'Windows' in result.output


def _fake_tarball(path: Path, member_name: str = 'vale') -> Path:
    payload = b'#!/bin/sh\necho fake\n'
    with tarfile.open(path, 'w:gz') as archive:
        info = tarfile.TarInfo(member_name)
        info.size = len(payload)
        archive.addfile(info, io.BytesIO(payload))
    return path


def _serve(monkeypatch, tarball: Path) -> None:
    """Answer any urlopen with the bytes of tarball."""

    class _Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.close()

    monkeypatch.setattr(_vale.urllib.request, 'urlopen', lambda *a, **k: _Response(tarball.read_bytes()))


def test_install_extracts_the_binary_once(tmp_path, monkeypatch):
    tarball = _fake_tarball(tmp_path / 'src.tar.gz')
    monkeypatch.setitem(_vale.CHECKSUMS, ('Linux', '64-bit'), hashlib.sha256(tarball.read_bytes()).hexdigest())
    monkeypatch.setattr(_vale, 'target_platform', lambda: ('Linux', '64-bit'))
    _serve(monkeypatch, tarball)

    install_root = tmp_path / 'install'
    binary = _vale.ensure_vale(install_root=install_root)
    assert isinstance(binary, Path)
    assert binary.stat().st_mode & 0o111

    monkeypatch.setattr(_vale.urllib.request, 'urlopen', lambda *a, **k: pytest.fail('install must not re-download'))
    assert _vale.ensure_vale(install_root=install_root) == binary


def test_install_rejects_a_checksum_mismatch(tmp_path, monkeypatch):
    tarball = _fake_tarball(tmp_path / 'src.tar.gz')
    monkeypatch.setitem(_vale.CHECKSUMS, ('Linux', '64-bit'), '00' * 32)
    monkeypatch.setattr(_vale, 'target_platform', lambda: ('Linux', '64-bit'))
    _serve(monkeypatch, tarball)

    result = _vale.ensure_vale(install_root=tmp_path / 'install')
    assert isinstance(result, Result)
    assert 'sha256 mismatch' in result.output


def test_install_failure_short_circuits_linting(tmp_path, monkeypatch):
    failure = Result(name='vale', passed=False, output='no release for this platform')
    monkeypatch.setattr(prose_checker, 'ensure_vale', lambda *a, **k: failure)
    doc = tmp_path / 'doc.md'
    doc.write_text('# Doc\n')
    assert prose_checker.ProseGroup().run(_args(doc)) == [failure]


# --- rules, end to end ---


def _lint(tmp_path: Path, text: str, name: str = 'doc.md') -> Result:
    doc = tmp_path / name
    doc.write_text(text)
    [result] = prose_checker.ProseGroup().run(_args(doc))
    return result


@pytest.mark.network
@pytest.mark.parametrize(
    'text, rule',
    [
        ('The node starts \u2014 then stops.\n', 'Polymath.EmDash'),
        ('The node starts; it then stops.\n', 'Polymath.Semicolon'),
        ('Simply start the node.\n', 'Polymath.Banned'),
        ('Note that the node starts.\n', 'Polymath.Banned'),
        ('Build it with ROS2.\n', 'Polymath.Terms'),
    ],
)
def test_error_rules_fail(tmp_path, text, rule):
    result = _lint(tmp_path, text)
    assert not result.passed
    assert rule in result.output


@pytest.mark.network
@pytest.mark.parametrize(
    'text',
    [
        'The node starts. It then stops.\n',
        '- The node starts. It then stops.\n',
    ],
)
def test_two_sentences_on_a_line_warns_without_failing(tmp_path, text):
    result = _lint(tmp_path, text)
    assert result.passed
    assert 'Polymath.OneSentencePerLine' in result.output


@pytest.mark.network
@pytest.mark.parametrize(
    'text',
    [
        'The node starts.\nIt then stops.\n',
        'Use a launch file, e.g. This one.\n',
        'Polymath Robotics, Inc. All rights reserved.\n',
        'The node starts.\n**It then stops.**\n',
        'Run `a. Bcd` in ROS 2.\n',
        '```\nThe node starts. It then stops.\n```\n',
        '| The node starts. It then stops. |\n| - |\n',
        '---\ndescription: The node starts. It then stops.\n---\n\n# Doc\n',
        '## 2. Connect the node\n',
        '1. Start the node.\n',
        '```shell\nfoo; bar \u2014 baz\n```\n',
        'Run `a; b` in ROS 2.\n',
    ],
)
def test_clean_prose_passes_without_alerts(tmp_path, text):
    result = _lint(tmp_path, text)
    assert result.passed
    assert 'Polymath.' not in result.output


@pytest.mark.network
def test_mdx_is_linted(tmp_path):
    result = _lint(tmp_path, 'The node starts \u2014 then stops.\n', name='doc.mdx')
    assert 'Polymath.EmDash' in result.output
