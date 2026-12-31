"""Every script here reads its command line alike on every Python 3: a parser that an option can
split is read intermixed.

argparse before Python 3.12.7 (gh-59317; Ubuntu 24.04 has 3.12.3) reads a command line its own way
where an option follows a positional argument and the parser's next positional may be empty (nargs
"*" or "?"): parse_args gives that positional nothing there, and refuses the arguments after the
option as unrecognized. So `triage.py sorted --step core <file>` was the script's to refuse on one
Python and argparse's on another. parse_intermixed_args reads such a line alike on both.

The check reads each script's source, so it holds on any Python, the ones that read such a line
well included; a script's own tests run it with an option among its arguments, which CI's Python
reads the old way. It follows a parser by the name it is given in a function, and fails where it
can't: an `add_argument` on something other than a name, or a positional's nargs not written out.

Run with `python3 tests/test_script_arguments.py` from the repository's root (standard library only).
"""

import ast
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
MAY_BE_EMPTY = ("*", "?")
READS = ("parse_args", "parse_known_args", "parse_intermixed_args", "parse_known_intermixed_args")
INTERMIXED = READS[2:]


def scripts():
    """Every Python file here that isn't a test's, outside `temp` and hidden folders."""
    for path in sorted(ROOT.rglob("*.py")):
        parts = path.relative_to(ROOT).parts
        if parts[0] == "temp" or any(p.startswith(".") for p in parts):
            continue
        if not path.name.startswith("test_") and path.name != "conftest.py" and "tests" not in parts:
            yield path


class Parsers(ast.NodeVisitor):
    """A source's parsers, each the name it has in its function: its positionals' nargs in order,
    and the methods that read a command line with it."""

    def __init__(self):
        self.where = ["<module>"]
        self.positionals = {}  # (function, name) -> [(line, nargs)]
        self.reads = {}  # (function, name) -> [method]
        self.unread = []  # what the check can't follow

    def visit_FunctionDef(self, node):
        self.where.append(node.name)
        self.generic_visit(node)
        self.where.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Call(self, node):
        self.generic_visit(node)
        if not isinstance(node.func, ast.Attribute):
            return
        of = node.func.value
        key = (self.where[-1], of.id) if isinstance(of, ast.Name) else None
        if node.func.attr in READS and key:
            self.reads.setdefault(key, []).append(node.func.attr)
        if node.func.attr != "add_argument":
            return
        first = node.args[0] if node.args else None
        if not key or not isinstance(first, ast.Constant) or not isinstance(first.value, str):
            self.unread.append(f"line {node.lineno}: add_argument on, or with, what isn't written out")
            return
        if first.value.startswith("-"):
            return  # an option
        nargs = next((k.value for k in node.keywords if k.arg == "nargs"), ast.Constant(None))
        if not isinstance(nargs, ast.Constant):
            self.unread.append(f"line {node.lineno}: {first.value}'s nargs isn't written out")
            return
        self.positionals.setdefault(key, []).append((node.lineno, nargs.value))


def problems(source):
    """What a script's source has that Pythons read differently, and what the check can't follow."""
    found = Parsers()
    found.visit(ast.parse(source))
    said = list(found.unread)
    for key, positionals in found.positionals.items():
        split = [line for line, nargs in positionals[1:] if nargs in MAY_BE_EMPTY]
        reads = found.reads.get(key, [])
        if split and not (reads and all(r in INTERMIXED for r in reads)):
            said.append(f"line {split[0]}: the parser {key[1]} in {key[0]} has a positional that may "
                        f"be empty after another, and is read with {', '.join(reads) or 'no call here'}: "
                        "read it with parse_intermixed_args (a subparser can't be: give it no such "
                        "positional)")
    return said


SPLIT = """
import argparse
def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("command")
    parser.add_argument("args", nargs={nargs})
    parser.add_argument("--step")
    return parser.{read}(argv)
"""


class ScriptArguments(unittest.TestCase):
    def test_no_script_reads_with_parse_args_a_parser_an_option_can_split(self):
        checked = 0
        for path in scripts():
            source = path.read_text(encoding="utf-8")
            if "argparse" not in source:
                continue
            checked += 1
            with self.subTest(script=str(path.relative_to(ROOT))):
                self.assertEqual(problems(source), [])
        self.assertGreater(checked, 4)  # the scripts are found: triage.py, file_review.py, mutate.py ...

    def test_the_check_names_a_parser_an_option_can_split_unless_it_is_read_intermixed(self):
        for nargs in ('"*"', '"?"'):
            for read in ("parse_args", "parse_known_args"):
                [said] = problems(SPLIT.format(nargs=nargs, read=read))
                self.assertIn(f"the parser parser in main has a positional that may be empty after "
                              f"another, and is read with {read}", said)
            for read in INTERMIXED:
                self.assertEqual(problems(SPLIT.format(nargs=nargs, read=read)), [])
        # a positional that takes one or more is read alike everywhere, and so is one alone
        for nargs in ('"+"', "2", "None"):
            self.assertEqual(problems(SPLIT.format(nargs=nargs, read="parse_args")), [])
        alone = SPLIT.replace('    parser.add_argument("command")\n', "")
        self.assertEqual(problems(alone.format(nargs='"*"', read="parse_args")), [])
        # a subparser is read by its parent: nothing reads it intermixed
        sub = SPLIT.format(nargs='"*"', read="parse_intermixed_args").replace(
            "    return", '    s = parser.add_subparsers().add_parser("run")\n'
            '    s.add_argument("one")\n    s.add_argument("more", nargs="*")\n    return')
        [said] = problems(sub)
        self.assertIn("the parser s in main", said)
        self.assertIn("read with no call here", said)

    def test_the_check_fails_where_it_cant_follow_a_parser(self):
        for line, needle in (('    parsers["a"].add_argument("x")', "add_argument on, or with"),
                             ("    parser.add_argument(NAME)", "add_argument on, or with"),
                             ('    parser.add_argument("x", nargs=MANY)', "x's nargs isn't written out")):
            source = SPLIT.format(nargs='"+"', read="parse_args").replace("    return", line + "\n    return")
            [said] = problems(source)
            self.assertIn(needle, said)


if __name__ == "__main__":
    unittest.main()
