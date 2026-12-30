"""messages.py against cases.json, and messages.js against the same cases (test_cases.js, with node):
the two formatters make the same words, or refuse the same templates and values."""

import json
import os
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from messages import MessageError, Messages, format_template  # noqa: E402

CASES = json.load(open(os.path.join(HERE, "cases.json"), encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", CASES, ids=[f"{i}:{c['template'][:40]}" for i, c in enumerate(CASES)])
def test_python_makes_each_case(case):
    if case.get("error"):
        with pytest.raises(MessageError):
            format_template(case["template"], case["values"])
    else:
        assert format_template(case["template"], case["values"]) == case["text"]


def test_a_table_checks_every_template_when_loaded_and_names_the_code_in_its_errors():
    m = Messages({"files-removed": "{n, plural, one {# file removed} other {# files removed}}",
                  "named": "{a} {b, select, x {{c}} other {}}"})
    assert m.format("files-removed", {"n": 2}) == "2 files removed"
    assert m.names("named") == {"a", "b", "c"}
    assert m.codes() == ["files-removed", "named"]
    with pytest.raises(MessageError, match="no message"):
        m.format("nope", {})
    with pytest.raises(MessageError, match="^bad-one:"):
        Messages({"bad-one": "{x"})
    with pytest.raises(MessageError, match="^files-removed:"):
        m.format("files-removed", {})


def test_another_languages_plural_rule_is_used():
    def polish_ish(n):          # a rule of the caller's: "few" for 2 to 4
        return "one" if n == 1 else "few" if 2 <= n % 10 <= 4 else "other"
    m = Messages({"files": "{n, plural, one {# plik} few {# pliki} other {# plików}}"}, plural_rule=polish_ish)
    assert [m.format("files", {"n": n}) for n in (1, 3, 5)] == ["1 plik", "3 pliki", "5 plików"]


def test_javascript_makes_the_same_cases():
    node = shutil.which("node")
    if not node:
        pytest.skip("no node on this machine (CI has it)")
    run = subprocess.run([node, os.path.join(HERE, "test_cases.js")], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stdout + run.stderr
