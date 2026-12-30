"""Tests for coverage_report.py: what counts and its area, V8's block coverage made into lines and
branches (from ranges written here, and from node itself on a small script), the totals and their
table, and a measured run of a tiny tree.

    python -m pytest ci/test_coverage.py

Needs pytest; the measured run's test, coverage.py as well; the tests that run node skip without it.
"""

import json
import os
import shutil
import subprocess
import textwrap
from pathlib import Path

import coverage_report
import pytest
from coverage_report import File

ROOT = Path(__file__).resolve().parent.parent

# ---- what counts ---------------------------------------------------------------------------------


def test_a_file_has_one_area_and_a_tests_file_none():
    areas = {
        "skills/review/file_review.py": "skills/review",
        "skills/mutation/plugins/mutation_change.py": "skills/mutation",
        "skills/shared.py": "skills",
        "messages/messages.js": "messages",
        "messages/messages.py": "messages",
        "web/deep/er/app.mjs": "web",
        "ci/coverage_report.py": "ci",
        "tool.py": "(top)",
    }
    assert {rel: coverage_report.area_of(rel) for rel in areas} == areas
    for rel in ("skills/review/test_file_review.py", "messages/test_cases.js", "conftest.py",
                "tests/test_skill_frontmatter.py", "tests/helper.py", "skills/x/tests/helper.py",
                "temp/tmp.x/edit.py", ".github/tool.py", "web/node_modules/a/index.js",
                "skills/review/SKILL.md", "statusline.sh", "messages/cases.json"):  # fmt: skip
        assert coverage_report.area_of(rel) is None, rel


def test_the_files_measured_are_found_in_the_tree_whether_or_not_a_test_runs_them(tmp_path):
    for rel in ("skills/a/tool.py", "skills/a/test_tool.py", "skills/a/SKILL.md", "web/app.js",
                "web/test_app.js", "web/node_modules/dep/index.js", "temp/tmp.x/venv/lib/site.py",
                ".hidden/x.py", "tests/test_all.py", "top.py"):  # fmt: skip
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("")
    assert coverage_report.code_files(tmp_path, coverage_report.PYTHON) == ["skills/a/tool.py", "top.py"]
    assert coverage_report.code_files(tmp_path, coverage_report.JAVASCRIPT) == ["web/app.js"]


def test_every_file_measured_here_has_an_area_of_this_repositorys():
    """The areas are the skills' folders and the top-level folders with code: none is a stray."""
    found = {coverage_report.area_of(rel) for rel in
             coverage_report.code_files(ROOT, coverage_report.PYTHON + coverage_report.JAVASCRIPT)}  # fmt: skip
    assert {"ci", "messages", "skills/mutation", "skills/review"} <= found
    assert all(a.startswith("skills/") or a == coverage_report.TOP or (ROOT / a).is_dir() for a in found), found


# ---- JavaScript: what is code ----------------------------------------------------------------------

SCRIPT = r"""#!/usr/bin/env node
// a comment
const a = "// in a string"; /* after */
/* over
   lines */
const re = /[/*]+\//g, half = a / 2; // divided
const t = `a ${ {b: "}"}.b /* inside */ } // still text
second ${a}`; // done

if (a) /\/\/ x/.test(a);
"""


def code_of(text):
    """Each line's code, its white space dropped."""
    code = coverage_report.js_code(text)
    return "".join(c for c, k in zip(text, code) if k or c == "\n").split("\n")


def test_code_is_what_is_not_blank_and_not_in_a_comment():
    assert code_of(SCRIPT) == [
        "",
        "",
        'consta="//inastring";',
        "",
        "",
        r"constre=/[/*]+\//g,half=a/2;",
        'constt=`a${{b:"}"}.b}//stilltext',
        "second${a}`;",
        "",
        r"if(a)/\/\/x/.test(a);",
        "",
    ]


def test_a_comment_or_a_string_left_open_ends_with_the_text():
    assert code_of("a = 1; /* never closed\nb = 2;") == ["a=1;", ""]
    assert code_of("a = 'open\nb = `open ${") == ["a='open", "b=`open${"]
    assert code_of("a = b / c\n// d") == ["a=b/c", ""]


# ---- JavaScript: V8's ranges into lines and branches ----------------------------------------------

TWO_PATHS = """\
const s = "\U0001f600";
function f(x) {
    if (x) {
        return 1;
    }
    return 2;
}
function g() {
    return 3;
}
"""


def at(text, piece):
    """The piece's range in `text` as V8 counts it, in UTF-16 code units."""

    def units(s):
        return len(s.encode("utf-16-le")) // 2

    i = text.index(piece)
    return {"startOffset": units(text[:i]), "endOffset": units(text[: i + len(piece)])}


def function(name, *ranges, block=True):
    return {"functionName": name, "isBlockCoverage": block,
            "ranges": [{**r, "count": count} for r, count in ranges]}  # fmt: skip


def loaded(text, f_ranges):
    """A process's functions for TWO_PATHS: the script ran once, g never, f as given."""
    g = "function g() {\n    return 3;\n}"
    return [function("", (at(text, text), 1)), function("f", *f_ranges),
            function("g", (at(text, g), 0), block=False)]  # fmt: skip


F = TWO_PATHS[TWO_PATHS.index("function f") : TWO_PATHS.index("function g") - 1]
THEN = "{\n        return 1;\n    }"
REST = "\n    return 2;\n"
# f(0) twice: its `if` never held. f(1) once: it always held, so V8 names only what follows it.
NEVER_HELD = loaded(TWO_PATHS, [(at(TWO_PATHS, F), 2), (at(TWO_PATHS, THEN), 0)])
ALWAYS_HELD = loaded(TWO_PATHS, [(at(TWO_PATHS, F), 1), (at(TWO_PATHS, REST), 0)])


def measure(text, *loads):
    f = coverage_report.v8_file("web", text, list(loads))
    return sorted(f.reached), sorted(f.missed), f.branches, f.taken


def test_a_line_is_unreached_when_all_its_code_lies_in_ranges_that_never_ran():
    # line 3, `if (x) {`, has code outside the block that never ran; lines 4 and 5 don't
    assert measure(TWO_PATHS, NEVER_HELD) == ([1, 2, 3, 6, 7], [4, 5, 8, 9, 10], 1, 0)
    assert measure(TWO_PATHS, ALWAYS_HELD) == ([1, 2, 3, 4, 5, 7], [6, 8, 9, 10], 1, 0)


def test_processes_are_put_together_and_a_block_one_left_out_ran_as_often_as_what_holds_it():
    """Each process alone leaves one block out; together both are taken, since the block a process
    doesn't name ran whenever its function did."""
    assert measure(TWO_PATHS, NEVER_HELD, ALWAYS_HELD) == ([1, 2, 3, 4, 5, 6, 7], [8, 9, 10], 2, 2)


def test_a_script_no_process_loaded_has_its_lines_none_reached_and_no_branches():
    assert measure(TWO_PATHS) == ([], [1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 0, 0)
    assert measure("// only a comment\n\n") == ([], [], 0, 0)


def test_ranges_are_counted_in_utf16_units():
    """Three characters outside the basic plane before a function that never ran: its range starts
    three units later than its characters do, and it is still the function's line that is unreached."""
    text = 'const s = "\U0001f600\U0001f600\U0001f600";\nfunction g() {}\nconst t = 1;\n'
    load = [function("", (at(text, text), 1)), function("g", (at(text, "function g() {}"), 0), block=False)]
    assert at(text, "function g() {}")["startOffset"] == text.index("function g") + 3
    assert measure(text, load) == ([1, 3], [2], 0, 0)


def test_the_scripts_read_are_the_trees_own_measured_ones(tmp_path):
    v8 = tmp_path / "out" / "v8"
    v8.mkdir(parents=True)
    tree = tmp_path / "tree"
    functions = [function("", ({"startOffset": 0, "endOffset": 9}, 1))]

    def script(url):
        return {"scriptId": "1", "url": url, "functions": functions}

    (v8 / "coverage-1.json").write_text(json.dumps({"result": [
        script("node:internal/modules/cjs/loader"), script(f"file://{tree}/web/app.js"),
        script(f"file://{tree}/web/test_app.js"), script(f"file://{tree}/web/with%20space.js"),
        script("file:///elsewhere/app.js")]}))  # fmt: skip
    (v8 / "coverage-2.json").write_text(json.dumps({"result": [script(f"file://{tree}/web/app.js")]}))
    assert coverage_report.v8_scripts(tree, v8) == {
        "web/app.js": [functions, functions], "web/with space.js": [functions]}  # fmt: skip


SAMPLE = """\
// a comment line
"use strict";
function sign(n) {
    if (n > 0) {
        return "positive";
    } else {
        return "not positive";
    }
}

function never() {
    return 1;
}
/* a block comment
   over two lines */
function parity(n) {
    if (n % 2) {
        return "odd";
    } else {
        return "even";
    }
}
sign(1);
sign(2);
parity(1);
parity(2);
parity(3);
"""


def test_node_itself_on_a_small_script(tmp_path):
    """V8's own ranges, as the node here writes them: the branch never taken and the function never
    called are unreached, the comments and the blank line are no lines at all."""
    node = shutil.which("node")
    if not node:
        pytest.skip("no node on this machine (CI has it)")
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "sample.js").write_text(SAMPLE)
    (tmp_path / "web" / "idle.js").write_text("function idle() {\n    return 1;\n}\n")
    v8 = tmp_path / "v8"
    subprocess.run([node, str(tmp_path / "web" / "sample.js")], check=True, timeout=60,
                   env=dict(os.environ, NODE_V8_COVERAGE=str(v8)))  # fmt: skip
    files = coverage_report.javascript_files(tmp_path, v8)
    assert sorted(files) == ["web/idle.js", "web/sample.js"]
    f = files["web/sample.js"]
    assert f.area == "web"
    assert f.reached | f.missed == set(range(2, 10)) | set(range(11, 14)) | set(range(16, 28))
    assert {7, 11, 12, 13} <= f.missed and not f.missed & {2, 3, 4, 5, 16, 17, 18, 20, 23, 24, 25, 26, 27}
    # parity's two branches ran, one more often than the other (V8 joins neighbors that ran equally
    # often into one range); sign's second never did
    assert f.taken >= 2 and f.branches > f.taken
    idle = files["web/idle.js"]
    assert (idle.reached, idle.missed, idle.branches) == (set(), {1, 2, 3}, 0)


# ---- totals and the table --------------------------------------------------------------------------

FILES = {
    "skills/a/x.py": File("skills/a", {1, 2, 3}, {5, 6, 9}, 2, 1),
    "skills/a/y.py": File("skills/a", {1}, set(), 0, 0),
    "messages/m.js": File("messages", set(range(1, 1101)), set(range(1101, 1235)), 0, 0),
}
TOTALS = {
    "messages": {"files": 1, "lines": 1234, "reached": 1100, "branches": 0, "taken": 0},
    "skills/a": {"files": 2, "lines": 7, "reached": 4, "branches": 2, "taken": 1},
}
SUMMARY = """\
## Coverage

| Area | Files | Lines | Lines reached | Branches | Branches reached |
|---|---:|---:|---:|---:|---:|
| messages | 1 | 89.1% | 1,100 of 1,234 | — | — |
| skills/a | 2 | 57.1% | 4 of 7 | 50.0% | 1 of 2 |
| **all** | 3 | 89.0% | 1,104 of 1,241 | 50.0% | 1 of 2 |
"""


def test_the_totals_are_by_area_and_the_table_ends_with_all_of_them():
    by_area = coverage_report.totals(FILES)
    assert by_area == TOTALS and list(by_area) == ["messages", "skills/a"]
    assert coverage_report.total(by_area) == {"files": 3, "lines": 1241, "reached": 1104, "branches": 2, "taken": 1}
    assert coverage_report.summary(by_area) == SUMMARY
    assert coverage_report.summary(by_area, ["skills/a/z.py", "w.py"]) == SUMMARY + (
        "\n**Not measured** (in no figure above): `skills/a/z.py`, `w.py`.\n")  # fmt: skip
    assert coverage_report.summary({}).endswith("| **all** | 0 | — | — | — | — |\n")


def test_each_files_row_has_its_counts_and_the_stretches_not_reached():
    rows = coverage_report.file_rows(FILES)
    assert [r["path"] for r in rows] == ["messages/m.js", "skills/a/x.py", "skills/a/y.py"]
    assert rows[0]["missed"] == [[1101, 1234]]
    assert rows[1] == {"path": "skills/a/x.py", "area": "skills/a", "files": 1, "lines": 6, "reached": 3,
                       "branches": 2, "taken": 1, "missed": [[5, 6], [9, 9]]}  # fmt: skip


# ---- a measured run ----------------------------------------------------------------------------------

TREE = {
    "skills/demo/tool.py": """\
        import sys


        def sign(n):
            if n > 0:
                return "positive"
            return "not positive"


        def unused():
            return 0


        if __name__ == "__main__":
            print(sign(int(sys.argv[1])))
        """,
    # the tool runs only as a command, from another folder: measured in a process of its own
    "skills/demo/test_tool.py": """\
        import subprocess
        import sys
        from pathlib import Path


        def test_the_command_prints_the_sign(tmp_path):
            tool = Path(__file__).parent / "tool.py"
            ran = subprocess.run([sys.executable, str(tool), "3"], capture_output=True, text=True, cwd=tmp_path)
            assert ran.stdout == "positive\\n", ran.stderr
        """,
    "skills/demo/never.py": """\
        X = 1


        def f():
            return X
        """,
    "tests/test_top.py": """\
        def test_nothing():
            assert True
        """,
    "web/app.js": """\
        function half(n) {
            if (n % 2) {
                return null;
            }
            return n / 2;
        }
        module.exports = {half};
        """,
    "web/idle.js": """\
        function idle() {
            return 1;
        }
        """,
    "web/test_app.js": """\
        const {half} = require("./app.js");
        if (half(4) !== 2) process.exit(1);
        """,
    "web/test_app.py": """\
        import shutil
        import subprocess
        from pathlib import Path

        import pytest


        def test_half():
            node = shutil.which("node")
            if not node:
                pytest.skip("no node")
            assert subprocess.run([node, str(Path(__file__).parent / "test_app.js")], timeout=60).returncode == 0
        """,
}


def test_a_run_measures_the_tests_processes_and_the_report_totals_them_by_area(tmp_path, monkeypatch, capsys):
    pytest.importorskip("coverage")
    tree, out, shown = tmp_path / "tree", tmp_path / "out", tmp_path / "job-summary.md"
    for rel, text in TREE.items():
        (tree / rel).parent.mkdir(parents=True, exist_ok=True)
        (tree / rel).write_text(textwrap.dedent(text))
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(shown))
    where = ["--root", str(tree), "--out", str(out)]

    assert coverage_report.main([*where, "report"]) == 1, "nothing measured yet"
    assert "nothing measured" in capsys.readouterr().out and not shown.exists()

    assert coverage_report.main([*where, "run", "-q", "-p", "no:cacheprovider"]) == 0
    assert coverage_report.main([*where, "report"]) == 0
    node = bool(shutil.which("node"))
    totals = json.loads((out / "totals.json").read_text())
    assert list(totals) == ["skills/demo", "web"]
    demo = totals["skills/demo"]
    assert (demo["files"], demo["lines"], demo["reached"]) == (2, 12, 7)
    assert demo["branches"] >= 2 and 0 < demo["taken"] < demo["branches"]
    assert totals["web"] == {"files": 2, "lines": 10, "reached": 5 if node else 0,
                             "branches": 1 if node else 0, "taken": 0}  # fmt: skip
    rows = {r["path"]: r for r in json.loads((out / "files.json").read_text())}
    assert sorted(rows) == ["skills/demo/never.py", "skills/demo/tool.py", "web/app.js", "web/idle.js"]
    assert rows["skills/demo/tool.py"]["missed"] == [[7, 7], [11, 11]]
    assert rows["skills/demo/never.py"]["missed"] == [[1, 1], [4, 5]]
    assert rows["web/app.js"]["missed"] == ([[3, 4]] if node else [[1, 7]])
    summary = (out / "summary.md").read_text()
    assert summary == coverage_report.summary(totals) and "| skills/demo | 2 | 58.3% | 7 of 12 |" in summary
    assert shown.read_text() == summary and summary in capsys.readouterr().out
    assert not list(tree.rglob("__pycache__")), "the run's Python writes no bytecode"

    # a second run starts from nothing: the first one's data isn't counted again
    (tree / "web" / "test_app.py").unlink()
    assert coverage_report.main([*where, "run", "-q", "-p", "no:cacheprovider"]) == 0
    assert coverage_report.main([*where, "report"]) == 0
    assert json.loads((out / "totals.json").read_text())["web"]["reached"] == 0


def test_a_python_file_coverage_has_no_figures_for_is_named(tmp_path, monkeypatch):
    out = tmp_path / "out"
    (out / "data" / "v8").mkdir(parents=True)
    (out / "data" / "v8" / "coverage-1.json").write_text('{"result": []}')
    (tmp_path / "ci").mkdir()
    (tmp_path / "ci" / "tool.py").write_text("X = 1\n")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    assert coverage_report.main(["--root", str(tmp_path), "--out", str(out), "report"]) == 0
    assert (out / "summary.md").read_text().endswith("**Not measured** (in no figure above): `ci/tool.py`.\n")
    with pytest.raises(SystemExit):
        coverage_report.main(["--root", str(tmp_path), "report", "extra"])
