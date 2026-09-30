"""Token-stream fingerprint rules (SCHEME_VERSION 2)."""

import pytest

from agentlock.core import normalize, symbols

pytestmark = pytest.mark.core


def fingerprint(source: str, symbol_id: str = "m.py::f") -> str:
    return normalize.symbol_hash(source, symbols.extract_symbols(source, "m.py")[symbol_id])


F = '# @lock\ndef f(a):\n    x = [a,\n         a]\n    return f"{x!r}"  # done\n'


def test_crlf_and_lf_match():
    assert fingerprint(F) == fingerprint(F.replace("\n", "\r\n"))
    assert fingerprint(F) == fingerprint(F.replace("\n", "\r"))


def test_intraline_whitespace_and_blank_lines_do_not_matter():
    assert fingerprint(F) == fingerprint(F.replace("x = [a,", "x=[ a ,"))
    assert fingerprint(F) == fingerprint(F.replace("    return", "\n\n    return"))
    assert fingerprint(F) == fingerprint(F.replace("         a]", "  a]"))  # continuation line


def test_comments_strings_and_structure_matter():
    assert fingerprint(F) != fingerprint(F.replace("# done", "# todo"))
    assert fingerprint(F) != fingerprint(F.replace("{x!r}", "{x!s}"))
    assert fingerprint(F) != fingerprint(F.replace("    return", "    if a:\n        return"))


def test_exotic_separators_are_not_line_breaks():
    assert fingerprint(F) != fingerprint(F.replace("# done\n", "# done\x1c"))
    assert fingerprint(F) != fingerprint(F.replace("# done\n", "# done\x0c"))
    assert fingerprint(F) != fingerprint(F.replace("# done\n", "# done\u2028"))


def test_position_of_a_symbol_does_not_matter():
    """A method's fingerprint is the same whether it's first or last in the class."""
    m = "    # @lock\n    def m(self):\n        return 1\n"
    z = "    def z(self):\n        pass\n"
    first = "class A:\n" + m + "\n" + z
    last = "class A:\n" + z + "\n" + m
    assert fingerprint(first, "m.py::A.m") == fingerprint(last, "m.py::A.m")


def test_region_fingerprint_is_position_independent_at_module_level():
    region = "# @lock-start s\nX = 1\n# @lock-end\n"
    assert fingerprint(region, "m.py::@s") == fingerprint("import os\n\n" + region, "m.py::@s")
    assert fingerprint(region, "m.py::@s") == fingerprint(
        '"""doc"""\ndef g():\n    pass\n\n' + region, "m.py::@s"
    )


def test_region_fingerprint_depends_on_anchor_inside_a_function():
    a = "def f():\n    # @lock-start s\n    x = 1\n    # @lock-end\n    return x\n"
    b = "def f():\n    return 1\n    # @lock-start s\n    x = 1\n    # @lock-end\n"
    assert fingerprint(a, "m.py::f@s") != fingerprint(b, "m.py::f@s")


def test_fstrings_hash_as_one_string_token():
    src = '# @lock\ndef f(n):\n    return f"a{n:>{n}}b" + f"{f\'{n}\'}"\n'
    text = normalize.normalized_text(src, symbols.extract_symbols(src, "m.py")["m.py::f"])
    assert "FSTRING" not in text
    assert 'STRING:f"a{n:>{n}}b"' in text
    assert "STRING:f\"{f'{n}'}\"" in text


def test_compile_problem():
    assert normalize.compile_problem("x = 1\n", "m.py") is None
    assert "compile" in normalize.compile_problem("return 1\n", "m.py")
    assert "latin-1" in normalize.compile_problem("# coding: latin-1\nx = 1\n", "m.py")
    cookie = "#!/usr/bin/env python\n# -*- coding: utf-8 -*-\n"
    assert normalize.compile_problem(cookie, "m.py") is None
