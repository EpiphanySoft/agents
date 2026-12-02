"""Changes to text nothing reads, dropped from mutmut's mutants/ before any runs: a change whose
only differences are in a string literal that is the value of a keyword argument the config names
(`unread_text.keywords`, such as a read's reason), or anywhere in the arguments of a call it names
(`unread_text.calls`, fnmatch patterns of the called name, such as `log.info`: a diagnostic, its
message, values and keywords alike). No test is meant to tell such a change from the code, so it
is not generated: taken out of mutmut's .meta files, so mutmut neither runs nor counts it, and
named in mutants/unread.txt for the run's records.

mutate.py passes the rule as `$MUTATION_UNREAD` (JSON {"keywords": [...], "calls": [...]}) to
mutmut's launcher (plugins/mutation_launch.py), which drops the changes once mutmut has made
them, before it lists them, and to plugins/mutation_diffs.py, so a plan never names them. Only
the standard library: it runs with the tree's Python."""

import ast
import fnmatch
import json
import os
from pathlib import Path

UNREAD = "unread.txt"  # in mutants/: the changes dropped, by name, one a line


def rule_from_env() -> dict | None:
    """The rule from `$MUTATION_UNREAD`, or None for none (unset, empty or unreadable)."""
    try:
        rule = json.loads(os.environ.get("MUTATION_UNREAD") or "null")
    except ValueError:
        return None
    if not isinstance(rule, dict) or not (rule.get("keywords") or rule.get("calls")):
        return None
    return {"keywords": list(rule.get("keywords", [])), "calls": list(rule.get("calls", []))}


def called(func: ast.expr) -> str | None:
    """A call's dotted name (`self.log.info`), or None when it isn't one (a call's result)."""
    parts = []
    while isinstance(func, ast.Attribute):
        parts.append(func.attr)
        func = func.value
    if not isinstance(func, ast.Name):
        return None
    return ".".join([func.id, *reversed(parts)])


def is_unread_call(func: ast.expr, patterns: list[str]) -> bool:
    """Whether a call's name, or its tail after a dot (`log.info` of `self.log.info`), matches
    one of the patterns."""
    name = called(func)
    if not name:
        return False
    parts = name.split(".")
    tails = [".".join(parts[i:]) for i in range(len(parts))]
    return any(fnmatch.fnmatchcase(t, p) for t in tails for p in patterns)


def _texts(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant | ast.JoinedStr)


def _same(a, b, rule: dict, text: bool, found: list) -> bool:
    """Whether `a` and `b` are the same but for string literals where `text` allows them to
    differ and the arguments of a call the rule names, each such difference added to `found`."""
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(_same(x, y, rule, text, found) for x, y in zip(a, b))
    if not isinstance(a, ast.AST):
        return a == b
    if isinstance(a, ast.Constant):
        if type(a.value) is type(b.value) and a.value == b.value:
            return True
        if text and isinstance(a.value, str) and isinstance(b.value, str):
            found.append(a)
            return True
        return False
    if isinstance(a, ast.Call) and is_unread_call(a.func, rule["calls"]):
        if not _same(a.func, b.func, rule, False, found):
            return False
        if _dumped(a) != _dumped(b):  # any change to its arguments: the call itself stays
            found.append(a)
        return True
    for field in a._fields:
        x, y = getattr(a, field, None), getattr(b, field, None)
        if isinstance(a, ast.keyword) and field == "value" and a.arg in rule["keywords"]:
            ok = _same(x, y, rule, _texts(x), found)
        elif isinstance(a, ast.JoinedStr) and field == "values":  # an f-string's own text
            ok = len(x) == len(y) and all(
                _same(p, q, rule, text and isinstance(p, ast.Constant), found)
                for p, q in zip(x, y)
            )
        else:
            ok = _same(x, y, rule, False, found)
        if not ok:
            return False
    return True


def _dumped(call: ast.Call) -> list[str]:
    """A call's arguments, positional and keyword, as Python's ast prints them (no positions)."""
    return [ast.dump(x) for x in (*call.args, *call.keywords)]


def text_only(orig: ast.AST, mutant: ast.AST, rule: dict) -> bool:
    """Whether a function's change differs from it only in text nothing reads: a string literal
    given to a keyword the rule names, or the arguments of a call it names (its name aside)."""
    found: list = []
    for field in orig._fields:
        if field == "name":
            continue
        if not _same(getattr(orig, field, None), getattr(mutant, field, None), rule, False, found):
            return False
    return bool(found)


def functions(tree: ast.Module) -> dict[str, ast.AST]:
    """A mutated module's functions by name: its own and its classes' methods, as mutmut writes
    each change's function (`x_total__mutmut_3`) beside the unchanged one (`..._orig`)."""
    out = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            out[node.name] = node
        elif isinstance(node, ast.ClassDef):
            for inner in node.body:
                if isinstance(inner, ast.FunctionDef | ast.AsyncFunctionDef):
                    out[inner.name] = inner
    return out


def unread_in(source: str, names: list[str], rule: dict) -> list[str]:
    """Of the changes named (mutmut's names, `pkg.money.x_total__mutmut_3`), those to text nothing
    reads, in a module mutmut made (`source`)."""
    try:
        by_name = functions(ast.parse(source))
    except SyntaxError:
        return []
    out = []
    for name in names:
        own = name.rpartition(".")[2]
        orig = by_name.get(own.rpartition("__mutmut_")[0] + "__mutmut_orig")
        mutant = by_name.get(own)
        if orig is not None and mutant is not None and text_only(orig, mutant, rule):
            out.append(name)
    return out


def drop(mutants: Path, rule: dict | None) -> set[str]:
    """Each change to text nothing reads taken out of the .meta files under `mutants`, as mutmut
    writes them, and named in its `UNREAD`: every change dropped so far, by name."""
    path = mutants / UNREAD
    gone = set(path.read_text().split()) if path.exists() else set()
    if not rule:
        return gone
    for meta in sorted(mutants.rglob("*.meta")):
        module = meta.with_suffix("")
        data = json.loads(meta.read_text())
        keys = data.get("exit_code_by_key", {})
        if not keys or not module.exists():
            continue
        these = unread_in(module.read_text(), list(keys), rule)
        if not these:
            continue
        for field in ("exit_code_by_key", "durations_by_key", "estimated_durations_by_key",
                      "type_check_error_by_key"):  # fmt: skip
            for name in these:
                data.get(field, {}).pop(name, None)
        meta.write_text(json.dumps(data, indent=4))  # as mutmut writes it
        gone.update(these)
    if gone:
        path.write_text("".join(f"{n}\n" for n in sorted(gone)))
    return gone
