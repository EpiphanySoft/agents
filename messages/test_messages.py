"""messages.py against cases.json, and messages.js against the same cases (test_cases.js, with node):
the two formatters make the same words and the same parts, or refuse the same templates and values."""

import json
import os
import shutil
import subprocess
import sys
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from messages import MessageError, Messages, english_plural, format_template, parse  # noqa: E402

DATA = json.load(open(os.path.join(HERE, "cases.json"), encoding="utf-8"))

# The cases' types, the same in test_cases.js (cases.json's "about" says what each makes).
TYPES = {
    "money": lambda value, style: f"${value}" if style is None else f"{value} USD" if style == "code" else f"{value} ({style})",
    "date": lambda value, style: f"{value[5:7]}/{value[8:10]}/{value[:4]}",
    "bad": lambda value, style: 5,
}


def numbered(row):
    """A row of cases.json's "numbers" as a case: its number through {n, number} with its style."""
    case = {"template": "{n, number, %s}" % row["style"] if "style" in row else "{n, number}",
            "values": {"n": row["number"]}}  # fmt: skip
    if "error" in row:
        return {**case, "error": row["error"]}
    return {**case, "text": row["text"], "parts": [{"value": "n", "text": row["text"], "type": "number"}]}


CASES = DATA["cases"] + [numbered(row) for row in DATA["numbers"]]


def special(value):
    """A value as the case means it: {"special": "NaN"} is that number, which JSON can't write."""
    return float(value["special"]) if isinstance(value, dict) and list(value) == ["special"] else value


def case_id(i, case):
    """A case's id: its place, then the start of its template and of its values, in printable ASCII
    with no backslash (a "?" for anything else). pytest reads a backslash in an id given to it as an
    argument as an escape, and writes one for every character outside ASCII, so a test whose id has
    one can't be chosen by its id: a mutation run, which gives each change its tests by id, then
    runs none of them."""
    text = f"{i}:{case['template'][:40]}:{json.dumps(case['values'])[:40]}"
    return "".join(c if " " <= c <= "~" and c != "\\" else "?" for c in text)


CASE_IDS = [case_id(i, case) for i, case in enumerate(CASES)]


def test_every_cases_id_can_be_given_to_pytest_as_an_argument():
    assert len(set(CASE_IDS)) == len(CASES)
    for name in CASE_IDS:
        assert name.isascii() and name.isprintable() and "\\" not in name, name
    assert case_id(7, {"template": "a\\b \u0661\n", "values": {"n": "\u0661\n"}}) == '7:a?b ??:{"n": "?u0661?n"}'


def refusal(make):
    """The message of the MessageError `make` ends with, a " read as a ', as a case's "error" is."""
    with pytest.raises(MessageError) as refused:
        make()
    return str(refused.value).replace('"', "'")


@pytest.mark.parametrize("case", CASES, ids=CASE_IDS)
def test_python_makes_each_case(case):
    """Each case as a table of one message, loaded with the case's tags and types: a template the
    table refuses when it loads and values it refuses when asked are both the case's error, in the
    case's words, which a table puts its code before."""
    given = {"tags": case.get("tags", ()), "types": {name: TYPES[name] for name in case.get("types", ())}}
    values = {name: special(value) for name, value in case["values"].items()}

    def table():
        return Messages({"case": case["template"]}, **given)

    if "error" in case:
        assert refusal(lambda: table().format("case", values)).startswith("case: " + case["error"])
        assert refusal(lambda: table().format_parts("case", values)).startswith("case: " + case["error"])
        assert refusal(lambda: format_template(case["template"], values, **given)).startswith(case["error"])
    else:
        assert table().format("case", values) == case["text"]
        assert table().format_parts("case", values) == case["parts"]
        assert format_template(case["template"], values, **given) == case["text"]


def test_every_case_that_makes_text_says_its_parts_and_the_parts_join_to_the_text():
    def joined(parts):
        return "".join(p if isinstance(p, str) else p["text"] if "value" in p else joined(p["parts"]) for p in parts)

    for case in CASES:
        assert ("error" in case) != ("text" in case and "parts" in case), case["template"]
        if "parts" in case:
            assert joined(case["parts"]) == case["text"], case["template"]
        else:  # the refusal's words, whole: a " in them would never match (it is read as a ')
            words = case["error"]
            assert isinstance(words, str) and words and words == words.strip() and '"' not in words, case["template"]


def test_a_table_checks_every_template_when_loaded_and_names_the_code_in_its_errors():
    m = Messages({"files-removed": "{n, plural, one {# file removed} other {# files removed}}",
                  "named": "{a} {b, select, x {{c}} other {}}",
                  "tagged": "<fix>{d}</fix> {e, plural, other {<b>{f}</b> {g, number} {h, money}}}"},
                 tags=["fix", "b"], types={"money": TYPES["money"]})  # fmt: skip
    assert m.format("files-removed", {"n": 2}) == "2 files removed"
    assert m.format_parts("files-removed", {"n": 2}) == [{"value": "n", "text": "2", "type": "number"}, " files removed"]
    assert m.names("named") == {"a", "b", "c"}
    assert m.names("tagged") == {"d", "e", "f", "g", "h"}, "a tag's name isn't a value's, nor is a type's"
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
    for given in (Messages, format_template):  # one name alone would be read as its letters
        with pytest.raises(MessageError, match="tags are a list of names, not 'fix'"):
            given({"a": "<f>x</f>"} if given is Messages else "<f>x</f>", tags="fix")


def test_a_type_with_no_function_fails_when_the_table_loads_and_a_built_in_isnt_a_projects():
    with pytest.raises(MessageError, match="^due: type 'date' has no function"):
        Messages({"ok": "{n, number}", "due": "Due {d, date}"}, types={"money": TYPES["money"]})
    for name in ("number", "plural", "select"):
        with pytest.raises(MessageError, match=f"type '{name}' is built in"):
            Messages({}, types={name: TYPES["money"]})
    with pytest.raises(MessageError, match="type 'money' is given a function, not '\\$'"):
        Messages({}, types={"money": "$"})
    with pytest.raises(MessageError, match="type 'bad' made 5 of 'a', not text"):
        Messages({"c": "{a, bad}"}, types=TYPES).format("c", {"a": 1})
    seen = []
    m = Messages({"c": "{a, money}{b, money, in words }"}, types={"money": lambda value, style: seen.append((value, style)) or ""})
    assert m.format("c", {"a": Decimal("1.50"), "b": None}) == ""
    assert seen == [(Decimal("1.50"), None), (None, "in words")], "the value as given, and the style or None"
    with pytest.raises(ZeroDivisionError):  # a function that fails by an error of its own: that error, as it is
        Messages({"c": "{a, boom}"}, types={"boom": lambda value, style: 1 / 0}).format("c", {"a": 1})


def test_a_bool_is_refused_before_it_is_read_as_the_int_it_is():
    for template in ("{n}", "{n, number}", "{n, number, ::.00}", "{n, plural, other {#}}"):
        for flag in (True, False):
            with pytest.raises(MessageError, match="not (True|False)"):
                format_template(template, {"n": flag})


def test_pythons_own_numbers_follow_the_same_rules():
    def number(value, style=""):
        return format_template("{n, number%s}" % (", " + style if style else ""), {"n": value})

    # an int past 2^53 is exact here, and still given as a string: the other side can't hold it
    assert number(2**53 - 1) == "9,007,199,254,740,991" and number(str(2**53 + 1)) == "9,007,199,254,740,993"
    for past in (2**53, -(2**53), 2**53 + 1, 10**30, float(2**53), 1e16, 1.7e308):
        with pytest.raises(MessageError, match="past 2\\^53 is given as a string of digits"):
            number(past)
        with pytest.raises(MessageError, match="past 2\\^53"):
            format_template("{n}", {"n": past})
    for never in (float("nan"), float("inf"), float("-inf"), Decimal("NaN"), Decimal("Infinity"), Decimal("-Infinity")):
        with pytest.raises(MessageError, match="a number is finite"):
            number(never)
        with pytest.raises(MessageError, match="a number is finite"):
            format_template("{n}", {"n": never})
    # a Decimal is taken as it is: its own digits, its exponent written out
    assert number(Decimal("1234.50")) == "1,234.50" and number(Decimal("1E+3")) == "1,000"
    assert number(Decimal("1.5E-7")) == "0.00000015" and number(Decimal("-0.00")) == "0.00"
    assert number(Decimal("2.675"), "::.00") == "2.68" and number(Decimal("2.665"), "::.00") == "2.66"
    assert number(Decimal("2.665"), "::.00 rounding-mode-half-up") == "2.67"
    assert number(Decimal("1" + "0" * 40 + ".125"), "::.00") == "10," + "000," * 12 + "000.12", "past a context's 28 digits"
    long = "1" + "0" * 5000  # more digits than int() takes from a string
    assert number(long) == number(Decimal(long)) == "100" + ",000" * 1666
    assert number(long + ".5", "::precision-integer rounding-mode-half-up") == "100" + ",000" * 1665 + ",001"
    vast = "1" + "0" * 1_000_000  # past the largest exponent a decimal context has unless given more (999999)
    assert number(vast + ".5", "::precision-integer rounding-mode-half-up") == "10" + ",000" * 333_332 + ",001"
    assert format_template("{n}", {"n": Decimal("1234.50")}) == "1234.50"
    assert format_template("{n}", {"n": Decimal("1E+3")}) == "1000"
    # the float's shortest form, never its binary value: 0.1 + 0.2 isn't 0.3, and says so
    assert number(0.1 + 0.2) == "0.30000000000000004" and number(0.1 + 0.2, "::.00") == "0.30"
    assert number(5e-324, "::.##") == "0" and number(5e-324).startswith("0." + "0" * 323 + "5")


def test_englishs_plural_rule_names_one_for_1_and_other_for_the_rest():
    assert [english_plural(n) for n in (1, 1.0, 0, 2, 1.5, -1)] == ["one", "one", "other", "other", "other", "other"]


def test_parse_gives_the_templates_nodes_as_its_docstring_names_them():
    assert parse("a {b} c") == ["a ", ("arg", "b"), " c"]
    assert parse("{n, number}{d, date, short}") == [("typed", "n", "number", None, None), ("typed", "d", "date", "short", None)]
    # a skeleton's places: the least, the most, the rounding
    assert parse("{n, number, ::.0# rounding-mode-half-up}") == [("typed", "n", "number", "::.0# rounding-mode-half-up", (1, 2, ROUND_HALF_UP))]
    assert parse("{n, number, ::precision-integer}") == [("typed", "n", "number", "::precision-integer", (0, 0, ROUND_HALF_EVEN))]
    assert parse("<b>{k, select, a {x} other {}}</b>") == [("tag", "b", [("select", "k", {"a": ["x"], "other": []})])]
    (kind, name, cases), = parse("{n, plural, =0 {none} other {# left}}")
    mark, words = cases["other"]
    assert (kind, name, cases["=0"], words) == ("plural", "n", ["none"], " left")
    assert not isinstance(mark, (str, tuple)), "a plural's # is a mark of its own, neither text nor an argument"
    assert parse("# left") == ["# left"], "outside a plural a # is text"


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
    assert f"{len(CASES)} cases, 0 failures" in run.stdout, "both sides ran every case"
