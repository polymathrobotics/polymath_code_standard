# SPDX-FileCopyrightText: 2026 Polymath Robotics, Inc.
# SPDX-License-Identifier: Apache-2.0
"""Require TF listeners to attach to their owning node without a thread.

A ``tf2_ros::TransformListener`` built without a node, or with the default
``spin_thread=true``, starts its own executor thread.
rclcpp loses an ``executor->cancel()`` that comes before ``spin()``,
so destroying the owner right after construction can hang in ``join()``.
The node-less form with ``spin_thread=false`` is worse, as its hidden node is never spun.
Passing the owning node and ``false`` lets TF arrive through that node's executor.

Detection is based on regex + balanced-paren parsing.
A by-value member constructed as ``listener_(buffer, node)`` names no type
at the construction site and is not detected.
To suppress, use a trailing ``// NOLINT``.
"""

import re
from pathlib import Path

from polymath_code_standard.checker import Result
from polymath_code_standard.checkers.ros.cpp_parse import (
    blank_comments_and_strings,
    find_constructions,
    nolint_lines,
)

LISTENERS = ('TransformListener', 'StaticTransformListener')

_TYPE_RE = re.compile(r'(?<![\w:])(?:::)?(?:[A-Za-z_]\w*::)*(' + '|'.join(LISTENERS) + r')\b')
_BOOLS = ('true', 'false')

# Position of ``spin_thread`` in the node form and in the node-interfaces form.
_NODE_SPIN = 2
_INTERFACES_SPIN = 5


def _is_flagged(args: list[str]) -> bool:
    """Whether a listener constructed with ``args`` runs a thread or has no spun node.

    Without a node (a missing or boolean second argument) the listener always does.
    The node-interfaces form passes four interfaces after the buffer,
    so a boolean third argument tells the node form apart.
    ``spin_thread`` must be the literal ``false``, and a missing one means ``true``."""
    if len(args) < 2 or args[1] in _BOOLS:
        return True
    interfaces = len(args) > _INTERFACES_SPIN - 1 and args[2] not in _BOOLS
    spin = _INTERFACES_SPIN if interfaces else _NODE_SPIN
    return len(args) <= spin or args[spin] != 'false'


def find_violations(text: str) -> list[tuple[int, str]]:
    """Return (1-based line, type name) for each listener that starts a thread."""
    code = blank_comments_and_strings(text)
    return [
        (c.line, c.type_name) for c in find_constructions(code, _TYPE_RE) if c.args is not None and _is_flagged(c.args)
    ]


def check_transform_listener(cpp_files: list[str]) -> Result:
    name = 'transform-listener'
    if not cpp_files:
        return Result(name=name, passed=True, skipped=True)
    findings = []
    for path in cpp_files:
        try:
            text = Path(path).read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        suppressed = nolint_lines(text)
        for lineno, type_name in find_violations(text):
            if lineno in suppressed:
                continue
            findings.append(
                f'{path}:{lineno}: {type_name} starts its own thread or has no owning node; '
                f'pass the owning node and spin_thread=false, e.g. {type_name}(buffer, node, false) '
                f'(use // NOLINT to suppress) [transform-listener]'
            )
    if findings:
        return Result(name=name, passed=False, output='\n'.join(findings))
    return Result(name=name, passed=True)
