# SPDX-FileCopyrightText: 2026 Polymath Robotics, Inc.
# SPDX-License-Identifier: Apache-2.0
"""Require an explicit thread count for multi-threaded rclcpp executors.

A default-constructed MultiThreadedExecutor / EventsCBGExecutor spawns
``hardware_concurrency()`` threads (one per core).
Their constructors take ``number_of_threads`` as the 2nd
positional arg, so a bounded count needs ``Type(rclcpp::ExecutorOptions(), N)``;
This linter forces ROS users to deliberately choose a thread count.
This includes passing '0' as an option (which defaults to std::hardware_concurrency)
so that the max threads are created deliberately
and not from default construction.

Detection is based on regex + balanced-paren parsing.
To suppress, use a trailing ``// NOLINT``.
"""

import re
from pathlib import Path

from polymath_code_standard.checker import Result
from polymath_code_standard.checkers.ros.cpp_parse import blank_comments_and_strings, find_constructions

# Executors whose 2nd positional ctor arg is number_of_threads.
THREADED_EXECUTORS = ('MultiThreadedExecutor', 'EventsCBGExecutor')

_TYPE_RE = re.compile(r'(?:[A-Za-z_]\w*::)*(' + '|'.join(THREADED_EXECUTORS) + r')\b')


def find_violations(text: str) -> list[tuple[int, str]]:
    """Return (1-based line, type name) for each unbounded executor construction."""
    code = blank_comments_and_strings(text)
    return [
        (c.line, c.type_name)
        for c in find_constructions(code, _TYPE_RE)
        if c.args is None or len(c.args) < 2 or c.args[1] == ''
    ]


def check_executor_threads(cpp_files: list[str]) -> Result:
    name = 'executor-threads'
    if not cpp_files:
        return Result(name=name, passed=True, skipped=True)
    findings = []
    for path in cpp_files:
        try:
            text = Path(path).read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        src_lines = text.splitlines()
        for lineno, type_name in find_violations(text):
            if 0 <= lineno - 1 < len(src_lines) and 'NOLINT' in src_lines[lineno - 1]:
                continue
            findings.append(
                f'{path}:{lineno}: {type_name} constructed without an explicit thread count; '
                f'pass number_of_threads, e.g. {type_name}(rclcpp::ExecutorOptions(), N) '
                f'(use // NOLINT to suppress) [executor-threads]'
            )
    if findings:
        return Result(name=name, passed=False, output='\n'.join(findings))
    return Result(name=name, passed=True)
