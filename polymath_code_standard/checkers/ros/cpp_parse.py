# SPDX-FileCopyrightText: 2026 Polymath Robotics, Inc.
# SPDX-License-Identifier: Apache-2.0
"""Shared C++ construction parsing for the ``ros`` checks.

Detection is regex + balanced-bracket parsing on source whose comments and
string literals are blanked.
"""

import re
from typing import NamedTuple


def blank(span: str) -> str:
    """Spaces of equal length to ``span``, with newlines left in place."""
    return ''.join('\n' if c == '\n' else ' ' for c in span)


def string_end(text: str, start: int) -> int:
    """Index just past the string/char literal whose opening quote is at ``start``."""
    quote = text[start]
    i = start + 1
    while i < len(text):
        if text[i] == '\\':  # escape consumes the next char, including a quote
            i += 2
        elif text[i] == quote:
            return i + 1
        else:
            i += 1
    return len(text)


def blank_comments_and_strings(text: str) -> str:
    """Blank comments and string/char literals to spaces. The result keeps the
    same length and newline positions as ``text``, so offsets and line numbers
    computed on it map straight back to the original."""
    out = []
    i, n = 0, len(text)
    while i < n:
        pair = text[i : i + 2]
        if pair == '//':
            end = text.find('\n', i)
            end = n if end == -1 else end
        elif pair == '/*':
            end = text.find('*/', i + 2)
            end = n if end == -1 else end + 2
        elif text[i] in '"\'':
            end = string_end(text, i)
        else:
            out.append(text[i])
            i += 1
            continue
        out.append(blank(text[i:end]))
        i = end
    return ''.join(out)


def skip_ws(text: str, i: int) -> int:
    while i < len(text) and text[i].isspace():
        i += 1
    return i


def parse_arg_list(text: str, open_idx: int) -> list[str] | None:
    """Top-level comma-split of the bracketed list starting at ``open_idx``.

    Depth is tracked uniformly across (), [] and {} so nested calls like
    ``ExecutorOptions()`` count as part of one argument. Returns None if the
    list is unbalanced (parse gave up — caller should not flag)."""
    depth = 0
    args: list[str] = []
    buf: list[str] = []
    for c in text[open_idx:]:
        if c in '([{':
            depth += 1
            if depth == 1:
                continue
            buf.append(c)
        elif c in ')]}':
            depth -= 1
            if depth == 0:
                tail = ''.join(buf).strip()
                if args or tail:
                    args.append(tail)
                return args
            buf.append(c)
        elif c == ',' and depth == 1:
            args.append(''.join(buf).strip())
            buf = []
        else:
            buf.append(c)
    return None


class Construction(NamedTuple):
    """One construction of a matched type."""

    line: int
    """1-based line of the type name."""
    type_name: str
    """The matched type, without namespace qualification."""
    args: list[str] | None
    """Top-level constructor arguments, or None for a default construction."""


_MAKE_RE = re.compile(r'\bmake_(?:shared|unique)\s*<[^<>;]*$')


def find_constructions(code: str, type_re: re.Pattern[str]) -> list[Construction]:
    """Find constructions of the type matched by ``type_re`` in blanked ``code``.

    ``type_re`` must capture the bare type name in group 1.
    Handles ``Type v(...)``, ``Type v{...}``, ``Type(...)``, ``Type v;``,
    ``make_shared<Type>(...)``, ``make_unique<Type>(...)`` and ``new Type(...)``.
    Aliases, references, pointers and declarations without construction are skipped,
    as are constructions whose argument list is unbalanced."""
    found = []
    for m in type_re.finditer(code):
        # Skip type aliases: ``typedef X Y;`` and ``using Y = X;`` are not ctors.
        stmt_start = (
            max(
                code.rfind(';', 0, m.start()),
                code.rfind('{', 0, m.start()),
                code.rfind('}', 0, m.start()),
            )
            + 1
        )
        if re.search(r'\b(?:typedef|using)\b', code[stmt_start : m.start()]):
            continue

        j = skip_ws(code, m.end())
        if j >= len(code):
            continue
        ch = code[j]
        args: list[str] | None = None

        if ch in '({':  # Type(...) / Type{...} temporary or direct init
            args = parse_arg_list(code, j)
            if args is None:
                continue
        elif ch == '_' or ch.isalpha():  # Type varname ...
            k = j
            while k < len(code) and (code[k].isalnum() or code[k] == '_'):
                k += 1
            k = skip_ws(code, k)
            if k < len(code) and code[k] in '({':
                args = parse_arg_list(code, k)
                if args is None:
                    continue
            elif not (k < len(code) and code[k] in ';,)='):
                continue  # Type var;  (no initializer) is a default construction
        elif ch == '>':  # make_shared<...Type>( ... )
            k = skip_ws(code, j + 1)
            if not (k < len(code) and code[k] == '(' and _MAKE_RE.search(code[stmt_start : m.start()])):
                continue
            args = parse_arg_list(code, k)
            if args is None:
                continue
        else:
            continue  # reference / pointer / unrelated token

        found.append(Construction(code.count('\n', 0, m.start()) + 1, m.group(1), args))
    return found


def nolint_lines(text: str) -> set[int]:
    """1-based numbers of the lines of ``text`` that carry ``NOLINT``."""
    return {n for n, line in enumerate(text.splitlines(), 1) if 'NOLINT' in line}
