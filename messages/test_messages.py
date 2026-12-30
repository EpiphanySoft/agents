"""messages.py against cases.json, and messages.js against the same cases (test_cases.js, with node):
the two formatters make the same words and the same parts, or refuse the same templates and values."""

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
    """Each case as a table of one message, loaded with the case's tags: a template the table
    refuses when it loads and values it refuses when asked are both the case's error."""
    tags = case.get("tags", ())

    def table():
        return Messages({"case": case["template"]}, tags=tags)

    if case.get("error"):
        with pytest.raises(MessageError):
            table().format("case", case["values"])
        with pytest.raises(MessageError):
            table().format_parts("case", case["values"])
        with pytest.raises(MessageError):
            format_template(case["template"], case["values"], tags=tags)
    else:
        assert table().format("case", case["values"]) == case["text"]
        assert table().format_parts("case", case["values"]) == case["parts"]
        assert format_template(case["template"], case["values"], tags=tags) == case["text"]


def test_every_case_that_makes_text_says_its_parts_and_the_parts_join_to_the_text():
    def joined(parts):
        return "".join(p if isinstance(p, str) else p["text"] if "value" in p else joined(p["parts"]) for p in parts)

    for case in CASES:
        assert ("error" in case) != ("text" in case and "parts" in case), case["template"]
        if "parts" in case:
            assert joined(case["parts"]) == case["text"], case["template"]


def test_a_table_checks_every_template_when_loaded_and_names_the_code_in_its_errors():
    m = Messages({"files-removed": "{n, plural, one {# file removed} other {# files removed}}",
                  "named": "{a} {b, select, x {{c}} other {}}",
                  "tagged": "<fix>{d}</fix> {e, plural, other {<b>{f}</b>}}"}, tags=["fix", "b"])
    assert m.format("files-removed", {"n": 2}) == "2 files removed"
    assert m.format_parts("files-removed", {"n": 2}) == [{"value": "n", "text": "2"}, " files removed"]
    assert m.names("named") == {"a", "b", "c"}
    assert m.names("tagged") == {"d", "e", "f"}, "a tag's name isn't a value's"
    assert m.codes() == ["files-removed", "named", "tagged"]
    for asked in (m.format, m.format_parts, m.names):
        with pytest.raises(MessageError, match="no message"):
            asked("nope")
    with pytest.raises(MessageError, match="^bad-one:"):
        Messages({"bad-one": "{x"})
    for asked in (m.format, m.format_parts):
        with pytest.raises(MessageError, match="^files-removed:"):
            asked("files-removed", {})


def test_a_tag_the_table_wasnt_given_fails_when_the_table_loads():
    with pytest.raises(MessageError, match="^sync-failed: tag <fix> isn't one of the table's tags"):
        Messages({"ok": "<b>fine</b>", "sync-failed": "Sync failed (<fix>Change Credentials</fix>)"}, tags=["b"])
    with pytest.raises(MessageError, match="tag <fix>"):
        format_template("<fix>x</fix>")
    assert format_template("<fix>x</fix>", tags={"fix"}) == "x"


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
