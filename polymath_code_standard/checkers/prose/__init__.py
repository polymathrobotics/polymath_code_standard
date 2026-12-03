# SPDX-FileCopyrightText: 2026 Polymath Robotics, Inc.
# SPDX-License-Identifier: Apache-2.0
import argparse
import importlib.resources
from pathlib import Path

from polymath_code_standard.checker import CheckerGroup, Result, check_group, run

from ._vale import ensure_vale

# Config and styles bundled alongside this checker
CONFIG = Path(str(importlib.resources.files(__package__) / 'vale.ini'))


@check_group
class ProseGroup(CheckerGroup):
    name = 'prose'

    def run(self, args: argparse.Namespace) -> list[Result]:
        if not args.files:
            return [Result(name='vale', passed=True, skipped=True)]
        binary = ensure_vale()
        if isinstance(binary, Result):
            return [binary]
        return [run('vale', [str(binary), f'--config={CONFIG}', '--no-wrap'], args.files)]
