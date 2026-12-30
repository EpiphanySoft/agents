#!/usr/bin/env python3
"""What this repository's tests reach, by area: line and branch coverage of its Python, measured by
coverage.py, and of its JavaScript, measured by node's own V8 coverage.

    coverage_report.py run [PYTEST ARGUMENTS]   the tests with pytest, measured
    coverage_report.py report                   totals by area, from what `run` measured

Both take `--root DIR` (the tree measured: this repository by default) and `--out DIR` (where the
measure goes: `temp/coverage` in the root by default). They run on a Python that has coverage.py
and pytest; the rest is the standard library, and node's part needs only node.

`run` starts pytest in the root under coverage.py (ci/coveragerc: lines and branches, and every
Python process the tests start, since many tests run their script as a command) with
NODE_V8_COVERAGE set, so each node process a test starts writes what V8 saw. The raw data goes to
`data/` in the output folder, emptied first. No Python it starts writes bytecode
(PYTHONDONTWRITEBYTECODE): a test here checks that its script leaves none beside the skills. Its
exit status is pytest's.

`report` combines that data and writes, in the output folder, `summary.md` (the table by area,
with its `**all**` row), `totals.json` (for each area its count of files, lines, lines reached,
branches and branches taken: `files`, `lines`, `reached`, `branches`, `taken`) and `files.json`
(the same for each file, with the lines not reached). It prints the table, and in GitHub Actions
adds it to the job summary. ci/coverage_impact.py makes a pull request's impact table from two
`totals.json` files.

What counts (area_of): every `.py`, `.js`, `.mjs` and `.cjs` file that isn't a test's (`test_*`,
`conftest.py`, anything in a `tests` folder), outside `temp`, `node_modules` and hidden folders.
Its area is its `skills/<name>` folder, or else its top-level folder (`messages`, `ci`). A file no
test runs counts with nothing reached.

JavaScript's figures come from V8's block coverage, which gives a count to ranges of a script's
text: each function, and each block inside one that ran a different number of times than what
holds it (an `if`'s branch, a loop's body, what follows a `return`).

- A line counts when it has code (not blank, not only a comment), and is reached unless all of its
  code lies in ranges that never ran.
- A branch is a block's range, taken when it ran. V8 leaves out a block that ran exactly as often
  as what holds it, and joins neighboring blocks that ran equally often into one, so a branch is
  known only where the tests took two paths unequally or left one out, and the count of branches
  moves with the tests as well as with the code.
- A script no test loads has its lines, none reached, and no branches: V8 says nothing about it.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RCFILE = Path(__file__).resolve().parent / "coveragerc"
OUT = Path("temp") / "coverage"
PYTHON = (".py",)
JAVASCRIPT = (".js", ".mjs", ".cjs")
SKIPPED = frozenset({"temp", "tests", "node_modules", "__pycache__"})  # folders nothing is measured in
TOP = "(top)"  # the area of a file in no folder
# what makes a Python process measure itself for a run that started it: never passed on, since
# `run` starts a measure of its own and `report` reads one
INHERITED = ("COVERAGE_PROCESS_CONFIG", "COVERAGE_PROCESS_START")


@dataclass
class File:
    """One file's measure: the lines that ran and those that didn't, and its branches."""

    area: str
    reached: set = field(default_factory=set)
    missed: set = field(default_factory=set)
    branches: int = 0
    taken: int = 0


# ---------- what counts ----------


def area_of(rel):
    """The area of the file at repository path `rel`, None when it isn't measured."""
    *folders, name = rel.split("/")
    if not name.endswith(PYTHON + JAVASCRIPT) or name.startswith("test_") or name == "conftest.py":
        return None
    if any(f.startswith(".") or f in SKIPPED for f in folders):
        return None
    if not folders:
        return TOP
    if folders[0] == "skills" and len(folders) > 1:
        return f"skills/{folders[1]}"
    return folders[0]


def code_files(root, suffixes):
    """The repository paths below `root` that are measured and end with one of `suffixes`."""
    out = []
    for folder, folders, names in os.walk(root):
        folders[:] = [f for f in folders if not f.startswith(".") and f not in SKIPPED]
        for name in names:
            rel = (Path(folder) / name).relative_to(root).as_posix()
            if name.endswith(suffixes) and area_of(rel) is not None:
                out.append(rel)
    return sorted(out)


# ---------- Python: coverage.py ----------


def _env(root, data):
    """The environment coverage.py runs in: the tree ci/coveragerc measures, and its data file."""
    env = {k: v for k, v in os.environ.items() if k not in INHERITED}
    env["MEASURED_ROOT"] = str(root)
    env["COVERAGE_FILE"] = str(data / ".coverage")
    return env


def _coverage(root, data, *args):
    done = subprocess.run([sys.executable, "-m", "coverage", args[0], f"--rcfile={RCFILE}", *args[1:]],
                          cwd=root, env=_env(root, data), capture_output=True, text=True)  # fmt: skip
    if done.returncode:
        raise SystemExit(f"coverage_report: coverage {args[0]} failed: {done.stdout}{done.stderr}")


def _add_unrun(root, data):
    """Adds to the combined data the measured Python files no process ran, so each counts with
    nothing reached. False when the data has no file at all: nothing to report."""
    import coverage  # here alone: the rest of this file runs without it

    stored = coverage.CoverageData(basename=str(data / ".coverage"))
    stored.read()
    ran = {Path(name).resolve() for name in stored.measured_files()}
    unrun = [str(path) for rel in code_files(root, PYTHON) if (path := (root / rel).resolve()) not in ran]
    if ran and unrun:
        stored.touch_files(unrun)
        stored.write()
    return bool(ran)


def python_files(root, data):
    """{repository path: File} of the Python coverage.py measured, from its data files in the
    folder `data`, combined there. Empty when there is no data."""
    if any(data.glob(".coverage.*")):
        _coverage(root, data, "combine", str(data))
    if not (data / ".coverage").exists() or not _add_unrun(root, data):
        return {}
    made = data / "coverage.json"
    _coverage(root, data, "json", "-o", str(made))
    out = {}
    for name, f in json.loads(made.read_text())["files"].items():
        try:
            rel = (root / name).resolve().relative_to(root).as_posix()
        except ValueError:  # a file outside the tree
            continue
        area = area_of(rel)
        if area is None:
            continue
        s = f["summary"]
        out[rel] = File(area, set(f["executed_lines"]), set(f["missing_lines"]),
                        s.get("num_branches", 0), s.get("covered_branches", 0))  # fmt: skip
    return out


# ---------- JavaScript: V8's block coverage ----------

# a "/" after one of these words starts a regular expression, as it does after an operator
REGEX_AFTER = frozenset("return typeof instanceof in of new delete void throw case do else yield await".split())


def _regex_end(text, i):
    """Where the regular expression that may start at text[i] ends, 0 when it doesn't end on its
    line (so that "/" was a division)."""
    j, in_class = i + 1, False
    while j < len(text) and text[j] != "\n":
        c = text[j]
        if c == "\\":
            j += 2
            continue
        if c == "[":
            in_class = True
        elif c == "]":
            in_class = False
        elif c == "/" and not in_class:
            j += 1
            while j < len(text) and text[j].isalpha():  # its flags
                j += 1
            return j
        j += 1
    return 0


def _template(text, i):
    """From inside a template literal's text at i: (where that text ends, whether it ended with
    the "${" of a substitution, whose code follows, and not with the literal's own end)."""
    while i < len(text):
        if text[i] == "\\":
            i += 2
        elif text[i] == "`":
            return i + 1, False
        elif text.startswith("${", i):
            return i + 2, True
        else:
            i += 1
    return len(text), False


def js_code(text):
    """For each character of the JavaScript `text`, whether it is code: not white space and not in
    a comment. A string's and a template's characters are code.

    It reads tokens only as far as telling a comment needs: strings, templates with their
    substitutions, and regular expressions, which it tells from a division by what comes before
    (a value, a ")" or a "]": a division)."""
    n = len(text)
    code = [False] * n
    open_in = []  # for each template substitution being read, the braces open inside it
    value = False  # whether the last token was a value, so a "/" after it divides
    i = 0
    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
            continue
        if text.startswith("//", i) or (i == 0 and text.startswith("#!")):
            end = text.find("\n", i)
            i = n if end < 0 else end
            continue
        if text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end < 0 else end + 2
            continue
        start = i
        if c in "\"'":
            i += 1
            while i < n and text[i] != c and text[i] != "\n":
                i += 2 if text[i] == "\\" else 1
            i, value = min(i + 1, n), True
        elif c == "`" or (c == "}" and open_in and open_in[-1] == 0):
            if c == "}":
                open_in.pop()
            i, substitution = _template(text, i + 1)
            if substitution:
                open_in.append(0)
            value = not substitution
        elif c == "/" and not value and _regex_end(text, i):
            i, value = _regex_end(text, i), True
        elif c.isalnum() or c in "_$":
            while i < n and (text[i].isalnum() or text[i] in "_$"):
                i += 1
            value = text[start:i] not in REGEX_AFTER
        else:
            if open_in and c in "{}":
                open_in[-1] += 1 if c == "{" else -1
            i, value = i + 1, c in ")]"
        for k in range(start, min(i, n)):
            code[k] = not text[k].isspace()
    return code


def _ranges(functions):
    """Every range of a script's functions as (start, end, count), a range before the ranges inside it."""
    found = [(r["startOffset"], r["endOffset"], r["count"]) for f in functions for r in f["ranges"]]
    return sorted(found, key=lambda r: (r[0], -r[1]))


def _count_of(ranges, start, end):
    """How often start..end ran: the count of the smallest range that holds it. A block V8 left
    out ran as often as what holds it."""
    held = [(e - s, n, count) for n, (s, e, count) in enumerate(ranges) if s <= start and end <= e]
    return min(held, key=lambda h: (h[0], -h[1]))[2] if held else 0


def v8_file(area, text, loads):
    """A script's File from V8's block coverage: `text` is its source and `loads` the `functions`
    of each time a process loaded it (none: no test ran it)."""
    code = js_code(text)
    # V8 counts in UTF-16 code units: a character outside the basic plane is two
    unit, units = [], 0
    for c in text:
        unit.append(units)
        units += 2 if ord(c) > 0xFFFF else 1
    # a block is a range after its function's own, the first
    blocks = {(r["startOffset"], r["endOffset"]) for functions in loads for fn in functions
              if fn.get("isBlockCoverage") for r in fn["ranges"][1:]}  # fmt: skip
    loads = [_ranges(functions) for functions in loads]
    ran = [False] * units
    for held in loads:
        counts = [0] * units
        for start, end, count in held:  # a range inside another is painted over it
            end = min(end, units)
            counts[start:end] = [count] * (end - start)
        ran = [a or b > 0 for a, b in zip(ran, counts)]
    f = File(area, branches=len(blocks),
             taken=sum(1 for s, e in blocks if any(_count_of(held, s, e) > 0 for held in loads)))  # fmt: skip
    line = 1
    for i, c in enumerate(text):
        if c == "\n":
            line += 1
        elif code[i] and ran[unit[i]]:
            f.reached.add(line)
        elif code[i]:
            f.missed.add(line)
    f.missed -= f.reached
    return f


def v8_scripts(root, folder):
    """{repository path: [the functions of each load]} of the measured scripts in node's coverage
    files (one a process, as NODE_V8_COVERAGE=folder has node write them)."""
    out = {}
    root = Path(root).resolve()
    for made in sorted(Path(folder).glob("*.json")):
        for script in json.loads(made.read_text(encoding="utf-8")).get("result", []):
            url = urllib.parse.urlsplit(script.get("url", ""))
            if url.scheme != "file":  # node's own modules
                continue
            try:
                rel = Path(urllib.parse.unquote(url.path)).resolve().relative_to(root).as_posix()
            except ValueError:
                continue
            if area_of(rel) is not None:
                out.setdefault(rel, []).append(script["functions"])
    return out


def javascript_files(root, folder):
    """{repository path: File} of every measured script below `root`, loaded or not."""
    scripts = v8_scripts(root, folder)
    out = {}
    for rel in code_files(root, JAVASCRIPT):
        text = (Path(root) / rel).read_text(encoding="utf-8")
        out[rel] = v8_file(area_of(rel), text, scripts.get(rel, []))
    return out


# ---------- totals ----------


def counted(files, lines, reached, branches, taken):
    return {"files": files, "lines": lines, "reached": reached, "branches": branches, "taken": taken}


def totals(files):
    """{area: its counts} of {path: File}, by the area's name."""
    by = {}
    for f in files.values():
        by.setdefault(f.area, []).append(f)
    return {area: counted(len(fs), sum(len(f.reached) + len(f.missed) for f in fs),
                          sum(len(f.reached) for f in fs), sum(f.branches for f in fs),
                          sum(f.taken for f in fs))
            for area, fs in sorted(by.items())}  # fmt: skip


def total(by_area):
    return counted(*(sum(t[k] for t in by_area.values())
                     for k in ("files", "lines", "reached", "branches", "taken")))  # fmt: skip


def stretches(lines):
    """Line numbers as [first, last] stretches."""
    out = []
    for n in sorted(lines):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return out


def file_rows(files):
    return [{"path": rel, "area": f.area,
             **counted(1, len(f.reached) + len(f.missed), len(f.reached), f.branches, f.taken),
             "missed": stretches(f.missed)}
            for rel, f in sorted(files.items())]  # fmt: skip


# ---------- what is shown ----------


def show(part, whole):
    return f"{100 * part / whole:.1f}%" if whole else "—"


def of(part, whole):
    return f"{part:,} of {whole:,}" if whole else "—"


def summary(by_area, unmeasured=()):
    """The table by area, its total last; then the files that should count and weren't measured."""
    out = ["## Coverage", "",
           "| Area | Files | Lines | Lines reached | Branches | Branches reached |",
           "|---|---:|---:|---:|---:|---:|"]  # fmt: skip

    def row(name, t):
        return "| " + " | ".join([name, f"{t['files']:,}", show(t["reached"], t["lines"]),
                                  of(t["reached"], t["lines"]), show(t["taken"], t["branches"]),
                                  of(t["taken"], t["branches"])]) + " |"  # fmt: skip

    out += [row(area, t) for area, t in by_area.items()]
    out.append(row("**all**", total(by_area)))
    if unmeasured:
        out += ["", "**Not measured** (in no figure above): " + ", ".join(f"`{u}`" for u in unmeasured) + "."]
    return "\n".join(out) + "\n"


# ---------- the commands ----------


def cmd_run(root, out, pytest_args):
    data = out / "data"
    shutil.rmtree(data, ignore_errors=True)
    (data / "v8").mkdir(parents=True)
    env = _env(root, data)
    env["NODE_V8_COVERAGE"] = str(data / "v8")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    command = [sys.executable, "-m", "coverage", "run", f"--rcfile={RCFILE}", "-m", "pytest", *pytest_args]
    return subprocess.run(command, cwd=root, env=env).returncode


def cmd_report(root, out):
    data = out / "data"
    python = python_files(root, data)
    if not python and not any((data / "v8").glob("*.json")):
        print(f"nothing measured in {data}: run `coverage_report.py run` first")
        return 1
    files = {**python, **javascript_files(root, data / "v8")}
    # a Python file coverage.py has no figures for (no Python ran at all, or it can't read the file)
    # would otherwise be missing without a word
    unmeasured = [rel for rel in code_files(root, PYTHON) if rel not in python]
    by_area = totals(files)
    text = summary(by_area, unmeasured)
    (out / "summary.md").write_text(text, encoding="utf-8")
    (out / "totals.json").write_text(json.dumps(by_area, indent=2) + "\n")
    (out / "files.json").write_text(json.dumps(file_rows(files), indent=1) + "\n")
    print(text)
    if os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text)
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="coverage_report.py", description=__doc__.split("\n\n")[0])
    p.add_argument("--root", type=Path, default=ROOT, help="the tree measured (default: this repository)")
    p.add_argument("--out", type=Path, help="where the measure goes (default: temp/coverage in the root)")
    sub = p.add_subparsers(dest="what", required=True)
    sub.add_parser("run", help="the tests with pytest, measured; other arguments are pytest's")
    sub.add_parser("report", help="totals by area, from what `run` measured")
    args, rest = p.parse_known_args(argv)
    root = args.root.resolve()
    out = (args.out or root / OUT).resolve()
    if args.what == "run":
        return cmd_run(root, out, rest)
    if rest:
        p.error(f"unrecognized arguments: {' '.join(rest)}")
    return cmd_report(root, out)


if __name__ == "__main__":
    sys.exit(main())
