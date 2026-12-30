"""Tests for coverage_report.py and coverage_impact.py: what counts and its area, V8's block coverage
made into lines and branches (from ranges written here, and from node itself on a small script),
the totals and their table, a measured run of a tiny tree, and the impact section from two
totals.json files: its groups, the areas always shown, another project's names, and a head that
passed by the CI shortcut. A stub `gh` on PATH in a temp directory stands in for GitHub: nothing
reaches it.

    python -m pytest ci/test_coverage.py

Needs pytest; the measured run's test, coverage.py as well; the tests that run node skip without it.
"""

import json
import os
import shutil
import subprocess
import textwrap
from pathlib import Path

import coverage_impact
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
    web = totals["web"]
    assert (web["files"], web["lines"]) == (2, 10)
    rows = {r["path"]: r for r in json.loads((out / "files.json").read_text())}
    assert sorted(rows) == ["skills/demo/never.py", "skills/demo/tool.py", "web/app.js", "web/idle.js"]
    assert rows["skills/demo/tool.py"]["missed"] == [[7, 7], [11, 11]]
    assert rows["skills/demo/never.py"]["missed"] == [[1, 1], [4, 5]]
    assert rows["web/idle.js"]["missed"] == [[1, 3]]
    if node:  # the branch its test never takes: its `return`, and its closing brace where V8 ends the block
        assert rows["web/app.js"]["missed"] in ([[3, 4]], [[3, 3]]) and web["branches"] > web["taken"]
    else:
        assert rows["web/app.js"]["missed"] == [[1, 7]] and (web["reached"], web["branches"]) == (0, 0)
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


# ---- the impact section ------------------------------------------------------------------------------

STUB_GH = textwrap.dedent("""\
    #!/usr/bin/env python3
    # A stand-in for gh that answers from store.json: the pull requests' heads, the runs of
    # the workflow (newest first), and each run's artifacts by name, each a folder's files.
    import json, os, sys
    root = os.environ["STUB_ROOT"]
    store = json.load(open(os.path.join(root, "store.json")))
    args = sys.argv[1:]
    with open(os.path.join(root, "gh-calls.jsonl"), "a") as log:
        log.write(json.dumps(args) + "\\n")

    def option(name):
        return args[args.index(name) + 1] if name in args else None

    def refuse(words):
        sys.stderr.write(words + "\\n")
        sys.exit(1)

    if store.get("refuses"):
        refuse(store["refuses"])
    if args[:2] == ["pr", "view"]:
        print(json.dumps({"headRefOid": store["prs"][args[2]]}))
    elif args[:2] == ["run", "list"]:
        if not store.get("workflow", True):
            refuse("HTTP 404: workflow tests.yml not found on the default branch "
                   "(https://api.github.com/repos/o/r/actions/workflows/tests.yml)")
        runs = [r for r in store["runs"]
                if r["conclusion"] == option("--status")
                and option("--commit") in (None, r["headSha"])
                and option("--branch") in (None, r["branch"])
                and option("--event") in (None, r["event"])]
        print(json.dumps([{"databaseId": r["databaseId"], "headSha": r["headSha"]}
                          for r in runs][:int(option("--limit"))]))
    elif args[:2] == ["run", "download"]:
        words = store.get("refused", {}).get(args[2] + " " + option("--name"))
        if words:
            refuse(words)
        kept = store["artifacts"].get(args[2])
        if not kept:
            refuse("no valid artifacts found to download")
        if option("--name") not in kept:
            refuse("no artifact matches any of the names or patterns provided")
        for name, content in kept[option("--name")].items():
            with open(os.path.join(option("--dir"), name), "w", encoding="utf-8") as f:
                f.write(content if isinstance(content, str) else json.dumps(content))
    else:
        sys.stderr.write("stub gh: unexpected call\\n")
        sys.exit(3)
    """)


def area(lines, reached, branches, taken, files=1, group=None):
    counts = {"files": files, "lines": lines, "reached": reached, "branches": branches, "taken": taken}
    return {**counts, "group": group} if group else counts


BEFORE = {"messages": area(200, 150, 40, 20), "skills/gone": area(10, 5, 0, 0),
          "skills/review": area(1000, 900, 300, 270)}  # fmt: skip
AFTER = {"ci": area(100, 96, 20, 19), "messages": area(200, 180, 40, 22),
         "skills/review": area(1000, 904, 300, 270)}  # fmt: skip
A, B, C = "a" * 40, "b" * 40, "c" * 40
HEAD = "| Area | Before (lines / branches) | After (lines / branches) | Gain (lines / branches) |\n|---|---|---|---|\n"
LEGEND = "\nLegend: ⭐ 95% and up, 🟢 80–95%, 🟡 60–80%, 🔴 under 60%.\n"
# skills/review moved 0.4 of a point in lines and not at all in branches: no row
MOVED = (
    HEAD
    + "| ci | — / — | ⭐ 96.0% / ⭐ 95.0% | — / — |\n"
    + "| messages | 75.0% / 50.0% | 🟢 90.0% / 🔴 55.0% | +15.0 / +5.0 |\n"
    + "| skills/gone | 50.0% / — | — / — | — / — |\n"
    + "| **all** | 87.2% / 85.3% | 🟢 90.8% / 🟢 86.4% | +3.6 / +1.1 |\n"
    + LEGEND
)
ALONE = (
    HEAD
    + "| ci | — / — | ⭐ 96.0% / ⭐ 95.0% | — / — |\n"
    + "| messages | — / — | 🟢 90.0% / 🔴 55.0% | — / — |\n"
    + "| skills/review | — / — | 🟢 90.4% / 🟢 90.0% | — / — |\n"
    + "| **all** | — / — | 🟢 90.8% / 🟢 86.4% | — / — |\n"
    + LEGEND
)


def run(number, sha, branch="master", event="push", conclusion="success"):
    return {"databaseId": number, "headSha": sha, "branch": branch, "event": event, "conclusion": conclusion}


class Hub:
    """The stub gh's store, and the calls made to it."""

    def __init__(self, root):
        self.root = root
        # master failed last (300), after it passed (100); the pull request's head, B, passed (200)
        self.store = {"prs": {"7": B},
                      "runs": [run(300, C, conclusion="failure"), run(200, B, "topic", "pull_request"),
                               run(100, A), run(90, A)],
                      "artifacts": {"100": {"coverage": {"totals.json": BEFORE}},
                                    "200": {"coverage": {"totals.json": AFTER}}}}  # fmt: skip

    def impact(self, *argv, capsys=None, commit="d" * 40, **store):
        """The impact script's exit status and output, with `store` changed first; `commit` is
        what is checked out, None when git can't say."""
        self.store.update(store)
        (self.root / "store.json").write_text(json.dumps(self.store))
        (self.root / "gh-calls.jsonl").write_text("")
        code = coverage_impact.main(list(argv), head_commit=lambda: commit)
        return code, capsys.readouterr().out if capsys else None

    def calls(self):
        return [json.loads(line) for line in (self.root / "gh-calls.jsonl").read_text().splitlines()]


@pytest.fixture
def hub(tmp_path, monkeypatch):
    stub = tmp_path / "bin"
    stub.mkdir()
    (stub / "gh").write_text(STUB_GH)
    (stub / "gh").chmod(0o755)
    monkeypatch.setenv("PATH", f"{stub}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("STUB_ROOT", str(tmp_path))
    return Hub(tmp_path)


def test_a_pull_requests_impact_is_masters_last_passing_run_against_its_heads(hub, capsys):
    code, out = hub.impact("--pr", "7", "--repo", "o/r", capsys=capsys)
    assert code == 0
    assert out == "Before: master at aaaaaaaa (run 100). After: this branch at bbbbbbbb (run 200).\n\n" + MOVED
    listed = ["run", "list", "--repo", "o/r", "--workflow", "tests.yml", "--status", "success",
              "--limit", "1", "--json", "databaseId,headSha"]  # fmt: skip
    calls = hub.calls()
    assert [c[:3] for c in calls] == [["pr", "view", "7"], listed[:3], ["run", "download", "200"],
                                      listed[:3], ["run", "download", "100"]]  # fmt: skip
    assert calls[1] == [*listed, "--commit", B]
    assert calls[3] == [*listed, "--branch", "master", "--event", "push"]
    assert calls[2][3:7] == ["--repo", "o/r", "--name", "coverage"]


def test_the_repository_asked_is_this_one_unless_another_is_named(hub, capsys):
    hub.impact("--pr", "7", capsys=capsys)
    assert all(c[c.index("--repo") + 1] == "EpiphanySoft/agents" for c in hub.calls())


def test_two_runs_are_compared_by_their_ids(hub, capsys):
    code, out = hub.impact("100", "200", capsys=capsys)
    assert out == "Before: master at run 100. After: this branch at run 200.\n\n" + MOVED
    assert [c[:3] for c in hub.calls()] == [["run", "download", "100"], ["run", "download", "200"]]


@pytest.mark.parametrize("store", [{"workflow": False}, {"runs": [run(300, C, conclusion="failure"),
                                                                 run(200, B, "topic", "pull_request")]}],
                         ids=["no workflow on master", "no passing run on master"])  # fmt: skip
def test_with_no_passing_run_on_master_yet_the_heads_figures_stand_alone(hub, capsys, tmp_path, store):
    made = tmp_path / "totals.json"
    made.write_text(json.dumps(AFTER))
    code, out = hub.impact("--local", str(made), capsys=capsys, **store)
    assert code == 0
    assert out == ("Before: none yet (master has no tests.yml run that passed). "
                   "After: this branch at dddddddd (measured locally).\n\n" + ALONE)  # fmt: skip
    assert [c[:2] for c in hub.calls()] == [["run", "list"]]
    if store.get("workflow", True):  # the pull request's own run passed: it is read all the same
        code, out = hub.impact("--pr", "7", capsys=capsys)
        assert out == ("Before: none yet (master has no tests.yml run that passed). "
                       "After: this branch at bbbbbbbb (run 200).\n\n" + ALONE)  # fmt: skip


def test_a_local_measure_is_set_against_masters_last_passing_run(hub, capsys, tmp_path):
    made = tmp_path / "totals.json"
    made.write_text(json.dumps(AFTER))
    code, out = hub.impact("--local", str(made), capsys=capsys)
    assert code == 0
    assert out == "Before: master at aaaaaaaa (run 100). After: this branch at dddddddd (measured locally).\n\n" + MOVED
    assert [c[:3] for c in hub.calls()] == [["run", "list", "--repo"], ["run", "download", "100"]]
    code, out = hub.impact("--local", str(made), capsys=capsys, commit=None)
    assert out == "Before: master at aaaaaaaa (run 100). After: this branch as measured locally.\n\n" + MOVED
    with pytest.raises(SystemExit, match="no .*missing.json: make it with ci/coverage_report.py run"):
        hub.impact("--local", str(tmp_path / "missing.json"))
    made.write_text('{"ci": {"lines": 1}}')
    with pytest.raises(SystemExit, match="isn't a totals.json of coverage_report.py"):
        hub.impact("--local", str(made))


def test_the_commit_measured_locally_is_the_one_checked_out():
    sha = coverage_impact.head_commit()
    assert sha is None or (len(sha) == 40 and set(sha) <= set("0123456789abcdef"))


def test_a_refusal_from_gh_is_an_error_never_read_as_no_run_yet(hub, tmp_path):
    made = tmp_path / "totals.json"
    made.write_text(json.dumps(AFTER))
    for argv in (["--local", str(made)], ["--pr", "7"], ["100", "200"]):
        with pytest.raises(SystemExit, match="coverage_impact: .*gh auth login"):
            hub.impact(*argv, refuses="To get started with GitHub CLI, please run:  gh auth login")


def test_a_head_with_no_passing_run_or_a_run_with_no_totals_is_said(hub):
    with pytest.raises(SystemExit, match="no tests.yml run that passed on #7's head, cccccccc"):
        hub.impact("--pr", "7", prs={"7": C})
    with pytest.raises(SystemExit, match="run 200's coverage artifact can't be had: .*no valid artifacts found"):
        hub.impact("--pr", "7", prs={"7": B}, artifacts={})
    with pytest.raises(SystemExit, match="run 200's coverage artifact can't be had: .*no artifact matches"):
        hub.impact("--pr", "7", artifacts={"200": {"pages": {"index.html": ""}}})
    with pytest.raises(SystemExit, match="run 200's coverage artifact has no totals.json"):
        hub.impact("--pr", "7", artifacts={"200": {"coverage": {"summary.json": {}}}})


@pytest.mark.parametrize("argv", [[], ["100"], ["100", "200", "300"], ["--pr", "7", "--local"],
                                  ["--pr", "7", "100", "200"], ["--local", "x.json", "100", "200"]])  # fmt: skip
def test_one_way_of_naming_what_to_compare_is_asked_for(hub, argv):
    with pytest.raises(SystemExit) as e:
        hub.impact(*argv)
    assert e.value.code == 2 and hub.calls() == []


def test_each_band_has_its_mark_and_a_row_needs_half_a_point():
    marks = {95.0: "⭐", 94.9: "🟢", 80.0: "🟢", 79.9: "🟡", 60.0: "🟡", 59.9: "🔴", 0.0: "🔴", 100.0: "⭐"}
    assert {p: coverage_impact.mark(p) for p in marks} == marks

    def rows(before, after):
        made = coverage_impact.table(coverage_impact.areas({"x": before, "y": area(10, 10, 0, 0)}),
                                     coverage_impact.areas({"x": after, "y": area(10, 10, 0, 0)}))  # fmt: skip
        return [line.split(" | ")[0].lstrip("| ") for line in made.splitlines()[2:-2]]

    assert rows(area(1000, 500, 10, 5), area(1000, 504, 10, 5)) == ["**all**"]
    assert rows(area(1000, 500, 10, 5), area(1000, 505, 10, 5)) == ["x", "**all**"]
    assert rows(area(1000, 500, 10, 5), area(1000, 495, 10, 5)) == ["x", "**all**"]
    assert rows(area(1000, 500, 1000, 500), area(1000, 500, 1000, 505)) == ["x", "**all**"]
    assert rows(area(1000, 500, 0, 0), area(1000, 500, 10, 5)) == ["x", "**all**"], "branches where there were none"


def test_the_workflow_keeps_what_the_report_writes_under_the_name_the_impact_reads():
    workflow = (ROOT / ".github" / "workflows" / coverage_impact.WORKFLOW).read_text()
    assert "ci/coverage_report.py run " in workflow and "ci/coverage_report.py report" in workflow
    assert f"name: {coverage_impact.ARTIFACT}\n" in workflow
    assert (coverage_report.OUT / coverage_impact.TOTALS).as_posix() in workflow
    assert coverage_impact.LOCAL == ROOT / coverage_report.OUT / coverage_impact.TOTALS


# ---- any project's: its repository, workflow and artifact, its groups, and the areas always shown ----
#
# Why: the script's first user past this repository measures three parts (a server, a browser side, a
# kit), each of several areas, in a workflow and an artifact of its own names; and a pull request's
# table that leaves out the area it set out to change, because the area didn't move, leaves its
# reader to guess whether "no row" means unchanged or forgotten.

GROUPED_BEFORE = {"server/api": area(100, 80, 20, 10, group="server"), "server/db": area(100, 50, 0, 0, group="server"),
                  "browser/ui": area(200, 100, 40, 20, group="browser"), "browser/old": area(10, 5, 0, 0, group="browser"),
                  "kit": area(50, 50, 10, 10)}  # fmt: skip
GROUPED_AFTER = {"server/api": area(100, 90, 20, 10, group="server"), "server/db": area(100, 50, 0, 0, group="server"),
                 "browser/ui": area(200, 100, 40, 20, group="browser"), "kit": area(50, 50, 10, 10)}  # fmt: skip
SERVER_API = "| server/api | 80.0% / 50.0% | 🟢 90.0% / 🔴 50.0% | +10.0 / +0.0 |\n"
SERVER = "| **server** | 65.0% / 50.0% | 🟡 70.0% / 🔴 50.0% | +5.0 / +0.0 |\n"  # 130 of 200 lines, then 140
BROWSER = (
    "| browser/old | 50.0% / — | — / — | — / — |\n"
    + "| **browser** | 50.0% / 50.0% | 🔴 50.0% / 🔴 50.0% | +0.0 / +0.0 |\n"  # 105 of 210 lines, then 100 of 200
)
ALL = "| **all** | 62.0% / 57.1% | 🟡 64.4% / 🔴 57.1% | +2.5 / +0.0 |\n"  # 285 of 460 lines, then 290 of 450
GROUPED = HEAD + SERVER_API + SERVER + BROWSER + ALL + LEGEND


def impact_table(before, after, *shown):
    return coverage_impact.table(coverage_impact.areas(before), coverage_impact.areas(after), shown)


def test_each_group_has_a_subtotal_from_its_areas_counts_under_them_and_the_one_total_is_last():
    # server/db, browser/ui and kit didn't move and have no row; each group's subtotal is there all the same
    assert impact_table(GROUPED_BEFORE, GROUPED_AFTER) == GROUPED
    found = coverage_impact.areas(GROUPED_AFTER)
    assert found["server/api"].group == "server" and found["kit"].group is None and found["all"].group is None
    assert coverage_impact.subtotals(found) == {"server": coverage_impact.Area(140, 200, 10, 20),
                                                "browser": coverage_impact.Area(100, 200, 20, 40)}  # fmt: skip
    assert coverage_impact.subtotals(coverage_impact.areas(AFTER)) == {}, "no groups: only the total, as before"


def test_an_area_the_pull_request_set_out_to_change_is_shown_moved_or_not():
    made = impact_table(GROUPED_BEFORE, GROUPED_AFTER, "server/db", "kit")
    assert made == (
        HEAD + SERVER_API
        + "| server/db | 50.0% / — | 🔴 50.0% / — | +0.0 / — |\n" + SERVER + BROWSER  # in its group
        + "| kit | 100.0% / 100.0% | ⭐ 100.0% / ⭐ 100.0% | +0.0 / +0.0 |\n" + ALL + LEGEND  # with no group: after them
    )  # fmt: skip
    assert impact_table(GROUPED_BEFORE, GROUPED_AFTER, "server/api") == GROUPED, "one that moved has its one row"
    # with nothing to set it against, too
    assert "| kit | — / — | ⭐ 100.0% / ⭐ 100.0% | — / — |\n" in coverage_impact.table({}, coverage_impact.areas(GROUPED_AFTER), ["kit"])
    for unknown in ("server/nope", "server", "all"):  # an area's name: a group and the total are there anyway
        with pytest.raises(SystemExit, match=f"no area '{unknown}' in either measure \\(the areas: server/api, .*browser/old\\)"):
            impact_table(GROUPED_BEFORE, GROUPED_AFTER, unknown)


def test_a_group_that_is_gone_and_an_area_that_changed_groups_are_each_counted_where_they_were_measured():
    before = {"a": area(10, 5, 0, 0, group="old"), "b": area(10, 5, 0, 0, group="old")}
    after = {"a": area(10, 5, 0, 0, group="new")}
    assert impact_table(before, after) == (
        HEAD + "| **new** | — / — | 🔴 50.0% / — | — / — |\n"
        + "| b | 50.0% / — | — / — | — / — |\n" + "| **old** | 50.0% / — | — / — | — / — |\n"
        + "| **all** | 50.0% / — | 🔴 50.0% / — | +0.0 / — |\n" + LEGEND
    )  # fmt: skip


@pytest.mark.parametrize("totals, said", [
    ({"x": area(1, 1, 0, 0) | {"group": 5}}, "isn't a totals.json"),
    ({"x": area(1, 1, 0, 0) | {"group": ""}}, "isn't a totals.json"),
    ({"server": area(1, 1, 0, 0), "x": area(1, 1, 0, 0, group="server")}, "names two rows 'server'"),
    ({"x": area(1, 1, 0, 0, group="all")}, "names two rows 'all'"),
    ({"all": area(1, 1, 0, 0)}, "names two rows 'all'"),
], ids=["a group that is no name", "an empty group", "a group named as an area", "a group named all", "an area named all"])  # fmt: skip
def test_a_rows_name_is_its_own(totals, said):
    with pytest.raises(SystemExit, match=f"coverage_impact: here {said}"):
        coverage_impact.areas(totals, "here")


def test_another_projects_repository_workflow_and_artifact_are_the_ones_asked(hub, capsys, tmp_path):
    kept = {"100": {"measure": {"totals.json": GROUPED_BEFORE}, "coverage": {"totals.json": BEFORE}},
            "200": {"measure": {"totals.json": GROUPED_AFTER}, "coverage": {"totals.json": AFTER}}}  # fmt: skip
    theirs = ("--repo", "o/r", "--workflow", "ci.yml", "--artifact", "measure")
    code, out = hub.impact("--pr", "7", *theirs, capsys=capsys, artifacts=kept)
    assert code == 0
    assert out == "Before: master at aaaaaaaa (run 100). After: this branch at bbbbbbbb (run 200).\n\n" + GROUPED
    calls = hub.calls()
    assert all(c[c.index("--repo") + 1] == "o/r" for c in calls)
    assert [c[c.index("--workflow") + 1] for c in calls if c[:2] == ["run", "list"]] == ["ci.yml", "ci.yml"]
    assert [c[c.index("--name") + 1] for c in calls if c[:2] == ["run", "download"]] == ["measure", "measure"]
    # the areas asked for, through the command; and by default this repository's names
    code, out = hub.impact("--pr", "7", *theirs, "--area", "kit", "--area", "server/db", capsys=capsys)
    assert "| server/db | 50.0% / — | 🔴 50.0% / — | +0.0 / — |\n" in out and "| kit | 100.0% / 100.0% |" in out
    code, out = hub.impact("--pr", "7", "--area", "skills/review", capsys=capsys)
    assert out.endswith(MOVED.replace("| skills/gone", "| skills/review | 90.0% / 90.0% | 🟢 90.4% / 🟢 90.0% | +0.4 / +0.0 |\n| skills/gone"))
    assert [c[c.index("--workflow") + 1] for c in hub.calls() if c[:2] == ["run", "list"]] == ["tests.yml", "tests.yml"]
    assert [c[c.index("--name") + 1] for c in hub.calls() if c[:2] == ["run", "download"]] == ["coverage", "coverage"]
    with pytest.raises(SystemExit, match="no area 'nope' in either measure"):
        hub.impact("--pr", "7", "--area", "nope")
    # what it says of a run it has none of names their workflow and their artifact
    with pytest.raises(SystemExit, match="no ci.yml run that passed on #7's head, cccccccc"):
        hub.impact("--pr", "7", *theirs, prs={"7": C})
    with pytest.raises(SystemExit, match="run 200's measure artifact can't be had: .*no artifact matches"):
        hub.impact("--pr", "7", *theirs, prs={"7": B}, artifacts={"200": {"coverage": {"totals.json": AFTER}}})
    made = tmp_path / "totals.json"
    made.write_text(json.dumps(GROUPED_AFTER))
    code, out = hub.impact("--local", str(made), *theirs, capsys=capsys, workflow=False)
    assert out.startswith("Before: none yet (master has no ci.yml run that passed). After: this branch at dddddddd (measured locally).\n\n")
    assert "| **server** | — / — | 🟡 70.0% / 🔴 50.0% | — / — |\n" in out


# ---- a head that passed by the CI shortcut ----------------------------------------------------------
#
# Why: a pull request's run that finds its tree already tested passes by skills/pr-stack's CI shortcut
# and measures nothing, and its `tested-tree` artifact names the run whose tree it matched (`run`) so
# that a tool after what a full run built follows it, never reading a log's words. This is the tool
# every pull request's coverage section runs, held to that contract: the matched run through a chain
# of shortcuts, and each way a chain can lead nowhere.

TREE_KEPT = {"tree": "t" * 40 + "\n"}  # what a full run's tested-tree artifact holds


def shortcut(run):
    """What a shortcut run keeps: its tree, and the run whose tree it matched. No coverage artifact."""
    return {"tested-tree": {**TREE_KEPT, "run": run}}


def measured(totals):
    return {"coverage": {"totals.json": totals}, "tested-tree": TREE_KEPT}


def downloads(hub):
    return [(c[2], c[c.index("--name") + 1]) for c in hub.calls() if c[:2] == ["run", "download"]]


def test_for_a_head_that_passed_by_the_shortcut_it_reads_the_run_that_tested_the_tree(hub, capsys):
    # the head's run 200 matched run 150, which measured
    kept = {"100": measured(BEFORE), "150": measured(AFTER), "200": shortcut("150\n")}
    code, out = hub.impact("--pr", "7", capsys=capsys, artifacts=kept)
    assert code == 0
    assert out == ("Before: master at aaaaaaaa (run 100). After: this branch at bbbbbbbb (run 150, which tested "
                   "the tree that run 200 passed on by the CI shortcut).\n\n" + MOVED)  # fmt: skip
    # only the artifact says which run: one look at the shortcut run's, by its name
    assert downloads(hub) == [("200", "coverage"), ("200", "tested-tree"), ("150", "coverage"), ("100", "coverage")]
    assert all(c[c.index("--repo") + 1] == "EpiphanySoft/agents" for c in hub.calls())
    # through a chain of shortcuts: 200 matched 160, which matched 150
    code, out = hub.impact("--pr", "7", capsys=capsys, artifacts={**kept, "200": shortcut("160"), "160": shortcut("150")})
    assert "(run 150, which tested the tree that run 200 passed on by the CI shortcut)" in out
    # a run that measured is itself, and nothing more is asked of it
    code, out = hub.impact("--pr", "7", capsys=capsys, artifacts={**kept, "200": measured(AFTER)})
    assert out == "Before: master at aaaaaaaa (run 100). After: this branch at bbbbbbbb (run 200).\n\n" + MOVED
    assert downloads(hub) == [("200", "coverage"), ("100", "coverage")]
    # another project's: its own coverage artifact's name, and pr-stack's for the tree
    code, out = hub.impact("--pr", "7", "--repo", "o/r", "--artifact", "measure", capsys=capsys,
                           artifacts={"100": {"measure": {"totals.json": BEFORE}}, "150": {"measure": {"totals.json": AFTER}},
                                      "200": shortcut("150")})  # fmt: skip
    assert "(run 150, which tested the tree that run 200 passed on by the CI shortcut)" in out
    assert downloads(hub) == [("200", "measure"), ("200", "tested-tree"), ("150", "measure"), ("100", "measure")]
    assert all(c[c.index("--repo") + 1] == "o/r" for c in hub.calls())


LONG = {str(n): shortcut(str(n + 1)) for n in range(200, 240)}  # a chain with no end in sight


@pytest.mark.parametrize("kept, looked", [
    ({}, ["200"]),                                                   # nothing kept: a failed run, or one past its 30 days
    ({"200": {"tested-tree": TREE_KEPT}}, ["200"]),                  # a full run that kept no coverage
    ({"200": shortcut("\n")}, ["200"]),                              # a name that is no run's
    ({"200": shortcut("150; rm -rf x")}, ["200"]),
    ({"200": shortcut("١٥٠")}, ["200"]),
    ({"200": shortcut("200")}, ["200"]),                             # itself
    ({"200": shortcut("160"), "160": shortcut("200")}, ["200", "160"]),   # a ring
    ({"200": shortcut("160")}, ["200", "160"]),                      # a chain that ends at a run with nothing kept
    (LONG, [str(n) for n in range(200, 211)]),
], ids=["no artifact", "no run named", "an empty name", "no number", "digits of another script", "itself", "a ring",
        "a dead end", "too long"])  # fmt: skip
def test_a_shortcut_run_that_leads_to_no_measured_run_stops_it_saying_why(hub, kept, looked):
    said = (f"run 200's coverage artifact can't be had: gh run download 200 .* \\(and no run it matched by the CI "
            f"shortcut has one: looked at {', '.join(looked)}, each by its tested-tree artifact's `run`\\)")  # fmt: skip
    with pytest.raises(SystemExit, match=said):
        hub.impact("--pr", "7", artifacts={"100": measured(BEFORE), **kept})
    trees = [run for run, name in downloads(hub) if name == "tested-tree"]
    assert trees == looked[:coverage_impact.FOLLOWED] and "100" not in [run for run, _ in downloads(hub)]


def test_nothing_is_followed_for_master_or_for_two_runs_given_by_id(hub, capsys):
    # a push to master always runs in full: its last passing run is read by its own artifact, or not at all
    kept = {"100": shortcut("90"), "90": measured(BEFORE), "200": measured(AFTER)}
    with pytest.raises(SystemExit, match="run 100's coverage artifact can't be had: .*no artifact matches[^(]*$"):
        hub.impact("--pr", "7", artifacts=kept)
    assert downloads(hub) == [("200", "coverage"), ("100", "coverage")]
    # two runs given by id are compared as given
    with pytest.raises(SystemExit, match="run 100's coverage artifact can't be had: .*no artifact matches[^(]*$"):
        hub.impact("100", "200")
    assert downloads(hub) == [("100", "coverage")]


def test_a_refusal_along_the_way_is_ghs_own_never_read_as_no_artifact(hub):
    kept = {"100": measured(BEFORE), "150": measured(AFTER), "200": shortcut("150")}
    # of the head's own run: nothing is followed, and what gh said is said
    with pytest.raises(SystemExit, match="run 200's coverage artifact can't be had: .*HTTP 502[^(]*$"):
        hub.impact("--pr", "7", artifacts=kept, refused={"200 coverage": "HTTP 502: Bad Gateway"})
    assert downloads(hub) == [("200", "coverage")]
    # of its tested-tree artifact, and of the run it matched
    for refused in ("200 tested-tree", "150 coverage"):
        with pytest.raises(SystemExit, match=f"coverage_impact: gh run download {refused.split()[0]} .*HTTP 502: Bad Gateway$"):
            hub.impact("--pr", "7", artifacts=kept, refused={refused: "HTTP 502: Bad Gateway"})


def test_the_artifact_followed_is_the_one_pr_stacks_shortcut_keeps():
    """The contract's other side: same_tree.py's name for the artifact, and the workflow in the
    skill that writes the matched run into it as `run`."""
    stack = ROOT / "skills" / "pr-stack"
    assert f'ARTIFACT = "{coverage_impact.TREE}"\n' in (stack / "same_tree.py").read_text()
    skill = (stack / "SKILL.md").read_text()
    assert f"name: {coverage_impact.TREE}," in skill and '> "$RUNNER_TEMP/tested/run"' in skill
