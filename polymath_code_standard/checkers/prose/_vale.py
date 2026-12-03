# SPDX-FileCopyrightText: 2026 Polymath Robotics, Inc.
# SPDX-License-Identifier: Apache-2.0
"""Install a pinned Vale release into the hook's virtualenv.

`ensure_vale()` returns the path to the binary, or a failed `Result`
describing what went wrong.
"""

import fcntl
import hashlib
import platform
import sys
import tarfile
import urllib.error
import urllib.request
from pathlib import Path

from polymath_code_standard.checker import Result

VERSION = '3.29.0'

# sha256 of each release tarball, from vale_<VERSION>_checksums.txt.
# Bump these together with VERSION.
CHECKSUMS = {
    ('Linux', '64-bit'): '00356ae1bacd1160aa415664f3ed0d34ce9ef5319c61d31123a97366ea1a2f64',
    ('Linux', 'arm64'): 'ffff63b3aaf97ca3c7e0a0c5226a8ddf7c21f21f1695e40461b0037d2189ba74',
    ('macOS', '64-bit'): '5c983d634074ea0a7a9b40e6450dff1035f2b406a3f79b130ec4cddd8ff14675',
    ('macOS', 'arm64'): '62b0eb911aa9255ad4520afa5284d0b8a27f11eea5ffe40390a1eaaca9baab73',
}

RELEASE_URL = 'https://github.com/errata-ai/vale/releases/download/v{version}/{asset}.tar.gz'

_SYSTEMS = {'Linux': 'Linux', 'Darwin': 'macOS'}
_MACHINES = {'x86_64': '64-bit', 'amd64': '64-bit', 'aarch64': 'arm64', 'arm64': 'arm64'}

INSTALL_ROOT = Path(sys.prefix) / 'polymath-vale'

NAME = 'vale'


def target_platform() -> tuple[str, str] | None:
    """Return the (os, arch) pair naming this machine's release asset."""
    system = _SYSTEMS.get(platform.system())
    machine = _MACHINES.get(platform.machine().lower())
    return (system, machine) if system and machine else None


def asset_name(version: str, os_name: str, arch: str) -> str:
    return f'vale_{version}_{os_name}_{arch}'


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def extract_binary(tarball: Path, dest: Path) -> Result | None:
    """Extract the vale executable from a release tarball to dest.

    Returns a failed Result when the tarball holds no such member.
    """
    with tarfile.open(tarball, 'r:gz') as archive:
        member = next((m for m in archive.getmembers() if m.isfile() and Path(m.name).name == NAME), None)
        if member is None:
            return Result(name=NAME, passed=False, output=f'{tarball.name} contains no {NAME} executable.')
        source = archive.extractfile(member)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open('wb') as handle:
            handle.write(source.read())
    dest.chmod(0o755)
    return None


def _download_and_verify(url: str, expected_sha256: str, dest_dir: Path) -> Path | Result:
    tarball = dest_dir / 'download.tar.gz'
    try:
        with urllib.request.urlopen(url, timeout=60) as response, tarball.open('wb') as handle:
            handle.write(response.read())
    except (urllib.error.URLError, OSError) as exc:
        return Result(name=NAME, passed=False, output=f'Failed to download {url}: {exc}')

    actual = _sha256(tarball)
    if actual != expected_sha256:
        tarball.unlink(missing_ok=True)
        return Result(
            name=NAME,
            passed=False,
            output=f'sha256 mismatch for {url}\n  expected {expected_sha256}\n  got      {actual}',
        )
    return tarball


def ensure_vale(version: str = VERSION, install_root: Path = INSTALL_ROOT) -> Path | Result:
    """Return the path to the pinned vale binary, downloading it on first use."""
    target = target_platform()
    if target is None or target not in CHECKSUMS:
        return Result(
            name=NAME,
            passed=False,
            output=(
                f'No Vale release for {platform.system()} {platform.machine()}. '
                f'Supported: {", ".join(f"{o}/{a}" for o, a in sorted(CHECKSUMS))}.'
            ),
        )
    os_name, arch = target

    asset = asset_name(version, os_name, arch)
    install_dir = install_root / f'vale-{version}'
    binary = install_dir / NAME
    stamp = install_dir / 'asset'
    if binary.is_file() and stamp.is_file() and stamp.read_text().strip() == asset:
        return binary

    # pre-commit runs one hook in parallel batches, so the install is serialized across processes.
    install_root.mkdir(parents=True, exist_ok=True)
    lock_path = install_root.with_suffix('.lock')
    with lock_path.open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if binary.is_file() and stamp.is_file() and stamp.read_text().strip() == asset:
            return binary

        install_dir.mkdir(parents=True, exist_ok=True)
        tarball = _download_and_verify(RELEASE_URL.format(version=version, asset=asset), CHECKSUMS[target], install_dir)
        if isinstance(tarball, Result):
            return tarball
        try:
            failure = extract_binary(tarball, binary)
        finally:
            tarball.unlink(missing_ok=True)
        if failure is not None:
            return failure

        stamp.write_text(f'{asset}\n')
        return binary
