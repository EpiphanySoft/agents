#!/usr/bin/env python3
"""Mutation runs with mutmut, for a Python project laid out as src/<package>/ and tests/, or
flat (the package in the project folder itself), from its config (mutation-config.schema.json
beside this script; SKILL.md, *Scripts*):

    mutate.py [--config mutation.toml] run <module>... [--tests FILE...] [--workers N]
                                           [--only NAME...] [--only-file FILE] [--map MAP]
                                           [--catchers FILE...] [--stats DIR]
    mutate.py preflight [<module>...]
    mutate.py summary
    mutate.py check <change> <test file>
    mutate.py record <name> --first | --pr N [--found '#n'...] [--equivalent N] [--from DIR...]
    mutate.py testrun | testmap | plan [--rest <run>...] | export <dir> | gather <run>...
    mutate.py stats --part k/n --out DIR | stats-merge DIR --out DIR
    mutate.py baseline [--repo R] [--ref REF] [--jobs NAME...] | stale

`run` tests HEAD: mutmut changes the code it tests, so it works in a tree of its own, a git
worktree of HEAD in <scratch>/mutate/tree made afresh with its submodules (on CI, where the
config's `in_place_env` is set, the runner's checkout itself), and it refuses changes not
committed to what it would test. It makes the tree ready (`install`), writes mutmut's settings,
and runs it over the modules named (paths under src/, such as pkg/money.py or pkg/loans/; in a
flat layout, from the project folder), with
the test files that import them, those the test map says reach them, and any named, never the
slow ones (`slow`) nor those unfit for a run (`unfit`). Before mutmut, it collects them in
mutants/ as mutmut's stats do: a file that fails there and collects on the checkout's tree is
dropped and named, with a guess for the unfit list; one that fails on the tree too stops the
run. When mutmut's stats or its clean run fail because a test fails, the run finds every test
that fails in mutants/ and runs each on the tree: one that fails there too stops the run; the
others are dropped (deselected), named the same way, and mutmut runs again without them. A test
is never changed or deleted by a run. The test map is built afresh every run: a rerun reusing
the last one never tries tests added since. `--only` reruns chosen changes (names or globs,
`pkg.ledger.lots.x__consume__mutmut_*`). The run is stopped if its processes pass the memory
limit, measured as PSS, since mutmut's workers rename themselves `mutmut: <change>`; a worker
past its own limit (its share of the run's, or `worker_gb` if more) is stopped with
`OUT_OF_MEMORY`, its change counted not run, for a later round that runs it with fewer workers
beside it, each allowed more. When mutmut's fork server, which
runs the changes, crashes, the changes it had in flight are set aside as crashed, never run
again, and mutmut resumes in the same mutants/ without them, at most `CRASH_ROUNDS` times; a
crash before any change ran (its stats, its clean run) stops the run. Each change's session
(plugins/mutation_change.py) runs first the tests that caught other changes of its function (the
catchers of its modules' areas in the records, and any `--catchers` names), then the rest
fastest first by mutmut's stats: only the order, never the tests or mutmut's `-x`, so no outcome
changes. It records its own first failing test for later runs, and a session still running past
the config's `change_minutes` (or 3 times its tests' measured time if longer) is stopped with
`CAPPED`, counted not run; a run of one change by name has no cap. A change to text nothing
reads (the config's `unread_text`: a string given to a keyword or a call it names, such as a
log's message) is not generated: mutmut's launcher takes it out of mutants/ once mutmut has made
the changes, before any runs (plugins/mutation_unread.py), so it is neither run nor counted, and
names it in mutants/unread.txt, which `export` keeps and the records leave out. With a map that has its
lines (`--map`, from `testmap`), each change's session runs only the tests that run the lines it
changes, any the map didn't measure and those whose path varies; with `--stats`, a stats stage's
stats of this commit are laid into mutants/ for mutmut to load, and its clean run is skipped
(plugins/mutation_launch.py). At the end, and with `summary`, it prints the outcomes by file, the
survivors by function and the crashed changes, and writes each survivor's change to
survivors.txt. A change whose test run couldn't start (mutmut's exit 255, `UNSTARTED`: pytest
refused its tests, or its session raised) is not run, never a timeout; a run with any such change
ends failed (4), naming each by its function and what pytest says of that function's tests.

`preflight` makes the tree as a run does and collects every test file a job may use in its
mutants/, as mutmut's stats collect them (with the modules named, their changes made first),
naming each that fails and why: a tree's problem found in a minute, before any job.

`check` runs one change against one test file in the last run's mutants/, the changed code ahead
of the installed one, the test file copied in from the checkout first.

`record` keeps the last run in <records>/<name>.json: with `--first`, the area's first run (its
outcomes, its modules and each one's content as git names it); without, the run that settles the
area, with its pull request, the bugs it found, the equivalents left and each module's content, so
a module changed since shows its run as stale. `--from` reads runs `export` kept instead.

The CI baseline runs every module on a workflow's runners side by side. `testrun` runs the tests
under coverage, each test's setup, call and teardown a context of its own; `testmap` combines the
parts into <scratch>/testmap/map.json, each module's reaching test files, which `run --map` adds
to those importing it, and lines/, the tests that ran each line. `stats --part k/n` makes one part
of the run's mutmut stats, every module mutated; `stats-merge` joins the parts for `run
--stats`. `plan` packs each area's modules into jobs of about `--size` code lines, leaving out
those whose settled run is current; with `--parallel N` it makes their changes as mutmut does (no
test run) and splits a job of more than its share into jobs that each run some (`loans-1.r0-1`);
with `--rest <run>...`, instead, jobs for the changes those runs left unrun, split by mutmut's
estimates, and each change stopped past its cap or its worker's memory limit in a job of its
own; with `--changed <commit>`,
the changes on the lines written since it. `export` keeps a job's outcomes, survivors, drops,
crashed changes, catchers and log for its artifact; `gather` downloads runs' artifacts and
records each area's first run as `baseline-<area>`, with its survivors and crashed changes, and
merges the jobs' catchers into <records>/catchers/<area>.json; `baseline` runs the whole loop,
round after round; `stale` names the modules changed since their latest record.

Exit status: 0 done; 1 a run stopped (a real failure, the memory limit, nothing to run) or a
check failed; 2 a bad config or arguments; 4 a run with changes whose test runs couldn't start.
"""

import argparse
import ast
import contextlib
import fnmatch
import functools
import importlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import tomllib
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGINS = HERE / "plugins"  # the pytest plugins and the diffs script, on PYTHONPATH where used
SCHEMA = HERE / "mutation-config.schema.json"
# mutmut's run, changed: its stats alone (a stats part), or its clean run skipped on stats laid in.
LAUNCH = PLUGINS / "mutation_launch.py"
STATS_FILE = "mutmut-stats.json"  # mutmut's stats, in mutants/, which it loads when there
UNREAD_FILE = "unread.txt"  # in mutants/ and a job's export: its changes to text nothing reads

# A change's worker stopped past its own memory limit (`run_mutmut`) ends with this signal, which
# mutmut records as this exit code: not run, for a later round that runs it with fewer workers
# beside it, each allowed more (`rest_workers_for`). Never killed: the worker's growth, not a test,
# stopped it.
OUT_OF_MEMORY = -signal.SIGUSR1
# A change in flight when mutmut's fork server crashed, given this exit code by the run so that
# mutmut, resumed, counts it done: no process ends with it (0 to 255, or a signal's negative).
CRASHED = 1000
# A change whose session passed its cap (plugins/mutation_change.py) ends with this code: not
# run, for a later round that runs it alone, uncapped. Never a timeout, which counts as caught.
CAPPED = 38
# What a change's worker ends with when its pytest run raised rather than ran (mutmut's fork
# server: `except Exception: exit_code = -1`, which the system reads as 255): pytest refused its
# arguments (its exit 4, which mutmut raises on: a test id it can't find again, say), or the
# session raised some other way before it ended. mutmut's own table calls it a timeout, and a
# timeout counts as caught; but no test's result decided it, so nothing caught the change: not
# run. mutmut's timeouts have their own codes: 36, and the signal that ends a change run too long
# (SIGXCPU) as 24, -24 or 152.
UNSTARTED = 255
# A run with any such change ends failed (`run`'s exit status), at its end, with every outcome
# kept, and names each: a change with no outcome is never passed over as tried, one or a
# thousand. A test that can't be started hides every change of every function it reaches; a
# change that itself breaks pytest's start hides only itself.
UNSTARTED_EXIT = 4
OUTCOME = {1: "killed", 3: "killed", OUT_OF_MEMORY: "not run", 0: "survived", 5: "no tests",
           33: "no tests", 34: "skipped",
           36: "timeout", 24: "timeout", -24: "timeout", 152: "timeout", UNSTARTED: "not run",
           37: "type check", CRASHED: "crashed", CAPPED: "not run", None: "not run"}  # fmt: skip
# A change run again in a later round, though it has an exit code: stopped past its cap (alone,
# uncapped) or past its worker's memory limit (with fewer workers beside it).
ALONE = (CAPPED, OUT_OF_MEMORY)
# A record's outcomes, in this order; "suspicious" and the rest count as not run.
COUNTED = ("killed", "timeout", "survived", "no tests", "crashed", "not run")

# Each change's tests run in one process, and a test's temporary folder goes when it passes:
# pytest keeps every test's folder of its last three sessions, and all of a session a timeout
# stopped, and a change runs a session of its own, which can fill a CI runner's disk. Each
# change's worker names itself for the memory watch (plugins/mutation_worker_name.py), a session
# that runs the code unchanged says what failed in it (plugins/mutation_report.py), and a change's
# session orders its tests, records its catcher and stops past its cap (plugins/mutation_change.py).
PYTEST_ARGS = ["-p", "no:xdist", "-p", "no:cacheprovider", "-o", "tmp_path_retention_policy=failed",
               "-p", "mutation_worker_name", "-p", "mutation_report",
               "-p", "mutation_change"]  # fmt: skip
# mutmut's stats run every test of the job in one session stopped at its first error, so the
# files are collected in mutants/ first, as the stats collect them, going on past an error.
COLLECT_ARGS = ["--collect-only", "-q", "--rootdir=.", "--tb=native"]
# The tests run as mutmut runs them, without its `-x`, so every failing test is found.
TEST_ARGS = ["-q", "--rootdir=.", "--tb=native", "-p", "no:randomly"]
DROP_ROUNDS = 3  # mutmut runs again at most this often after dropping the tests that failed
# mutmut resumes at most this often after its fork server crashed: each resume makes its changes
# and runs its clean tests again, and what is left after the last goes to a later round.
CRASH_ROUNDS = 10
# The line a resume starts its part of mutmut.log with: a crash is read from the part after it.
RESUMED = "---- mutate.py: mutmut resumed after its fork server crashed ----"

# The config's values, set by `setup`.
CONFIG = Path("mutation.toml")
COMMAND = "mutate.py"
ROOT = PROJECT = SCRATCH = WORK = TREE = RUN_DIR = MUTANTS = RECORDS = TESTMAP = Path(".")
BASELINE = Path(".")
IN_PLACE = False
UNREACHED = DROPPED = ERRORS = FAILED = STATE = Path(".")
PROJECT_REL = PACKAGE = ""
# The layout (`layout`): where the package is in the project folder, "src" (under it) or "" (the
# project folder itself, a flat layout); the tests' folder there, "" for the project folder
# itself; and what else the tests read, copied beside them into mutants/.
SOURCE_DIR, TESTS_DIR = "src", "tests"
ALSO_COPY: list[str] = []
REPO: str | None = None
WORKFLOW = "mutate.yml"
EXCLUDE: list[str] = []
SLOW: re.Pattern | None = None
UNFIT: dict[str, str] = {}
INSTALL = [["uv", "sync", "--frozen", "--group", "mutation", "--quiet"]]
TESTRUN_ARGS: list[str] = []
LIMIT_GB, WORKER_GB = 15.0, 3.0
# Of a run's limit, what its workers' shares leave free: mutmut's own process and the pages its
# workers share (0.4 GB in MoolaKata's jobs), and what a worker grows between two of the memory
# watch's looks, 5 s apart (`allowance`).
HEADROOM_GB = 2.0
MEMORY_FILE = "memory.json"  # in WORK: the last run's workers and the memory they used
CHANGE_MINUTES = 20.0
UNREAD: dict | None = None  # the config's `unread_text` (plugins/mutation_unread.py)
AREA_HOOK: str | None = None
DEFAULT_AREA, AREA_PREFIX, AREA_GLOBS = "core", "", ["*"]
SIZE, PARALLEL = 1000, 20
LEAST_PER_JOB, CHANGED_PER_JOB = 500, 100
JOB_MINUTES, REST_MINUTES, REST_WORKERS, MATRIX = 330, 240, 4, 256
CI_LIMIT_GB = 15.0  # a CI job's --limit, which a rest job's workers are sized against
PART_ENV: str | None = None
POLL = 300  # seconds between looks at a workflow run under way
READ_WAITS = (10, 30, 60)  # seconds before each try again of a failed gh read of a run


class Refused(Exception):
    """A bad config: nothing is run (exit 2)."""


# ---- the config ---------------------------------------------------------------------------------

_TYPES = {"object": dict, "array": list, "string": str, "boolean": bool, "null": type(None)}


def _is(value, name: str) -> bool:
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if name == "number":
        return isinstance(value, int | float) and not isinstance(value, bool)
    return isinstance(value, _TYPES[name])


def check_schema(value, schema: dict, where: str) -> None:
    """A small JSON Schema check, of the keywords the config's schema uses."""
    types = schema.get("type")
    if types is not None:
        names = types if isinstance(types, list) else [types]
        if not any(_is(value, n) for n in names):
            raise Refused(f"{where}: must be {' or '.join(names)}, not {json.dumps(value)}")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            raise Refused(f"{where}: must not be empty")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            raise Refused(f"{where}: {json.dumps(value)} does not match {schema['pattern']}")
    if _is(value, "number") and "minimum" in schema and value < schema["minimum"]:
        raise Refused(f"{where}: must be at least {schema['minimum']}")
    if isinstance(value, dict):
        for name in schema.get("required", []):
            if name not in value:
                raise Refused(f"{where}.{name}: missing")
        props = schema.get("properties", {})
        extra = schema.get("additionalProperties", True)
        for name, item in value.items():
            if name in props:
                check_schema(item, props[name], f"{where}.{name}")
            elif extra is False:
                raise Refused(f"{where}.{name}: not a known field")
            elif isinstance(extra, dict):
                check_schema(item, extra, f"{where}.{name}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            raise Refused(f"{where}: needs at least {schema['minItems']} items")
        for i, item in enumerate(value):
            if "items" in schema:
                check_schema(item, schema["items"], f"{where}[{i}]")
        if schema.get("uniqueItems") and len({json.dumps(v) for v in value}) != len(value):
            raise Refused(f"{where}: has the same item twice")


def setup(path: Path | str) -> None:
    """The config read, checked against the schema, and set as this module's values."""
    global CONFIG, COMMAND, ROOT, PROJECT, SCRATCH, WORK, TREE, RUN_DIR, MUTANTS, RECORDS
    global TESTMAP, BASELINE, IN_PLACE, UNREACHED, DROPPED, ERRORS, FAILED, STATE, PROJECT_REL
    global PACKAGE, SOURCE_DIR, TESTS_DIR, ALSO_COPY
    global REPO, WORKFLOW, EXCLUDE, SLOW, UNFIT, INSTALL, TESTRUN_ARGS, LIMIT_GB, WORKER_GB
    global CHANGE_MINUTES, UNREAD
    global AREA_HOOK, DEFAULT_AREA, AREA_PREFIX, AREA_GLOBS, SIZE, PARALLEL, LEAST_PER_JOB
    global CHANGED_PER_JOB, JOB_MINUTES, REST_MINUTES, REST_WORKERS, MATRIX, PART_ENV
    global CI_LIMIT_GB
    path = Path(path).resolve()
    try:
        cfg = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise Refused(f"config {path}: {e.strerror}") from e
    except tomllib.TOMLDecodeError as e:
        raise Refused(f"config {path}: not TOML ({e})") from e
    check_schema(cfg, json.loads(SCHEMA.read_text(encoding="utf-8")), "config")
    project = Path(cfg["project"])
    if project.is_absolute() or ".." in project.parts or project == Path("."):
        raise Refused("config.project: a folder below the root, not the root or above it")
    tests = Path(cfg.get("tests", "tests"))
    if tests.is_absolute() or ".." in tests.parts:
        raise Refused("config.tests: a folder in the project folder, or \".\" for that folder")
    for i, also in enumerate(cfg.get("also_copy", [])):
        if Path(also).is_absolute() or ".." in Path(also).parts or Path(also) == Path("."):
            raise Refused(f"config.also_copy[{i}]: a path in the project folder")
    CONFIG = path
    COMMAND = cfg.get("command", "mutate.py")
    ROOT = (path.parent / cfg.get("root", ".")).resolve()
    PROJECT_REL = project.as_posix()
    PROJECT = ROOT / project
    PACKAGE = cfg["package"]
    SOURCE_DIR = "" if cfg.get("layout", "src") == "flat" else "src"
    TESTS_DIR = "" if tests == Path(".") else tests.as_posix()
    ALSO_COPY = [Path(x).as_posix() for x in cfg.get("also_copy", [])]
    SCRATCH = ROOT / cfg["scratch"]
    WORK = SCRATCH / "mutate"
    # mutmut changes the code it tests, so a run works in a tree of its own: on CI, the runner's
    # checkout, a clean throwaway tree; elsewhere, a git worktree of HEAD, which holds what the
    # repository does, so a path the code or tests read reads there as in the checkout.
    IN_PLACE = bool(os.environ.get(cfg.get("in_place_env", "CI")))
    TREE = ROOT if IN_PLACE else WORK / "tree"
    RUN_DIR = TREE / project
    MUTANTS = RUN_DIR / "mutants"
    RECORDS = ROOT / cfg["records"]
    TESTMAP = SCRATCH / "testmap"
    BASELINE = SCRATCH / "mutate-results" / "baseline"
    STATE = SCRATCH / "mutate-baseline.json"
    UNREACHED = WORK / "unreached.txt"  # the last run's modules, when no test file reached them
    DROPPED = WORK / "dropped.txt"  # the last run's tests that failed in mutants/ alone
    ERRORS = WORK / "dropped-errors.txt"  # each one's whole error, as pytest reported it
    FAILED = WORK / "failed.json"  # what failed in mutmut's stats or clean run (mutation_report)
    REPO = cfg.get("repo")
    WORKFLOW = cfg.get("workflow", "mutate.yml")
    EXCLUDE = cfg.get("exclude", [])
    SLOW = re.compile(cfg["slow"]) if cfg.get("slow") else None
    UNFIT = dict(cfg.get("unfit", {}))
    INSTALL = cfg.get("install", [["uv", "sync", "--frozen", "--group", "mutation", "--quiet"]])
    TESTRUN_ARGS = cfg.get("testrun", [])
    LIMIT_GB = float(cfg.get("limit_gb", 15.0))
    WORKER_GB = float(cfg.get("worker_gb", 3.0))
    CHANGE_MINUTES = float(cfg.get("change_minutes", 20.0))
    text = cfg.get("unread_text", {})
    UNREAD = ({"keywords": text.get("keywords", []), "calls": text.get("calls", [])}
              if text.get("keywords") or text.get("calls") else None)  # fmt: skip
    areas = cfg.get("areas", {})
    AREA_HOOK = areas.get("of")
    DEFAULT_AREA = areas.get("default", "core")
    AREA_PREFIX = areas.get("prefix", "")
    AREA_GLOBS = areas.get("globs", ["*"])
    ci = cfg.get("ci", {})
    SIZE, PARALLEL = ci.get("size", 1000), ci.get("parallel", 20)
    LEAST_PER_JOB, CHANGED_PER_JOB = ci.get("least_per_job", 500), ci.get("changed_per_job", 100)
    JOB_MINUTES, REST_MINUTES = ci.get("job_minutes", 330), ci.get("rest_minutes", 240)
    REST_WORKERS, MATRIX = ci.get("rest_workers", 4), ci.get("matrix", 256)
    CI_LIMIT_GB = float(ci.get("limit_gb", LIMIT_GB))
    PART_ENV = ci.get("part_env")
    _area_function.cache_clear()


def config_name() -> str:
    """The config's path, from the root where it is below it, for messages."""
    return CONFIG.relative_to(ROOT).as_posix() if CONFIG.is_relative_to(ROOT) else str(CONFIG)


def with_plugins(env: dict) -> dict:
    """An environment whose Python finds the plugins (`-p mutation_report`)."""
    path = [str(PLUGINS), *([env["PYTHONPATH"]] if env.get("PYTHONPATH") else [])]
    return {**env, "PYTHONPATH": os.pathsep.join(path)}


# ---- the layout --------------------------------------------------------------------------------
# Where the package and the tests sit in the project folder (the config's `layout`, `tests` and
# `also_copy`). mutmut names a change by its module's path from the folder it runs in, less a
# leading src/ and nothing else, and a change takes effect only where that name is the module's
# own as the tests import it. So the code is under src/, or in the project folder itself (a flat
# layout), and nowhere else. A module is named by its path from there (pkg/money.py), which is
# what the records, the test map and the areas go by in either layout.


def src_path(module: str) -> str:
    """A module's path from the project folder: src/pkg/x.py, or pkg/x.py in a flat layout."""
    return f"{SOURCE_DIR}/{module}" if SOURCE_DIR else module


def module_of(path: str) -> str:
    """The module at a path from the project folder: `src_path`, back."""
    return path.removeprefix(f"{SOURCE_DIR}/") if SOURCE_DIR else path


def repo_path(module: str) -> str:
    """A module's path from the repository's root."""
    return f"{PROJECT_REL}/{src_path(module)}"


def package_path(project: Path | None = None) -> str:
    """The package's path from the project folder: src/<package>; in a flat layout <package>,
    a folder, or <package>.py, one module, whichever `project` (the checkout's, unless given)
    holds."""
    if SOURCE_DIR:
        return f"{SOURCE_DIR}/{PACKAGE}"
    return PACKAGE if ((project or PROJECT) / PACKAGE).is_dir() else f"{PACKAGE}.py"


def source_paths(project: Path) -> list[str]:
    """What mutmut takes as the code in `project` (its `source_paths`), and copies into mutants/:
    src, or in a flat layout the package alone, never the project folder whole, which holds its
    mutants/ and its environment too."""
    return [SOURCE_DIR] if SOURCE_DIR else [package_path(project)]


def test_paths(project: Path) -> list[str]:
    """What is copied into mutants/ beside the code, for the tests: their folder, or, where they
    sit in the project folder itself, each test file and conftest.py there; then the config's
    `also_copy`."""
    tests = [TESTS_DIR] if TESTS_DIR else sorted(
        f.name for f in project.glob("*.py") if is_test_file(f.name) or f.name == "conftest.py")  # fmt: skip
    return [*tests, *(x for x in ALSO_COPY if x not in tests)]


def test_name(file: str | Path) -> str:
    """A test file as a run names it, by its path from the project folder: tests/test_x.py."""
    return f"{TESTS_DIR}/{Path(file).name}" if TESTS_DIR else Path(file).name


def is_test_file(name: str) -> bool:
    """Whether a path from the project folder is in the tests' folder (in the project folder
    itself, a test_*.py file there)."""
    if TESTS_DIR:
        return name.startswith(f"{TESTS_DIR}/")
    return "/" not in name and name.startswith("test_")


def mutants_src() -> Path:
    """Where the last run's mutants/ holds the code, and mutmut's .meta file beside each
    module."""
    return MUTANTS / SOURCE_DIR


# ---- the tests a run uses ----------------------------------------------------------------------


def _module_names(module: str) -> list[str]:
    """How a test can import a module: `pkg.ledger.lots` and `from pkg.ledger import lots`, as
    patterns."""
    dotted = module.removesuffix(".py").removesuffix("/").replace("/", ".")
    parent, _, name = dotted.rpartition(".")
    out = [re.escape(dotted) + r"\b"]
    if parent:
        out.append(rf"from {re.escape(parent)} import [^\n]*\b{re.escape(name)}\b")
    return out


def fast_tests() -> list[Path]:
    """The test files a mutation run may use: not the slow ones, nor those unfit for it."""
    return [
        f
        for f in sorted((PROJECT / TESTS_DIR).glob("test_*.py"))
        if not (SLOW and SLOW.search(f.stem)) and test_name(f) not in UNFIT
    ]


def unfit_ids() -> list[str]:
    """The single tests on the unfit list, by node id: deselected in every run."""
    return sorted(t for t in UNFIT if "::" in t)


def mapped(modules: list[str], testmap: dict[str, list[str]]) -> set[str]:
    """The test files the map says reach any module named (a directory names those in it)."""
    out: set[str] = set()
    for m in modules:
        for module, tests in testmap.items():
            if module == m or module.startswith(m.rstrip("/") + "/"):
                out.update(tests)
    return out


def tests_for(
    modules: list[str], extra: list[str], testmap: dict[str, list[str]] | None = None
) -> list[str]:
    """The fast tests that import any module named, those the map says reach one, and those
    named."""
    pats = [re.compile(p) for m in modules for p in _module_names(m)]
    reach = mapped(modules, testmap or {})
    found = []
    for f in fast_tests():
        name = test_name(f)
        if name in reach or any(p.search(f.read_text()) for p in pats):
            found.append(name)
    for x in extra:
        name = test_name(x)
        if name not in found:
            found.append(name)
    return found


# ---- the run's tree ----------------------------------------------------------------------------


def git(*args: str, cwd: Path | None = None) -> str:
    cmd = [shutil.which("git") or "git", *args]
    r = subprocess.run(cmd, cwd=cwd or ROOT, capture_output=True, text=True)  # noqa: S603
    if r.returncode:
        raise RuntimeError(f"git {' '.join(args)} exited {r.returncode}: {r.stderr.strip()}")
    return r.stdout


def refuse_dirty(paths: list[str]) -> None:
    """A run tests HEAD, in a worktree of it: what it would test (the modules, the test files
    it selects) changed and not committed would not be what it tests, so it is refused. On CI
    the checkout is what runs."""
    if IN_PLACE or not paths:
        return
    said = git("status", "--porcelain", "--untracked-files=all", "--", *paths)
    if said.strip():
        raise Refused(
            "what the run would test has changes not committed; a run tests HEAD, in "
            f"a worktree of it, so commit them first:\n{said.rstrip()}"
        )


def under_test(modules: list[str], tests: list[str]) -> list[str]:
    """The paths, from the root, of the modules and test files a run tests, with what else its
    tests read (the config's `also_copy`)."""
    read = [*tests, *ALSO_COPY] if tests else []
    return [repo_path(m) for m in modules] + [f"{PROJECT_REL}/{t}" for t in read]


def gitlinks(commit: str) -> list[tuple[str, str]]:
    """The submodules at `commit`: each one's path and the commit it pins."""
    out = []
    for line in git("ls-tree", "-r", commit).splitlines():
        meta, path = line.split("\t", 1)
        _, kind, sha = meta.split()
        if kind == "commit":
            out.append((path, sha))
    return out


def remove_tree() -> None:
    """The last run's worktree gone, with the worktrees of its submodules, and git's records of
    them pruned (a worktree removed by hand, too)."""
    shutil.rmtree(TREE, ignore_errors=True)
    git("worktree", "prune")
    for sub, _ in gitlinks("HEAD"):
        if (ROOT / sub / ".git").exists():
            git("worktree", "prune", cwd=ROOT / sub)


def make_tree() -> None:
    """Where mutmut runs, made ready: on CI the checkout itself; elsewhere a git worktree of HEAD
    made afresh, each submodule a worktree of the checkout's own at the commit HEAD pins (no
    fetch); then the config's install commands, in its project folder."""
    if not IN_PLACE:
        remove_tree()
        TREE.parent.mkdir(parents=True, exist_ok=True)
        git("worktree", "add", "--detach", "--quiet", str(TREE), "HEAD")
        for sub, sha in gitlinks("HEAD"):
            if (ROOT / sub / ".git").exists():  # one the checkout has: none, the tree neither
                git("worktree", "add", "--detach", "--quiet", str(TREE / sub), sha,
                    cwd=ROOT / sub)  # fmt: skip
    shutil.rmtree(MUTANTS, ignore_errors=True)
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    for command in INSTALL:
        cmd = [shutil.which(command[0]) or command[0], *command[1:]]
        subprocess.run(cmd, cwd=RUN_DIR, env=env, check=True)  # noqa: S603 - the config's command


def tree_python() -> str:
    """The tree's own Python, where mutmut is installed."""
    return str(RUN_DIR / ".venv" / "bin" / "python")


def pytest_args(deselect: list[str]) -> list[str]:
    """`PYTEST_ARGS`, with the tests deselected."""
    return [*PYTEST_ARGS, *(x for t in deselect for x in ("--deselect", t))]


def without_mutmut(text: str) -> str:
    """The pyproject.toml without its [tool.mutmut] tables: every line from such a header to the
    next header, a line that starts with `[`; an array's `[` inside the table doesn't end it."""
    kept, inside = [], False
    for line in text.splitlines(keepends=True):
        if line.startswith("["):
            inside = re.match(r"\[\s*tool\.mutmut\s*[\].]", line) is not None
        if not inside:
            kept.append(line)
    return "".join(kept).rstrip("\n") + "\n"


def configure(modules: list[str], tests: list[str], deselect: list[str] | None = None) -> None:
    """mutmut's settings in the tree's pyproject.toml (made where the project has none): the
    code, the modules, the tests, `PYTEST_ARGS` and the tests deselected. They replace any
    written before, so a tree is configured again after a drop or on a rerun."""
    only = []
    for m in modules:
        path = src_path(m)
        only.append(path.rstrip("/") + "/*" if (RUN_DIR / path).is_dir() else path)
    pyproject = RUN_DIR / "pyproject.toml"
    text = without_mutmut(pyproject.read_text()) if pyproject.exists() else ""
    text += (
        "\n[tool.mutmut]\n"
        f"source_paths = {json.dumps(source_paths(RUN_DIR))}\n"
        f"only_mutate = {json.dumps(only)}\n"
        f"pytest_add_cli_args_test_selection = {json.dumps(tests)}\n"
        f"pytest_add_cli_args = {json.dumps(pytest_args(deselect or []))}\n"
        # Every session in a fork of a process that only imported the tests: in mutmut's fork
        # mode the stats ran in the process the workers fork from, and they inherited what the
        # tests left there (a thread pool, its thread gone in the fork).
        'process_isolation = "forkserver"\n'
        f"also_copy = {json.dumps(test_paths(RUN_DIR))}\n"
    )
    pyproject.write_text(text)


def lay_out_mutants(modules: list[str]) -> None:
    """The tree's mutants/ as mutmut lays it out: with modules, their changes made (mutmut's own
    generation, no test run); without, the tree's code as it is, with the tests and settings
    mutmut copies beside it."""
    if modules:
        shown({}, generate=True)
        return
    shutil.rmtree(MUTANTS, ignore_errors=True)
    skip = shutil.ignore_patterns("__pycache__")
    for name in (*source_paths(RUN_DIR), *test_paths(RUN_DIR), "pyproject.toml", "uv.lock"):
        if (RUN_DIR / name).is_dir():
            shutil.copytree(RUN_DIR / name, MUTANTS / name, ignore=skip, dirs_exist_ok=True)
        elif (RUN_DIR / name).exists():
            (MUTANTS / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(RUN_DIR / name, MUTANTS / name)


def mutants_env(mode: str = "stats") -> dict[str, str]:
    """The environment mutmut's sessions run in: mutants/' code ahead of the installed one, and
    mutmut's mode (its stats, "stats"; its clean run, ""), without the checkout's environment."""
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    env = {**env, "MUTANT_UNDER_TEST": mode, "PY_IGNORE_IMPORTMISMATCH": "1",
           "PYTHONPATH": str(mutants_src())}  # fmt: skip
    return with_plugins(env)


def tree_env() -> dict[str, str]:
    """The environment of a session on the checkout's tree, outside any mutmut mode."""
    env = {k: v for k, v in os.environ.items() if k != "MUTANT_UNDER_TEST"}
    return with_plugins(env)


def reported(what: str, args: list[str], cwd: Path, python: str, env: dict) -> dict[str, str]:
    """One pytest session, and what failed in it as `mutation_report` writes it: with `what`
    "collect", the test files that fail to collect; with "tests", the tests that fail."""
    WORK.mkdir(parents=True, exist_ok=True)
    out = WORK / f"{what}-failed.json"
    out.unlink(missing_ok=True)
    var = "MUTATION_COLLECT_FAILED" if what == "collect" else "MUTATION_FAILED"
    cmd = [python, "-m", "pytest", *args]  # PYTEST_ARGS among them, with mutation_report
    r = subprocess.run(cmd, cwd=cwd, env={**env, var: str(out)}, capture_output=True, text=True)  # noqa: S603
    # 0: all passed or collected; 1: some tests failed; 2: some files failed to collect; 5: none
    # to run. Else pytest itself failed (a usage error, conftest not loading), which no test's
    # drop answers.
    ok = (0, 2, 5) if what == "collect" else (0, 1, 5)
    if r.returncode not in ok or not out.exists():
        said = "\n".join((r.stdout + r.stderr).strip().splitlines()[-20:])
        raise RuntimeError(f"pytest in {cwd} exited {r.returncode}:\n{said}")
    got = json.loads(out.read_text())
    out.unlink()
    return got if what == "collect" else got["failed"]


def collect_failures(tests: list[str], cwd: Path, python: str, env: dict) -> dict[str, str]:
    """The test files that fail to collect, each with its error: one pytest session over them
    all, as mutmut's stats run them but going on past an error."""
    if not tests:
        return {}
    return reported("collect", [*COLLECT_ARGS, *tests, *PYTEST_ARGS], cwd, python, env)


def uncollected(tests: list[str], modules: list[str]) -> tuple[dict[str, str], dict[str, str]]:
    """The test files that fail to collect in mutants/, laid out as for a run of `modules`: those
    that collect on the checkout's tree (mutants/' doing, so dropped) and those that fail there
    too (a real failure), each with its error. A local run tests only what is committed, so the
    checkout's tree holds the same tests."""
    lay_out_mutants(modules)
    in_mutants = collect_failures(tests, MUTANTS, tree_python(), mutants_env())
    on_tree = collect_failures(sorted(in_mutants), PROJECT, sys.executable, tree_env())
    dropped = {f: e for f, e in in_mutants.items() if f not in on_tree}
    return dropped, on_tree


def failing_in_mutants(
    tests: list[str], deselect: list[str], seen: dict, env: dict[str, str] | None = None
) -> dict[str, str]:
    """The tests that fail in mutants/, run in the mode mutmut's session that failed ran them
    (`seen`, as `mutation_report` wrote it) and with its `env` (a stats part's, which keeps its
    part of the tests), going on past a failure so every one is found; with the one mutmut
    saw."""
    args = [*TEST_ARGS, *tests, *pytest_args(deselect)]
    found = reported("tests", args, MUTANTS, tree_python(),
                     {**mutants_env(seen["mode"]), **(env or {})})  # fmt: skip
    return {**seen["failed"], **found}


def failing_on_tree(tests: list[str]) -> dict[str, str]:
    """Of these tests, those that fail on the checkout's tree too, each run once there."""
    if not tests:
        return {}
    return reported("tests", [*TEST_ARGS, *tests, *PYTEST_ARGS], PROJECT, sys.executable,
                    tree_env())  # fmt: skip


# An exception's line in a traceback: `AssertionError: ...`, `subprocess.CalledProcessError: ...`.
RAISED = re.compile(r"^[A-Za-z_][\w.]*(Error|Exception|Exit|Failed|Interrupt)\b")


# A traceback's line in a test file: one in a tests folder, or a test file by its name.
OWN_FILE = re.compile(r'/tests/|/test_[^/"]*\.py"')


def short(error: str) -> str:
    """An error in brief: the test file's own last line in its traceback, and the exception
    (not what pytest prints after it, such as what it truncated), the code and the exception
    held to a line's length; the file's line whole, since it names the test."""
    lines = [x.strip() for x in error.strip().splitlines() if x.strip()]
    own = [i for i, x in enumerate(lines) if x.startswith('File "') and OWN_FILE.search(x)]
    kept = lines[own[-1] : own[-1] + 2] if own else []
    raised = [x for x in lines if RAISED.match(x)] or lines[-1:]
    kept += [x for x in raised[-1:] if x not in kept]
    held = [x if x.startswith('File "') or len(x) <= 160 else x[:159] + "…" for x in kept]
    return "\n".join(f"    {x}" for x in held)


LAID_OUT = "reads a path the run's tree doesn't hold (one git ignores, or made outside the tests)"


def kind_of(error: str, ran: bool = False) -> str:
    """A guess at why a test fails in mutants/ alone, from its error, for the unfit list: as it
    collects, or (`ran`) as it runs."""
    if "CalledProcessError" in error and "git" in error:
        return "asks git about a path mutants/ holds outside the repository's files"
    if "getsource" in error or "mutmut" in error:
        return "reads a module's source, which mutants/ holds as mutmut's rewrite"
    if "FileNotFoundError" in error or "No such file or directory" in error:
        return LAID_OUT
    if "ModuleNotFoundError" in error or "ImportError" in error:
        return "imports what mutants/ doesn't hold"
    if ran:
        return "fails in mutants/ alone (see its error)"
    return "fails to collect in mutants/ alone (see its error)"


def said_dropped(dropped: dict[str, str], lead: str = "dropped", ran: bool = False) -> str:
    """Each dropped test with its error in brief and the unfit list's entry it suggests: the test
    itself is left as it is, for whoever runs it to settle (SKILL.md, *Tests a run can't use*)."""
    out = []
    how = ("fails in mutants/ and passes on the tree" if ran else
           "fails to collect in mutants/ and collects on the tree")  # fmt: skip
    for f, error in sorted(dropped.items()):
        out.append(f"{lead} {f}: it {how}")
        out.append(short(error))
        kind = kind_of(error, ran)
        out.append(f'  suggested for the unfit list ({config_name()}): "{f}" = "{kind}"')
        if kind == LAID_OUT:  # a file the tests need that the tree's install could make
            out.append(f"  or made in the run's tree by {config_name()}'s install commands")
    return "\n".join(out) + "\n"


def keep_errors(dropped: dict[str, str]) -> None:
    """Each dropped test's whole error, as pytest reported it, where the brief one is cut short
    (a long path, an assertion's repr): kept beside dropped.txt, and in a job's artifact."""
    with ERRORS.open("a") as kept:
        for test, error in sorted(dropped.items()):
            kept.write(f"==== {test}\n{error.rstrip()}\n\n")
    print(f"each one's whole error: {ERRORS}")


def said_failing(failing: dict[str, str], ran: bool = False) -> str:
    how = "fails on the tree too" if ran else "fails to collect on the tree too"
    return "".join(f"{f} {how}: a real failure\n{short(e)}\n" for f, e in sorted(failing.items()))


def preflight(args) -> int:
    """The tree made as a run makes it, and every test file a job may use collected in its
    mutants/ as mutmut's stats collect them: each that fails named, with why, before any job
    runs."""
    tests = [test_name(f) for f in fast_tests()]
    refuse_dirty(under_test(args.modules, tests))
    began = time.monotonic()
    make_tree()
    made = time.monotonic()
    configure(args.modules, tests, unfit_ids())
    dropped, failing = uncollected(tests, args.modules)
    took = f"{time.monotonic() - made:.0f} s, after the tree's {made - began:.0f} s"
    print(said_dropped(dropped, "a run drops") if dropped else "", end="")
    print(said_failing(failing), end="")
    bad = len(dropped) + len(failing)
    if bad:
        print(f"{bad} of {len(tests)} test files fail to collect in mutants/ ({took})")
        return 1
    print(f"every one of {len(tests)} test files collects in mutants/ ({took})")
    return 0


# ---- a run -------------------------------------------------------------------------------------


def _mutmut_pids() -> list[int]:
    """This checkout's mutmut and its workers, still running: they rename themselves
    `mutmut: <change>`, and another checkout's run is in its own tree."""
    out = []
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode()
            if not (cmd.startswith("mutmut: ") or "/bin/mutmut run" in cmd
                    or LAUNCH.name in cmd):  # fmt: skip
                continue
            if Path(f"/proc/{pid}/cwd").resolve().is_relative_to(RUN_DIR.resolve()):
                out.append(int(pid))
        except OSError:
            continue
    return out


def _pss_gb() -> float:
    """The run's memory: mutmut and its workers, each page shared counted once (PSS)."""
    total = 0
    for pid in _mutmut_pids():
        try:
            for line in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines():
                if line.startswith("Pss:"):
                    total += int(line.split()[1])
        except OSError:
            continue
    return total / 1024 / 1024


def _own_gb(pid: int) -> float:
    """What a worker has written of its own: its private pages, not those it shares."""
    total = 0
    for line in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines():
        if line.startswith(("Private_Clean:", "Private_Dirty:")):
            total += int(line.split()[1])
    return total / 1024 / 1024


def _workers() -> dict[int, tuple[str, float]]:
    """This run's workers still running: each one's change and its own memory."""
    out = {}
    for pid in _mutmut_pids():
        try:
            cmd = Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode()
            if cmd.startswith("mutmut: "):
                out[pid] = (cmd.removeprefix("mutmut: ").strip(), _own_gb(pid))
        except OSError:
            continue
    return out


def runaways(workers: dict[int, tuple[str, float]], cap: float) -> list[int]:
    """The workers past the memory one change may use."""
    return [pid for pid, (_, gb) in workers.items() if gb > cap]


def chosen(args) -> list[str]:
    """The changes `--only` and `--only-file` name (names or globs); none, every one."""
    return [
        *(args.only or []),
        *(Path(args.only_file).read_text().split() if args.only_file else []),
    ]


def mutmut_command(args, names: list[str] | None = None) -> list[str]:
    """The tree's mutmut over `names`, or the changes the run chose (`chosen`); through the
    launcher (plugins/mutation_launch.py) for a stats part (`args.launch` "stats"), a run on
    stats laid in ("run") or, with the config's `unread_text`, any run ("full"), which drops the
    changes to text nothing reads."""
    only = chosen(args) if names is None else names
    launch = getattr(args, "launch", None) or ("full" if UNREAD else None)
    if launch:
        return [tree_python(), str(LAUNCH), launch, "--max-children", str(args.workers), *only]
    return [str(RUN_DIR / ".venv" / "bin" / "mutmut"), "run", "--max-children", str(args.workers),
            *only]  # fmt: skip


def named(picked: list[str]) -> bool:
    """Whether changes chosen are each one change's name, none of them a glob."""
    return not any(c in n for n in picked for c in "*?[")


def alone(args) -> bool:
    """Whether the run chose one change by its name: a job of its own, for a change capped
    before."""
    picked = chosen(args)
    return len(picked) == 1 and named(picked)


def allowance(limit: float, workers: int) -> float:
    """The memory of its own one of `workers` workers may use in a run stopped past `limit`: its
    share of the limit, less `HEADROOM_GB`, or the config's `worker_gb` when that is more. A job
    of fewer workers allows each more; one of a single worker, the whole limit less the
    headroom."""
    return max(WORKER_GB, (limit - HEADROOM_GB) / max(1, workers))


def run_workers(args) -> int:
    """The changes a run runs at once: one for a change run alone, else `--workers`."""
    return 1 if alone(args) else args.workers


def worker_cap(args) -> float:
    """The memory of its own a run's worker may use: `--worker-limit` when given, else its
    `allowance`, so a change run alone, or with fewer workers beside it, may use more."""
    if args.worker_limit is not None:
        return args.worker_limit
    return allowance(args.limit, run_workers(args))


def change_env(args) -> dict[str, str]:
    """What each change's session reads (plugins/mutation_change.py): its cap in seconds (none,
    "0", for a change run alone), the catchers laid in, and where it records its own."""
    cap = 0 if alone(args) else round(CHANGE_MINUTES * 60)
    env = {"MUTATION_CAP": str(cap), "MUTATION_CATCHERS": str(WORK / "catchers.json"),
           "MUTATION_CAUGHT": str(MUTANTS / "catchers.jsonl")}  # fmt: skip
    if getattr(args, "lines", None):  # each change's tests by its lines (`lay_in_lines`)
        env["MUTATION_LINES"] = str(args.lines)
    return {**env, **unread_env()}


def unread_env() -> dict[str, str]:
    """The config's rule for text nothing reads, for the launcher and the diffs script."""
    return {"MUTATION_UNREAD": json.dumps(UNREAD)} if UNREAD else {}


def run_mutmut(args, resume: bool = False, names: list[str] | None = None) -> tuple[int, bool]:
    """The tree's mutmut from a fresh mutants/ (its map of the tests as they are), its memory
    watched: its exit code, and whether it was stopped past the limit. What failed in its stats
    or clean run is left in `FAILED`. With `resume`, it goes on in the mutants/ it left, which
    hold each outcome it saved, over `names` (`mutmut_command`), its log added to the last."""
    if not resume:
        shutil.rmtree(MUTANTS, ignore_errors=True)
        if getattr(args, "stats_file", None):  # mutmut loads its stats from mutants/
            MUTANTS.mkdir(parents=True, exist_ok=True)
            shutil.copy2(args.stats_file, MUTANTS / STATS_FILE)
    FAILED.unlink(missing_ok=True)
    env = with_plugins({**os.environ, "MUTATION_FAILED": str(FAILED), **change_env(args),
                        **getattr(args, "env", {})})  # fmt: skip
    log = (WORK / "mutmut.log").open("a" if resume else "w")
    if resume:
        log.write(f"\n{RESUMED}\n")
        log.flush()
    # The tree's own mutmut, with arguments from the command line it was run with.
    proc = subprocess.Popen(mutmut_command(args, names), cwd=RUN_DIR, env=env, stdout=log,  # noqa: S603
                            stderr=subprocess.STDOUT)  # fmt: skip
    peak, largest, stopped = 0.0, 0.0, threading.Event()
    cap = worker_cap(args)

    def watch() -> None:
        nonlocal peak, largest
        while proc.poll() is None:
            workers = _workers()
            largest = max([largest, *(gb for _, gb in workers.values())])
            for pid in runaways(workers, cap):
                name, gb = workers[pid]
                print(f"stopped {name}: {gb:.1f} GB of its own, past {cap:.1f} GB")
                with contextlib.suppress(OSError):
                    os.kill(pid, -OUT_OF_MEMORY)
            gb = _pss_gb()
            peak = max(peak, gb)
            if gb > args.limit:
                print(f"stopping: {gb:.1f} GB past the {args.limit:.0f} GB limit")
                stopped.set()
                proc.terminate()
                return
            time.sleep(5)

    threading.Thread(target=watch, daemon=True).start()
    keep_memory(args, cap, peak, largest, False)
    while proc.poll() is None:
        time.sleep(30)
        print(f"  {_progress()}", flush=True)
        # Kept as it goes: a job out of time is stopped before the run ends.
        keep_memory(args, cap, peak, largest, False)
    log.close()
    keep_memory(args, cap, peak, largest, stopped.is_set())
    print(
        f"peak memory {peak:.1f} GB (PSS), a worker's own at most {largest:.1f} GB; "
        f"log: {WORK / 'mutmut.log'}"
    )
    return proc.returncode, stopped.is_set()


def keep_memory(args, cap: float, peak: float, largest: float, stopped: bool) -> None:
    """The run's workers and the memory they used so far, in `MEMORY_FILE`, which `export` keeps
    in the job's record: what a later round's jobs are sized by (`rest_workers_for`, `pace`). Its
    peaks are the most of this run and any mutmut it ran before (after a drop, or a crash)."""
    path = WORK / MEMORY_FILE
    picked = chosen(args)
    seen = {"workers": run_workers(args), "worker_gb": round(cap, 2), "limit_gb": args.limit,
            "given": len(picked) if picked and named(picked) else 0, "peak_gb": round(peak, 2),
            "worker_peak_gb": round(largest, 2), "stopped": stopped}  # fmt: skip
    if path.exists():
        was = json.loads(path.read_text())
        seen["peak_gb"] = max(seen["peak_gb"], was["peak_gb"])
        seen["worker_peak_gb"] = max(seen["worker_peak_gb"], was["worker_peak_gb"])
        seen["stopped"] = stopped or was["stopped"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(seen) + "\n")


def failed_in_mutmut() -> dict | None:
    """What failed in mutmut's stats or clean run, as `mutation_report` wrote it, if a test did."""
    if not FAILED.exists():
        return None
    seen = json.loads(FAILED.read_text())
    return seen if seen["failed"] else None


class Stopped(Exception):
    """A run stopped before or between mutmut's rounds, having said why: exit status 1."""


def kept_drops(said: str) -> None:
    """Drops said, printed and kept in the run's `DROPPED`."""
    print(said, end="")
    DROPPED.parent.mkdir(parents=True, exist_ok=True)
    with DROPPED.open("a") as kept:
        kept.write(said)


def rounds(args, modules: list[str], tests: list[str], deselect: list[str]):
    """mutmut over `modules` with `tests`, those in `deselect` left out, from a fresh mutants/:
    first the test files that fail to collect in mutants/ alone are dropped, then, round after
    round (`DROP_ROUNDS`), the tests that fail in its stats or clean run. Its exit code, whether
    it was stopped past the memory limit, and its drops as {"uncollected": {file: error},
    "failing": {test: error}}; `Stopped` when a test fails on the tree too, every test file is
    dropped, or a test still fails after the last round."""
    drops: dict[str, dict[str, str]] = {"uncollected": {}, "failing": {}}
    configure(modules, tests, deselect)
    dropped, failing = uncollected(tests, [])
    if failing:
        print(said_failing(failing) + "stopped before mutmut: fix these first", end="")
        raise Stopped
    if dropped:
        kept_drops(said_dropped(dropped))
        keep_errors(dropped)
        drops["uncollected"] = dropped
        tests = [t for t in tests if t not in dropped]
        if not tests:
            print("every test file was dropped: nothing run")
            raise Stopped
        configure(modules, tests, deselect)
    for _ in range(DROP_ROUNDS):
        code, stopped = run_mutmut(args)
        seen = None if stopped else failed_in_mutmut()
        if seen is None:
            return code, stopped, drops
        # A test failed in mutmut's stats or clean run, which stop at the first: every test that
        # fails in mutants/ is found, and each run once on the checkout's tree.
        what = "stats" if seen["mode"] == "stats" else "clean run"
        print(f"a test failed in mutmut's {what}: finding every test that fails in mutants/")
        found = failing_in_mutants(tests, deselect, seen, getattr(args, "env", {}))
        real = failing_on_tree(sorted(found))
        if real:
            print(said_failing(real, ran=True) + "stopped: fix these first", end="")
            raise Stopped
        new = {t: e for t, e in found.items() if t not in deselect}
        if not new:
            print(f"mutmut's {what} failed, and no test fails in mutants/ run alone: see the log")
            raise Stopped
        kept_drops(said_dropped(new, ran=True))
        keep_errors(new)
        drops["failing"].update(new)
        deselect = [*deselect, *sorted(new)]
        configure(modules, tests, deselect)
        print(f"mutmut again, without {len(new)} dropped")
    print(f"a test still fails in mutmut's stats or clean run after {DROP_ROUNDS} rounds")
    raise Stopped


def run(args) -> int:
    testmap = json.loads(Path(args.map).read_text()) if args.map else None
    tests = tests_for(args.modules, args.tests or [], testmap)
    print(f"mutating {', '.join(args.modules)}")
    print(f"with {len(tests)} test files: {', '.join(Path(t).name for t in tests)}")
    UNREACHED.unlink(missing_ok=True)
    DROPPED.unlink(missing_ok=True)
    ERRORS.unlink(missing_ok=True)
    (WORK / MEMORY_FILE).unlink(missing_ok=True)
    if not tests:
        # mutmut can't run without tests; every change is untested. `export` says so.
        print("no test file reaches these modules (one run as a subprocess, say): nothing run")
        shutil.rmtree(MUTANTS, ignore_errors=True)
        for name in ("survivors.txt", "mutmut.log"):
            (WORK / name).unlink(missing_ok=True)
        UNREACHED.parent.mkdir(parents=True, exist_ok=True)
        UNREACHED.write_text("\n".join(args.modules) + "\n")
        return 0
    refuse_dirty(under_test(args.modules, tests))
    make_tree()
    lay_in_catchers(args.modules, args.catchers or [])
    tests, deselect = stats_given(args, tests)
    deselect = [*unfit_ids(), *deselect]
    lay_in_lines(args, tests, deselect)
    try:
        code, stopped, _ = rounds(args, args.modules, tests, deselect)
    except Stopped:
        return 1
    if code and not stopped:
        code, stopped = past_crashes(args, code)
    summary(None)
    # Any change whose test run couldn't start: the run ends failed, and names each, rather than
    # end as a run whose changes were all tried.
    lost = unstarted(codes(mutants_src()))
    if lost and not stopped:
        print(unstarted_report(lost, why_unstarted(next(iter(lost)))))
        return UNSTARTED_EXIT
    return 1 if stopped else code


# mutmut's report of a crash of its fork server, which runs the changes: the changes in flight
# are lost (it names ten at most), and those it finished are saved.
FORK_CRASH = re.compile(r"^(?:[\w.]+: )?Fork server crashed unexpectedly \(exit code: -?\d+\)$")
LOST = re.compile(r"^Lost (\d+) in-flight mutant\(s\):$")
LOST_NAME = re.compile(r"^  - (\S+)$")
RUNNING = "Running mutation testing"  # mutmut's line as it starts running changes


def crash_in(log: str) -> tuple[list[str], int] | None:
    """A crash of mutmut's fork server while it ran changes, in mutmut's log since its last
    resume: the changes it names lost, and how many it lost; None for no crash, or one before
    any change ran (its stats, its clean run)."""
    lines = log.rsplit(RESUMED, 1)[-1].replace("\r", "\n").split("\n")
    crash = next((i for i, x in enumerate(lines) if FORK_CRASH.match(x)), None)
    if crash is None or RUNNING not in lines[:crash]:
        return None
    for i, line in enumerate(lines[crash + 1 :], crash + 1):
        if m := LOST.match(line):
            names = []
            for x in lines[i + 1 :]:
                if not (n := LOST_NAME.match(x)):
                    break
                names.append(n[1])
            return names, int(m[1])
    return None


def set_aside(names: list[str]) -> list[str]:
    """Each change named given the exit code `CRASHED` where mutmut keeps its outcome (its
    .meta), as mutmut writes one, so a resume passes it by: those it set, still without one."""
    wanted, done = set(names), []
    for meta in sorted(mutants_src().rglob("*.meta")):
        data = json.loads(meta.read_text())
        keys = data["exit_code_by_key"]
        these = [n for n in keys if n in wanted and keys[n] is None]
        if these:
            keys.update(dict.fromkeys(these, CRASHED))
            meta.write_text(json.dumps(data, indent=4))  # as mutmut writes it
            done += these
    return sorted(done)


def unrun(args) -> list[str]:
    """The changes the run chose (`chosen`; every one without a choice) still without an
    outcome."""
    picked = chosen(args)
    return [
        n
        for keys in codes(mutants_src()).values()
        for n, c in keys.items()
        if c is None and (not picked or any(n == p or fnmatch.fnmatch(n, p) for p in picked))
    ]


def past_crashes(args, code: int) -> tuple[int, bool]:
    """mutmut resumed after each crash of its fork server while it ran changes, without the
    changes in flight, each set aside as crashed (`set_aside`): never run again, so one that
    crashes it every time can't stop the run. A resume names the changes left of the run's
    choice, since mutmut runs every change named on its command line again; without a choice,
    none, and mutmut runs those without an outcome. Ends with mutmut's exit code and whether it
    was stopped past the memory limit, once it ends without a crash, has nothing left to run, or
    crashed again past `CRASH_ROUNDS` resumes (exit code 1)."""
    resumes = 0
    while code and (lost := crash_in((WORK / "mutmut.log").read_text(errors="replace"))):
        named, count = lost
        aside = set_aside(named)
        more = count - len(named)  # mutmut names ten at most: the rest run again
        unnamed = f"; {more} more in flight, unnamed, run again" if more > 0 else ""
        print(f"mutmut's fork server crashed: {', '.join(aside) or 'nothing'} set aside as "
              f"crashed{unnamed}")  # fmt: skip
        if not aside and more <= 0:
            print("mutmut's fork server crashed with no change in flight to set aside: see the log")
            return code, False
        left = unrun(args)
        if not left:
            return 0, False
        if resumes == CRASH_ROUNDS:
            print(f"mutmut's fork server crashed again after {CRASH_ROUNDS} resumes: the rest is "
                  "left unrun")  # fmt: skip
            return 1, False
        resumes += 1
        print(f"mutmut resumed without them ({resumes} of {CRASH_ROUNDS})")
        code, stopped = run_mutmut(args, resume=True, names=left if chosen(args) else [])
        if stopped:
            return code, True
    return code, False


def _progress() -> str:
    try:
        tail = (WORK / "mutmut.log").read_bytes()[-400:].decode(errors="replace")
    except OSError:
        return "starting"
    lines = [x for x in tail.replace("\r", "\n").split("\n") if x.strip()]
    return lines[-1].strip()[:100] if lines else "starting"


# ---- stats once per run ------------------------------------------------------------------------
# mutmut's stats (each test's time, and the tests that reach each function) are the same for every
# job of a run's commit, and take a third of a job's time: a stats stage makes them once, in parts
# side by side (`stats --part k/n`, every module mutated so every function is traced), merged
# (`stats-merge`) by union, since they are per test and per function. A job's `run --stats` lays
# the merged file into mutants/, where mutmut loads it and only lists the tests, and skips its
# clean run: the stage ran the same tests on the same code and stops at the first failure.


def part_of(text: str) -> tuple[int, int]:
    """`k/n` as (k, n), 1 <= k <= n."""
    m = re.fullmatch(r"(\d+)/(\d+)", text)
    if not m or not 1 <= int(m[1]) <= int(m[2]):
        raise Refused(f"--part {text}: k/n, with 1 <= k <= n")
    return int(m[1]), int(m[2])


def head() -> str:
    return git("rev-parse", "HEAD").strip()


def stats(args) -> int:
    """One part of a run's stats: mutmut's own, over every module (so every function is traced)
    and the part's tests, the tests that fail in mutants/ alone dropped as a run drops them;
    kept in `--out` as part-<k>.json, with its commit and drops in part-<k>.meta.json."""
    k, n = part_of(args.part)
    files = [test_name(f) for f in fast_tests()]
    # The project's own split by test (its CI's parts), or every n-th test file.
    tests = files if PART_ENV else files[k - 1 :: n]
    modules = list(project_modules())
    said = f", {PART_ENV}={k}/{n}" if PART_ENV else ""
    print(f"stats part {k} of {n}: {len(modules)} modules, {len(tests)} test files{said}")
    DROPPED.unlink(missing_ok=True)
    ERRORS.unlink(missing_ok=True)
    refuse_dirty(under_test(modules, tests))
    make_tree()
    args.launch, args.env = "stats", ({PART_ENV: f"{k}/{n}"} if PART_ENV else {})
    args.only = args.only_file = None
    try:
        code, stopped, drops = rounds(args, modules, tests, unfit_ids())
    except Stopped:
        return 1
    if code or stopped or not (MUTANTS / STATS_FILE).exists():
        print(f"mutmut's stats did not finish (exit {code}): see {WORK / 'mutmut.log'}")
        return 1
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    shutil.copy2(MUTANTS / STATS_FILE, out / f"part-{k}.json")
    meta = {"commit": head(), "part": k, "parts": n, **drops}
    (out / f"part-{k}.meta.json").write_text(json.dumps(meta, indent=1) + "\n")
    print(f"{out / f'part-{k}.json'}: stats of part {k} of {n}")
    return 0


def merged_stats(paths: list[Path]) -> dict:
    """mutmut's stats files of the parts as one, in the fields `load_stats` reads: the tests that
    reached each function (their union), each test's time and the time the stats took. Without
    the fields that tie them to one run's settings (its config's fingerprint, the files it
    watched, its commit, its functions' hashes and callers), which would have mutmut start its
    stats afresh in a job whose tests are a few of the stage's; the stage's commit is checked
    instead (`stats_given`)."""
    reach: dict[str, set[str]] = defaultdict(set)
    took: dict[str, float] = {}
    spent = 0.0
    for path in paths:
        part = json.loads(path.read_text())
        for function, tests in part["tests_by_mangled_function_name"].items():
            reach[function].update(tests)
        for test, seconds in part["duration_by_test"].items():
            took[test] = max(seconds, took.get(test, 0.0))
        spent += part.get("stats_time") or 0.0
    return {"tests_by_mangled_function_name": {f: sorted(t) for f, t in sorted(reach.items())},
            "duration_by_test": dict(sorted(took.items())), "stats_time": spent}  # fmt: skip


def stats_merge(args) -> int:
    """The parts in `dir` as one stats file in `--out`, with stats.json: their commit, their
    count and every part's drops. Refused unless every part of one split of one commit is
    there."""
    src = Path(args.dir)
    metas = [json.loads(p.read_text()) for p in sorted(src.glob("part-*.meta.json"))]
    commits = {m["commit"] for m in metas}
    counts = {m["parts"] for m in metas}
    if len(commits) != 1 or len(counts) != 1:
        print(f"refused: the stats parts in {src} are of {len(commits)} commits and "
              f"{len(counts)} splits, not one of each", file=sys.stderr)  # fmt: skip
        return 1
    n = counts.pop()
    missing = sorted(set(range(1, n + 1)) - {m["part"] for m in metas})
    if missing:
        print(f"refused: stats part(s) {', '.join(map(str, missing))} of {n} missing in {src}",
              file=sys.stderr)  # fmt: skip
        return 1
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    made = merged_stats([src / f"part-{k}.json" for k in range(1, n + 1)])
    (out / STATS_FILE).write_text(json.dumps(made) + "\n")
    meta = {"commit": commits.pop(), "parts": n, "uncollected": {}, "failing": {}}
    for m in metas:
        meta["uncollected"].update(m.get("uncollected", {}))
        meta["failing"].update(m.get("failing", {}))
    (out / "stats.json").write_text(json.dumps(meta, indent=1) + "\n")
    print(f"{out / STATS_FILE}: {n} parts, {len(made['duration_by_test'])} tests, "
          f"{len(made['tests_by_mangled_function_name'])} functions reached")  # fmt: skip
    return 0


def stats_given(args, tests: list[str]) -> tuple[list[str], list[str]]:
    """With `--stats`, a stats stage's merged file for mutmut to load (`run_mutmut`) and its clean
    run skipped, when the stage ran this commit; any other commit's are passed over, and mutmut
    makes its own. The stage's drops among the run's tests are dropped here too, and kept in its
    drops as its own. The run's tests and the tests it deselects."""
    args.stats_file, args.launch = None, None
    if not getattr(args, "stats", None):
        return tests, []
    given = Path(args.stats)
    try:
        made = json.loads((given / "stats.json").read_text())
    except (OSError, ValueError):
        print(f"no stats stage's stats in {given}: mutmut makes its own")
        return tests, []
    if made.get("commit") != head():
        print(f"the stats in {given} are of {made.get('commit')}, not this commit: mutmut makes "
              "its own")  # fmt: skip
        return tests, []
    args.stats_file, args.launch = given / STATS_FILE, "run"
    files = {f: e for f, e in made.get("uncollected", {}).items() if f in tests}
    ids = {t: e for t, e in made.get("failing", {}).items() if t.split("::")[0] in tests}
    if files:
        kept_drops(said_dropped(files))
        keep_errors(files)
    if ids:
        kept_drops(said_dropped(ids, ran=True))
        keep_errors(ids)
    print(f"stats from the stats stage of this commit ({made['parts']} parts): mutmut loads them "
          "and skips its clean run")  # fmt: skip
    return [t for t in tests if t not in files], sorted(ids)


# ---- outcomes and survivors --------------------------------------------------------------------


def codes(src: Path) -> dict[str, dict[str, int | None]]:
    """Each change's exit code from mutmut's .meta files under `src`, by file."""
    out = {}
    for meta in sorted(src.rglob("*.meta")):
        rel = meta.relative_to(src).as_posix().removesuffix(".meta")
        out[rel] = json.loads(meta.read_text())["exit_code_by_key"]
    return out


def outcomes(src: Path) -> tuple[dict[str, Counter], dict[str, Counter], list[str]]:
    """A run's outcomes from mutmut's .meta files under `src`: by file, by function, and the
    survivors' names."""
    return counted(codes(src))


def crashed_in(by_file_codes: dict[str, dict[str, int | None]]) -> list[str]:
    """The changes set aside as crashed (`past_crashes`), by name."""
    return sorted(n for keys in by_file_codes.values() for n, c in keys.items() if c == CRASHED)


def counted(by_file_codes: dict[str, dict[str, int | None]]):
    """Exit codes by file as outcomes: by file, by function, and the survivors' names."""
    by_file: dict[str, Counter] = defaultdict(Counter)
    by_fn: dict[str, Counter] = defaultdict(Counter)
    survivors = []
    for rel, keys in by_file_codes.items():
        for name, code in keys.items():
            outcome = OUTCOME.get(code, "suspicious")
            by_file[rel][outcome] += 1
            by_fn[name.rsplit("__mutmut_", 1)[0]][outcome] += 1
            if outcome == "survived":
                survivors.append(name)
    return by_file, by_fn, survivors


def unstarted(by_file_codes: dict[str, dict[str, int | None]]) -> dict[str, tuple[list[int], int]]:
    """The functions with changes whose test run couldn't start (`UNSTARTED`), as mutmut names
    them (`pkg.money.x_total`): for each, those changes by mutmut's numbers for them, and how many
    changes it has; the most first."""
    lost: dict[str, list[int]] = defaultdict(list)
    of: Counter = Counter()
    for keys in by_file_codes.values():
        for name, code in keys.items():
            fn, number = name.rsplit("__mutmut_", 1)
            of[fn] += 1
            if code == UNSTARTED:
                lost[fn].append(int(number))
    most_first = sorted(lost.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    return {fn: (sorted(ns), of[fn]) for fn, ns in most_first}


def _spans(numbers: list[int]) -> str:
    """Sorted numbers as their runs: 1, 2, 3, 7 is "1-3, 7"."""
    runs: list[list[int]] = []
    for n in numbers:
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in runs)


def unstarted_lines(lost: dict[str, tuple[list[int], int]]) -> list[str]:
    """Each function with changes whose test run couldn't start, and which of its changes
    (`<function>__mutmut_<number>` is a change's name)."""
    out = []
    for fn, (ns, of) in lost.items():
        some = ("change " if len(ns) == 1 else "changes ") + _spans(ns)
        out.append(f"  {len(ns):5} of {of:5}  {fn}: {'every change' if len(ns) == of else some}")
    return out


def unstarted_count(lost: dict[str, tuple[list[int], int]]) -> str:
    """How many changes' test runs couldn't start, in words: what every report of them starts
    with."""
    total = sum(len(ns) for ns, _ in lost.values())
    if total == 1:
        return (f"1 change's test run couldn't start (mutmut's exit {UNSTARTED}): it is not run, "
                "and doesn't count as caught")  # fmt: skip
    return (f"{total} changes' test runs couldn't start (mutmut's exit {UNSTARTED}): they are not "
            "run, and none of them counts as caught")  # fmt: skip


def unstarted_report(lost: dict[str, tuple[list[int], int]], why: str) -> str:
    """What a run that ends failed on its unstarted changes says: how many, each by its function
    and mutmut's number for it, what pytest says of the tests of the first function (`why`), and
    what to do."""
    return "\n".join([
        f"\n{unstarted_count(lost)}. By function, of its changes:",
        *unstarted_lines(lost),
        why,
        "A function with every change unstarted has a test pytest can't start: fix the test. One "
        "with a few has changes that may themselves break pytest's start. Then run these changes "
        "again (--only, or a later round, which runs the changes not run).",
    ])  # fmt: skip


def why_unstarted(function: str) -> str:
    """What pytest says when it is given a function's tests as mutmut gives them to a change's
    session, by their ids as its stats noted them, in the last run's mutants/: the ids it can't
    find (its exit 4, which is a worker's `UNSTARTED`), or that it finds them all when asked
    afresh."""
    try:
        stats = json.loads((MUTANTS / STATS_FILE).read_text())
        ids = sorted(stats["tests_by_mangled_function_name"][function])
    except (OSError, ValueError, KeyError):
        return (f"mutmut's stats in {MUTANTS} don't name the tests of {function}, so pytest "
                "wasn't asked why.")  # fmt: skip
    code = 0
    for at in range(0, len(ids), 500):  # as arguments, a few hundred at a time
        cmd = [tree_python(), "-m", "pytest", *COLLECT_ARGS, *PYTEST_ARGS, *ids[at : at + 500]]
        r = subprocess.run(cmd, cwd=MUTANTS, env=mutants_env(""), capture_output=True,  # noqa: S603
                           text=True)  # fmt: skip
        said =[x.strip() for x in (r.stdout + r.stderr).splitlines() if x.startswith("ERROR")]
        code = code or r.returncode
        if r.returncode == 4 and said:
            return (
                f"pytest, given the {len(ids)} tests of {function} by the ids mutmut's stats "
                "noted, refuses them (its exit 4):\n"
                + "\n".join(f"  {x}" for x in said[:10])
                + "\nAn id pytest can't find again isn't the same in every process (it holds a "
                "process id, a temporary path, a time, an object's address) or isn't one pytest "
                "reads back as it wrote it."
            )
    return (f"pytest, given the {len(ids)} tests of {function} by the ids mutmut's stats noted, "
            f"finds them when asked afresh (its exit {code}): the cause is in the run's own "
            f"sessions; see {WORK / 'mutmut.log'}.")  # fmt: skip


def summary(_args) -> int:
    """The outcomes by file and the survivors by function, and each survivor's change."""
    by_file, by_fn, survivors = outcomes(mutants_src())
    if not by_file:
        print("no run yet")
        return 1
    print("\nby file: killed, timeout, survived, no tests, crashed, not run")
    for rel, c in by_file.items():
        print(f"  {rel:40} {c['killed']:5} {c['timeout']:4} {c['survived']:5} "
              f"{c['no tests']:4} {c['crashed']:4} {c['not run']:5}")  # fmt: skip
    print("\nsurvivors by function")
    for fn, c in sorted(by_fn.items(), key=lambda x: -x[1]["survived"]):
        if c["survived"]:
            print(f"  {c['survived']:4} of {sum(c.values()):4}  {fn.removeprefix(PACKAGE + '.')}")
    write_survivors(WORK / "survivors.txt", survivors, src_of(mutants_src()))
    print(f"\n{len(survivors)} survivors; each change in {WORK / 'survivors.txt'}")
    if crashed := crashed_in(codes(mutants_src())):
        print(f"\n{len(crashed)} crashed (mutmut's fork server died while they ran):")
        print("".join(f"  {n}\n" for n in crashed), end="")
    return 0


def src_of(src: Path) -> dict[str, str]:
    """Each change's file, as mutmut names it from the tree (src/pkg/x.py), by its .meta."""
    return {n: src_path(rel) for rel, keys in codes(src).items() for n in keys}


def shown(names: dict[str, str], generate: bool = False) -> dict[str, str]:
    """`mutmut show`'s diff of each change, in one process in the tree (`mutation_diffs`); with
    `generate`, of the tree's mutants made afresh."""
    cmd = [tree_python(), str(PLUGINS / "mutation_diffs.py")]
    asked = json.dumps({"generate": generate, "names": names})
    env = {**os.environ, **unread_env()}
    r = subprocess.run(cmd, cwd=RUN_DIR, input=asked, capture_output=True, text=True, check=True,  # noqa: S603
                       env=env)  # fmt: skip
    return json.loads(r.stdout.rsplit("\n", 1)[-1])


def write_survivors(path: Path, survivors: list[str], files: dict[str, str]) -> None:
    """Each survivor's name and its diff's lines, as `diffs` reads them."""
    got = shown({n: files[n] for n in survivors}) if survivors else {}
    with path.open("w") as out:
        for name in survivors:
            out.write(f"# {name}\n" + "".join(x + "\n" for x in hunk(got.get(name, ""))))


def hunk(shown: str) -> list[str]:
    """The lines of `mutmut show`'s diff: those unchanged around the change (` `), removed
    (`-`) and added (`+`), without its headers."""
    lines = shown.splitlines()
    at = next((i for i, x in enumerate(lines) if x.startswith("@@")), len(lines))
    return [x for x in lines[at + 1 :] if x[:1] in (" ", "-", "+")]


# ---- records -----------------------------------------------------------------------------------


def counts(by_file: dict[str, Counter]) -> dict:
    """Outcomes as a record keeps them: the totals, and each file's."""

    def row(c: Counter) -> dict:
        out = {k: c[k] for k in COUNTED[:-1]}
        out["not run"] = sum(c.values()) - sum(out.values())
        return out

    whole = sum(by_file.values(), Counter())
    return {**row(whole), "files": {f: row(c) for f, c in sorted(by_file.items())}}


def blob(path: Path) -> str:
    """A file's content as git names it, so a later checkout can tell whether it changed."""
    cmd = [shutil.which("git") or "git", "hash-object", str(path)]
    r = subprocess.run(cmd, capture_output=True, text=True, check=True)  # noqa: S603
    return r.stdout.strip()


def ran(module: str) -> Path:
    """A module as the last run mutated it: the run's tree's, or the checkout's without one."""
    there = RUN_DIR / src_path(module)
    return there if there.exists() else PROJECT / src_path(module)


# A drop as a run writes it in dropped.txt (`said_dropped`), and the entry it suggests: in this
# script's words or an older run's ("suggested for mutate.UNFIT: "<test>": "<kind>"").
DROP_LINE = re.compile(r"^dropped (.+?): it fails ")
SUGGESTED = re.compile(r'^\s+suggested for [^"]*"([^"]+)"\s*[=:]\s*"([^"]*)"')


def drops_in(path: Path, job: str | None, run: str | None) -> list[dict]:
    """The tests a run's dropped.txt names, each with its kind and the job and run that dropped
    it."""
    out: list[dict] = []
    for line in path.read_text().splitlines() if path.exists() else []:
        if m := DROP_LINE.match(line):
            out.append({"test": m[1], "kind": None, "job": job, "run": run})
        elif (m := SUGGESTED.match(line)) and out and out[-1]["test"] == m[1]:
            out[-1]["kind"] = m[2]
    return out


def drops_of(dirs: list[Path]) -> list[dict]:
    """The tests the runs `export` kept dropped: each job's, with the run it was part of (its
    run.json, as `downloaded` keeps it)."""
    out = []
    for d in dirs:
        job = (
            json.loads((d / "job.json").read_text())["name"] if (d / "job.json").exists() else None
        )
        ran = d.parent / "run.json"
        run = json.loads(ran.read_text())["run"] if ran.exists() else None
        out += drops_in(d / "dropped.txt", job, run)
    return sorted(out, key=lambda e: (e["test"], e["job"] or "", e["run"] or ""))


def records_with_drops() -> list[str]:
    """The records that name dropped tests: each must be settled before it is committed, so a
    committed one names none. A record from before drops were recorded names none."""
    return [r["name"] for r in records() if r.get("dropped")]


def found_order(name: str) -> tuple[int, int]:
    """A found bug's place in a record: a review's ids ("CR3-412") first, then issues ("#412"),
    each by number."""
    return (1, int(name[1:])) if name.startswith("#") else (0, int(name.split("-")[1]))


def recorded(
    record: dict,
    by_file: dict[str, Counter],
    first: bool,
    args,
    content: dict | None = None,
    dropped: list[dict] | None = None,
    crashed: list[str] | None = None,
) -> dict:
    """`record` with this run added: the first run's outcomes, modules and each one's content
    as it ran (`first_content`, the checkout's unless given), or the settling run's outcomes,
    its modules joined to the first's, pull request, bugs found, equivalents and each file's
    content; either way, the tests this run dropped (`dropped`) and the changes it set aside as
    crashed (`crashed`)."""
    out = dict(record)
    out["dropped"] = dropped or []
    out["crashed"] = crashed or []
    if first:
        out["first"] = counts(by_file)
        out["modules"] = sorted(by_file)
        here = [f for f in sorted(by_file) if ran(f).exists()]
        out["first_content"] = content or {f: blob(ran(f)) for f in here}
        return out
    out["last"] = counts(by_file)
    # A module the first run skipped as current, changed since, is the area's all the same.
    out["modules"] = sorted({*out.get("modules", []), *by_file})
    out["pr"] = args.pr
    out["found"] = sorted({*out.get("found", []), *(args.found or [])}, key=found_order)
    if args.equivalent is not None:
        out["equivalent"] = args.equivalent
    out["content"] = {f: blob(ran(f)) for f in out["modules"]}
    return out


@functools.cache
def blob_at(repo: str, commit: str, rel: str) -> str:
    """A module's content (its git blob id) at a run's commit, fetched from the run's repository
    when the checkout lacks it."""
    git = shutil.which("git") or "git"
    spec = [git, "rev-parse", f"{commit}:{repo_path(rel)}"]
    r = subprocess.run(spec, cwd=ROOT, capture_output=True, text=True)  # noqa: S603
    if r.returncode:
        fetch = [git, "fetch", "--no-tags", "-q", f"https://github.com/{repo}", commit]
        subprocess.run(fetch, cwd=ROOT, check=True)  # noqa: S603 - our own command
        r = subprocess.run(spec, cwd=ROOT, capture_output=True, text=True, check=True)  # noqa: S603
    return r.stdout.strip()


def contents(dirs: list[Path]) -> tuple[dict[str, str], list[str]]:
    """Each module's content in the commits its jobs ran on (`downloaded` keeps each run's),
    those with nothing to change included, and the modules two of them saw differently: their
    outcomes don't add up."""
    seen: dict[str, set[str]] = defaultdict(set)
    for d in dirs:
        ran = json.loads((d.parent / "run.json").read_text())
        named = json.loads((d / "job.json").read_text())["modules"].split()
        for rel in {*codes(d / "src"), *named}:  # with those mutmut found nothing to change in
            seen[rel].add(blob_at(ran["repo"], ran["commit"], rel))
    one = {m: next(iter(b)) for m, b in sorted(seen.items()) if len(b) == 1}
    return one, sorted(m for m, b in seen.items() if len(b) > 1)


def merged(dirs: list[Path]) -> dict[str, dict[str, int | None]]:
    """The exit codes of runs `export` kept, change by change: a later run's outcome over an
    earlier one's, and an outcome over none or capped (a job finishing what another left unrun
    mutates the same modules, and runs only those changes)."""
    out: dict[str, dict[str, int | None]] = defaultdict(dict)
    gone = unread_of(dirs)
    for d in dirs:
        for rel, keys in codes(d / "src").items():
            for name, code in keys.items():
                if name in gone:
                    continue
                if unrun_rank(code) >= unrun_rank(out[rel].get(name, None)):
                    out[rel][name] = code
    return dict(out)


def unread_of(dirs: list[Path]) -> set[str]:
    """The changes to text nothing reads that the runs `export` kept dropped (`UNREAD_FILE`):
    left out of the outcomes, though a run made before the rule ran them."""
    return {n for d in dirs if (d / UNREAD_FILE).exists()
            for n in (d / UNREAD_FILE).read_text().split()}  # fmt: skip


def unrun_rank(code: int | None) -> int:
    """How far a change's exit code got: none (0); capped, stopped past its worker's memory
    limit, or its test run unstarted (1: run again), an outcome (2). A later run's stands over an
    earlier one's of the same or less."""
    return 0 if code is None else 1 if code in ALONE or code == UNSTARTED else 2


def outcomes_of(dirs: list[Path]) -> tuple[dict[str, Counter], list[str]]:
    """The outcomes by file and the survivors of runs `export` kept, together."""
    by_file, _, survivors = counted(merged(dirs))
    return by_file, survivors


def record(args) -> int:
    if args.from_:
        by_file, _ = outcomes_of([Path(d) for d in args.from_])
        dropped = drops_of([Path(d) for d in args.from_])
        crashed = crashed_in(merged([Path(d) for d in args.from_]))
        lost = unstarted(merged([Path(d) for d in args.from_]))
    else:
        by_file, _, _ = outcomes(mutants_src())
        dropped = drops_in(DROPPED, None, "local")
        crashed = crashed_in(codes(mutants_src()))
        lost = unstarted(codes(mutants_src()))
    if not by_file:
        print("no run yet")
        return 1
    if not args.first and args.pr is None:
        print("name the pull request the run is settled in: --pr N")
        return 1
    path = RECORDS / f"{args.name}.json"
    old = json.loads(path.read_text()) if path.exists() else {"name": args.name}
    if not args.first and "first" not in old:
        print(f"{path.name} has no first run: record it with --first before settling")
        return 1
    new = recorded(old, by_file, args.first, args, dropped=dropped, crashed=crashed)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(new, indent=2) + "\n")
    print(f"{path.relative_to(ROOT)}: the {'first' if args.first else 'settling'} run")
    if dropped:
        print(f"it dropped {len(dropped)} tests: settle each before the record is committed")
    if crashed:
        print(f"{len(crashed)} changes crashed mutmut: look into each")
    if lost:
        print(f"{unstarted_count(lost)}: run them again once their cause is fixed")
        print("\n".join(unstarted_lines(lost)))
    return 0


def records() -> list[dict]:
    """Every record, by name."""
    return [json.loads(p.read_text()) for p in sorted(RECORDS.glob("*.json"))]


# ---- modules, areas and the plan ----------------------------------------------------------------


def code_lines(path: Path) -> int:
    lines = path.read_text().splitlines()
    return sum(1 for x in lines if x.strip() and not x.lstrip().startswith("#"))


def project_modules() -> dict[str, int]:
    """Each module a mutation run covers, with its code lines: not those the config excludes,
    nor a file without code."""
    out = {}
    package = PROJECT / package_path()
    for p in sorted(package.rglob("*.py")) if package.is_dir() else [package] * package.exists():
        rel = module_of(p.relative_to(PROJECT).as_posix())
        if any(fnmatch.fnmatch(rel, x) for x in EXCLUDE):
            continue
        if n := code_lines(p):
            out[rel] = n
    return out


def head_blobs() -> dict[str, str]:
    """Each module's content at HEAD, as git names it: pkg/x.py → its blob id."""
    cmd = [shutil.which("git") or "git", "ls-tree", "-r", "HEAD", "--",
           f"{PROJECT_REL}/{package_path()}"]  # fmt: skip
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=True)  # noqa: S603
    out = {}
    for line in r.stdout.splitlines():
        meta, path = line.split("\t", 1)
        out[module_of(path.removeprefix(f"{PROJECT_REL}/"))] = meta.split()[2]
    return out


def current_modules() -> set[str]:
    """The modules whose settled run is current: their content unchanged since. A run not yet
    settled (no pull request) doesn't count."""
    blobs = head_blobs()
    runs: dict[str, bool] = {}
    for r in records():
        if not r.get("pr"):
            continue
        for m in r["modules"]:
            runs[m] = r.get("content", {}).get(m) == blobs.get(m)
    return {m for m, same in runs.items() if same}


@functools.cache
def _area_function():
    module, _, name = (AREA_HOOK or "").partition(":")
    return getattr(importlib.import_module(module), name) if AREA_HOOK else None


def area_of(module: str) -> str:
    """A module's area: the config's function's, or its first folder under the package; else
    the default area."""
    hook = _area_function()
    if hook:
        return hook(repo_path(module)) or DEFAULT_AREA
    parts = module.split("/")
    return parts[1] if len(parts) > 2 else DEFAULT_AREA


def pack(modules: dict[str, int], size: int) -> list[list[str]]:
    """Modules in jobs of about `size` code lines, the largest first, each into the first job
    with room; a module larger than `size` is a job of its own."""
    jobs: list[tuple[int, list[str]]] = []
    for m, n in sorted(modules.items(), key=lambda kv: (-kv[1], kv[0])):
        for i, (total, ms) in enumerate(jobs):
            if total + n <= size:
                jobs[i] = (total + n, [*ms, m])
                break
        else:
            jobs.append((n, [m]))
    return [sorted(ms) for _, ms in jobs]


def slug(area: str) -> str:
    return area.removeprefix(AREA_PREFIX).replace("/", "-")


def plan_jobs(modules: dict[str, int], areas: list[str], size: int, skip: set[str]) -> list[dict]:
    """The baseline's jobs: each area's modules (of those the globs name) packed by size."""
    by_area: dict[str, dict[str, int]] = defaultdict(dict)
    for m, n in modules.items():
        area = area_of(m)
        if m in skip or not any(fnmatch.fnmatch(area, a) for a in areas):
            continue
        by_area[area][m] = n
    out = []
    for area in sorted(by_area):
        for k, ms in enumerate(pack(by_area[area], size), 1):
            lines = sum(by_area[area][m] for m in ms)
            out.append({"name": f"{slug(area)}-{k}", "area": area, "lines": lines,
                        "size": f"{lines} lines", "modules": " ".join(ms)})  # fmt: skip
    return out


def changes_of(modules: list[str]) -> dict[str, list[str]]:
    """Each module's changes, by name, as mutmut makes them in the tree: its own generation,
    no test run, so they are the changes a run of the same code and mutmut makes."""
    refuse_dirty(under_test(modules, []))
    make_tree()
    configure(modules, [])
    shown({}, generate=True)
    # The .meta files sit beside mutants/' own code: `src/pkg/x.py`.
    return {module_of(rel): list(keys) for rel, keys in codes(MUTANTS).items()}


def split_jobs(
    jobs: list[dict], changes: dict[str, list[str]], parallel: int, least: int
) -> tuple[list[dict], dict[str, list[str]]]:
    """A full run's jobs, each of more changes than its share split: the share is the run's
    changes over the jobs it may run at once, never under `least`, and a split job's changes
    are dealt out (one function's spread) to jobs named as round 0 of its rest
    (`loans-1.r0-1`), which run only theirs. `changes` holds the jobs a test reaches."""
    total = sum(len(these) for these in changes.values())
    share = max(least, -(-total // parallel))
    out: list[dict] = []
    names: dict[str, list[str]] = {}
    for job in jobs:
        these = changes.get(job["name"], [])
        if len(these) <= share:
            out.append(job)
            continue
        parts = -(-len(these) // share)
        for k in range(parts):
            name = f"{job['name']}.r0-{k + 1}"
            names[name] = these[k::parts]
            out.append({**job, "name": name, "lines": 0, "size": f"{len(names[name])} changes",
                        "only": f"{name}.txt"})  # fmt: skip
    return out, names


def added_lines(base: str, module: str) -> set[str]:
    """The lines the module has gained since `base`, stripped: what a change must sit on."""
    d = subprocess.run(  # noqa: S603 - our own command
        ["git", "diff", "-U0", base, "--", repo_path(module)],  # noqa: S607
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout  # fmt: skip
    return {x[1:].strip() for x in d.splitlines() if x.startswith("+") and not x.startswith("+++")}


def on_added(diff: str, added: set[str]) -> bool:
    """Whether a change's diff touches only added lines: every line it takes away is one of
    them (a fix's run covers what it wrote)."""
    gone = [
        x[1:].strip() for x in diff.splitlines() if x.startswith("-") and not x.startswith("---")
    ]
    gone = [x for x in gone if x]
    return bool(gone) and all(x in added for x in gone)


def changed_jobs(base: str) -> tuple[list[dict], dict[str, list[str]]]:
    """Jobs for the changes on the lines written since `base`, a module's at a time (its own
    tests alone, so a job's first full test run is short), each of about `CHANGED_PER_JOB`
    changes dealt out across its functions."""
    files = subprocess.run(  # noqa: S603 - our own command
        ["git", "diff", "--name-only", base, "--", f"{PROJECT_REL}/{package_path()}"],  # noqa: S607
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout.split()  # fmt: skip
    modules = project_modules()
    changed = [module_of(f.removeprefix(f"{PROJECT_REL}/")) for f in files]
    changed = [m for m in changed if m in modules]
    if not changed:
        return [], {}
    named = {n: src_path(m) for m, these in changes_of(changed).items() for n in these}
    diffs = shown(named)
    added = {m: added_lines(base, m) for m in changed}
    by_area: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for n, f in sorted(named.items()):
        m = module_of(f)
        if on_added(diffs.get(n, ""), added.get(m, set())):
            by_area[area_of(m)][m].append(n)
    jobs: list[dict] = []
    names: dict[str, list[str]] = {}
    for area, mods in sorted(by_area.items()):
        k = 0
        for m, these in sorted(mods.items()):
            parts = max(1, -(-len(these) // CHANGED_PER_JOB))
            for part in range(parts):
                k += 1
                name = f"{slug(area)}.c-{k}"
                names[name] = these[part::parts]  # dealt out: one function's spread
                jobs.append({"name": name, "area": area, "lines": 0,
                             "size": f"{len(names[name])} changes", "modules": m,
                             "only": f"{name}.txt"})  # fmt: skip
    return jobs, names


def plan(args) -> int:
    if args.changed:
        jobs, names = changed_jobs(args.changed)
        write_changes(Path(args.rest_dir), names)
        print(json.dumps(jobs))
        print(f"{len(jobs)} jobs, {sum(len(x) for x in names.values())} changes", file=sys.stderr)
        return 0
    if args.rest:
        given = downloaded(args.rest)
        if args.jobs:  # only these baseline jobs' unrun changes: another's are under way
            given = {n: d for n, d in given.items() if source_of(n) in args.jobs}
        jobs, names = rest_jobs(given)
        write_changes(Path(args.rest_dir), names)
        print(json.dumps(jobs))
        print(f"{len(jobs)} jobs, {sum(len(x) for x in names.values())} changes", file=sys.stderr)
        return 0
    modules = project_modules()
    if args.modules:
        modules = {m: n for m, n in modules.items() if m in args.modules}
    skip = set() if args.all or args.modules else current_modules()
    jobs = plan_jobs(modules, args.areas, args.size, skip)
    if args.jobs:  # an earlier run's jobs again: the same tree's plan names them the same
        again = {source_of(n) for n in args.jobs}  # a split job's part: its job, whole again
        unknown = sorted(again - {j["name"] for j in jobs})
        if unknown:
            print(f"not in the plan: {' '.join(unknown)}", file=sys.stderr)
            return 1
        jobs = [j for j in jobs if j["name"] in again]
    total = sum(j["lines"] for j in jobs)
    if args.parallel:
        testmap = TESTMAP / "map.json"
        reach = json.loads(testmap.read_text()) if testmap.exists() else None
        reached = [j for j in jobs if tests_for(j["modules"].split(), [], reach)]
        made = changes_of([m for j in reached for m in j["modules"].split()]) if reached else {}
        changes = {j["name"]: [n for m in j["modules"].split() for n in made.get(m, [])]
                   for j in reached}  # fmt: skip
        jobs, names = split_jobs(jobs, changes, args.parallel, args.least)
        write_changes(Path(args.rest_dir), names)
    print(json.dumps(jobs))
    print(f"{len(jobs)} jobs, {total} code lines", file=sys.stderr)
    return 0


def write_changes(out: Path, names: dict[str, list[str]]) -> None:
    """Each job's changes, one a line, for `run --only-file`."""
    out.mkdir(parents=True, exist_ok=True)
    for name, these in names.items():
        (out / f"{name}.txt").write_text("\n".join(these) + "\n")


# ---- the test map ------------------------------------------------------------------------------


def testrun(_args) -> int:
    """The fast tests under coverage, each test's setup, call and teardown a context of its own
    (plugins/mutation_testmap.py): one part of the map."""
    TESTMAP.mkdir(parents=True, exist_ok=True)
    varies = TESTMAP / f"varies-{os.urandom(6).hex()}.txt"  # the parts' folders merge into one
    env = with_plugins({**os.environ, "COVERAGE_FILE": str(TESTMAP / ".coverage"),
                        "COVERAGE_CORE": "ctrace", "MUTATION_VARIES": str(varies)})  # fmt: skip
    files = [test_name(f) for f in fast_tests()]
    cmd = [sys.executable, "-m", "coverage", "run", "-m", "pytest", "-q", *TESTRUN_ARGS,
           "-p", "mutation_testmap", *files]  # fmt: skip
    # A failing test still maps what it reached; the project's checks are where tests must pass.
    r = subprocess.run(cmd, cwd=PROJECT, env=env)  # noqa: S603 - our own command
    print(f"tests exited {r.returncode}")
    return 0


def module_map(by_line: dict[int, list[str]]) -> tuple[list[str], dict | None]:
    """A module's measurements, by line, as the test files that reach it and its lines: {"tests":
    [id], "lines": {line: [index]}, "shared": [line]}, a line run outside any test (as the code
    is imported) or by a shared fixture among the shared. A context of a test's file alone (an
    older map's) gives its files, and no lines."""
    files: set[str] = set()
    tests: dict[str, int] = {}
    lines: dict[str, list[int]] = {}
    shared: set[int] = set()
    per_test = False
    for line, contexts in sorted(by_line.items()):
        ran: set[int] = set()
        for context in contexts:
            test, bar, phase = context.rpartition("|")
            if not bar:  # a test file's context, or none (the import)
                if is_test_file(context):
                    files.add(context)
                else:
                    shared.add(line)
                continue
            per_test = True
            files.add(test.split("::")[0])
            if phase == SHARED or not test:
                shared.add(line)
            else:
                ran.add(tests.setdefault(test, len(tests)))
        if ran:
            lines[str(line)] = sorted(ran)
    kept = {"tests": list(tests), "lines": lines, "shared": sorted(shared)} if per_test else None
    return sorted(f for f in files if is_test_file(f)), kept


def measured_module(file: str) -> str | None:
    """The module a measured file is, wherever the checkout that ran it sat (a part's runner):
    found by the package's place at the end of its path, src/<package>/..., or in a flat layout
    <project folder>/<package>/... or <project folder>/<package>.py. None for any other file."""
    inside = f"/{SOURCE_DIR or Path(PROJECT_REL).name}/{PACKAGE}"
    if f"{inside}/" in file:
        return f"{PACKAGE}/" + file.split(f"{inside}/", 1)[1]
    return f"{PACKAGE}.py" if not SOURCE_DIR and file.endswith(f"{inside}.py") else None


def testmap(_args) -> int:
    """The parts' measurements combined: each module's reaching test files, in map.json, and its
    lines with the tests that ran each, in lines/<module>.json, with every test measured and
    those whose path varies in lines/_known.json."""
    import coverage

    data_file = TESTMAP / ".coverage"
    cov = coverage.Coverage(data_file=str(data_file))
    cov.combine([str(TESTMAP)], keep=False)
    data = coverage.CoverageData(basename=str(data_file))
    data.read()
    out: dict[str, list[str]] = {}
    folder = TESTMAP / LINES
    shutil.rmtree(folder, ignore_errors=True)
    known: set[str] = set()
    for f in data.measured_files():
        rel = measured_module(f)
        if rel is None:
            continue
        out[rel], lines = module_map(data.contexts_by_lineno(f))
        if lines is not None:
            known.update(lines["tests"])
            (folder / rel).parent.mkdir(parents=True, exist_ok=True)
            (folder / f"{rel}.json").write_text(json.dumps(lines) + "\n")
    (TESTMAP / "map.json").write_text(json.dumps(dict(sorted(out.items())), indent=1) + "\n")
    if known:
        varies = {x for p in TESTMAP.glob("varies-*.txt") for x in p.read_text().split("\n") if x}
        kept = {"known": sorted(known), "varies": sorted(varies)}
        (folder / "_known.json").write_text(json.dumps(kept) + "\n")
    print(f"{TESTMAP / 'map.json'}: {len(out)} modules; {len(known)} tests by line")
    return 0


# ---- a CI job's run, kept; the rest of its changes ----------------------------------------------


def export(args) -> int:
    """The last run's outcomes (mutmut's .meta files, each by its module's path under `dir`/src
    whatever the layout), survivors, drops, crashed changes (in its job.json) and log, in `dir`.
    A run stopped by the job's time limit is stopped here for good first; what it finished is
    kept, since mutmut saves each outcome as it comes."""
    for pid in _mutmut_pids():
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)
    out = Path(args.dir)
    out.mkdir(parents=True, exist_ok=True)
    src = mutants_src()
    for meta in src.rglob("*.meta"):
        at = out / "src" / meta.relative_to(src)
        at.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(meta, at)
    by_file, _, survivors = outcomes(src)
    # Each survivor's change: from its summary, or, a run stopped before it, from its mutants;
    # its name always.
    if (WORK / "survivors.txt").exists():
        shutil.copy2(WORK / "survivors.txt", out / "survivors.txt")
    else:
        try:
            write_survivors(out / "survivors.txt", survivors, src_of(src))
        except (OSError, subprocess.CalledProcessError, ValueError):
            (out / "survivors.txt").write_text("".join(f"# {n}\n" for n in survivors))
    for kept in (WORK / "mutmut.log", DROPPED, ERRORS, MUTANTS / "catchers.jsonl",
                 MUTANTS / UNREAD_FILE):  # fmt: skip
        if kept.exists():
            shutil.copy2(kept, out / kept.name)
    job = {"name": args.name, "area": args.area, "modules": args.modules}
    if UNREACHED.exists():
        job["unreached"] = True
    if crashed := crashed_in(codes(src)):
        job["crashed"] = crashed
    if (WORK / MEMORY_FILE).exists():
        job["memory"] = json.loads((WORK / MEMORY_FILE).read_text())
    (out / "job.json").write_text(json.dumps(job) + "\n")
    changes = sum(sum(c.values()) for c in by_file.values())
    print(f"{out}: {changes} changes, {len(survivors)} survivors")
    return 0


# ---- catchers ----------------------------------------------------------------------------------
# A caught change's first failing test (its catcher) is recorded by its session
# (plugins/mutation_change.py) in mutants/catchers.jsonl, a line {"function", "change", "test"};
# `export` keeps the file, `gather` merges the runs' into <records>/catchers/<area>.json,
# {function: {change: test}}, and a run lays its areas' into its tree as each function's tests
# ranked, so a change's session runs first the tests that caught its function's other changes.
# Only the order of a change's tests follows from them, never which tests run or an outcome.


def catcher_rows(path: Path) -> dict[str, dict[str, str]]:
    """A catchers file as {function: {change: test}}: an area's, or a job's lines."""
    try:
        text = path.read_text()
    except OSError:
        return {}
    if path.suffix != ".jsonl":
        try:
            return json.loads(text)
        except ValueError:  # only an order follows from it: a broken file orders nothing
            return {}
    out: dict[str, dict[str, str]] = defaultdict(dict)
    for line in text.splitlines():
        with contextlib.suppress(ValueError, KeyError, TypeError):
            row = json.loads(line)
            out[row["function"]][row["change"]] = row["test"]
    return dict(out)


def merge_catchers(into: dict[str, dict[str, str]], more: dict[str, dict[str, str]]) -> None:
    """`more`'s catchers added to `into`'s, a change's in `more` over its in `into`."""
    for function, by_change in more.items():
        into.setdefault(function, {}).update(by_change)


def area_catchers(area: str) -> Path:
    return RECORDS / "catchers" / f"{slug(area)}.json"


def keep_catchers(area: str, dirs: list[Path]) -> None:
    """The jobs' catchers merged into the area's file, a later job's over an earlier one's."""
    path = area_catchers(area)
    kept = catcher_rows(path)
    for d in dirs:
        merge_catchers(kept, catcher_rows(d / "catchers.jsonl"))
    if kept:
        path.parent.mkdir(parents=True, exist_ok=True)
        tidy = {f: dict(sorted(c.items())) for f, c in sorted(kept.items())}
        path.write_text(json.dumps(tidy, indent=1) + "\n")


def lay_in_catchers(modules: list[str], more: list[str]) -> None:
    """The catchers of the modules' areas, and those given, as each function's tests ranked by
    the changes they caught (the most first, ties by name), where the sessions read them."""
    rows: dict[str, dict[str, str]] = {}
    for area in sorted({area_of(m) for m in modules}):
        merge_catchers(rows, catcher_rows(area_catchers(area)))
    for path in more:
        merge_catchers(rows, catcher_rows(Path(path)))
    ranked = {}
    for function, by_change in sorted(rows.items()):
        caught = Counter(by_change.values())
        ranked[function] = sorted(caught, key=lambda t: (-caught[t], t))
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / "catchers.json").write_text(json.dumps(ranked) + "\n")


# A job's changes left unrun are run by later jobs, each given as many as its time allows by
# mutmut's estimates. mutmut runs a job's changes the quickest first, so those left are the
# slowest: each at least the slowest it reached (its estimate is a change's worst case, every
# one of its tests run, as for a survivor). A killed change stops at its first failing test, and
# fewer than half survive, so a job is given twice what its worst case allows. An estimate is
# its tests' time alone, not a change's session around them, so no more than half what a
# worker of the slowest job of its latest round to run out of time finished in the same time
# either (those left are slower than those it reached): the first run, then the round that left
# them. A job that runs out of time again leaves the rest to the next round.
# A job's workers are as many as its module allows by the memory a worker of its jobs was seen to
# use, each allowed more than that (`rest_workers_for`): a module whose tests grow a worker large
# runs fewer at once, down to one, with more changes each, rather than stopping them or the run.


def source_of(name: str) -> str:
    """The baseline job a job finishing its changes belongs to (`auth-1.r2-3`: auth-1's)."""
    return name.split(".r", 1)[0]


def round_of(name: str) -> int:
    """The round of a job finishing its changes (`auth-1.r2-3`: 2), 0 for the baseline job's."""
    m = re.search(r"\.r(\d+)-\d+$", name)
    return int(m.group(1)) if m else 0


def memory_of(d: Path) -> dict | None:
    """A job's record of its workers and the memory they used (`keep_memory`): none for a job run
    before jobs kept it."""
    return json.loads((d / "job.json").read_text()).get("memory")


def pace(named: list[tuple[str, Path]]) -> float | None:
    """The fewest changes a worker finished, in a job of the latest round that ran out of time:
    one whose record shows it neither stopped past the run's limit nor finished every change it
    was given. None when no job did: a job that finished its changes (one run alone among them),
    one stopped for its memory, or one with no record says nothing of the pace."""
    by_round: dict[int, list[float]] = defaultdict(list)
    for name, d in named:
        seen = memory_of(d)
        if not seen or seen["stopped"]:
            continue
        keys = [c for keys in merged([d]).values() for c in keys.values()]
        done = sum(c is not None for c in keys)
        if 0 < done < (seen["given"] or len(keys)):
            by_round[round_of(name)].append(done / seen["workers"])
    return min(by_round[max(by_round)]) if by_round else None


def need_of(dirs: list[Path]) -> float:
    """The most memory of its own a worker of these jobs was seen to use: each job's record, or,
    for a job with none that stopped a change's worker past its memory, the config's
    `worker_gb`, where it was stopped."""
    most = 0.0
    for d in dirs:
        if seen := memory_of(d):
            most = max(most, seen["worker_peak_gb"])
        elif OUT_OF_MEMORY in (c for keys in codes(d / "src").values() for c in keys.values()):
            most = max(most, WORKER_GB)
    return most


def rest_workers_for(need: float) -> int:
    """The most workers, up to `REST_WORKERS`, a rest job may run so that each may use more than
    `need` (its `allowance` at the CI jobs' limit): a change stopped past its worker's memory
    gets more in the next. One, the least, when none does."""
    fits = [w for w in range(1, REST_WORKERS + 1) if allowance(CI_LIMIT_GB, w) > need]
    return max(fits, default=1)


def spent_of(dirs: list[Path]) -> set[str]:
    """The changes stopped past their worker's memory in a job of one worker, which allows the
    most: no later round gives them more, so they are left not run."""
    return {n for d in dirs if (memory_of(d) or {}).get("workers") == 1
            for keys in codes(d / "src").values()
            for n, c in keys.items() if c == OUT_OF_MEMORY}  # fmt: skip


def slowest(dirs: list[Path]) -> float:
    """The largest of mutmut's estimates, in seconds, in the runs `export` kept."""
    most = 0.0
    for d in dirs:
        for meta in (d / "src").rglob("*.meta"):
            est = json.loads(meta.read_text()).get("estimated_durations_by_key") or {}
            most = max([most, *est.values()])
    return most


def rest_jobs(jobs: dict[str, Path]) -> tuple[list[dict], dict[str, list[str]]]:
    """Jobs for the changes the runs left unrun, each baseline job's, with those stopped past
    their worker's memory, split by its estimates and pace among jobs of as many workers as its
    memory allows (`rest_workers_for`), a change stopped past its cap in a job of its own
    (uncapped there), and each new job's changes. A change whose test run couldn't start is one
    left unrun: run again, its cause fixed or not. A change stopped past its memory with a worker
    alone is left not run, and said."""
    by_source: dict[str, list[tuple[str, Path]]] = defaultdict(list)
    for name, d in jobs.items():
        by_source[source_of(name)].append((name, d))
    out: list[dict] = []
    names: dict[str, list[str]] = {}
    for source, named in sorted(by_source.items()):
        dirs = [d for _, d in named]
        first = json.loads((dirs[0] / "job.json").read_text())
        if first.get("unreached"):
            continue
        if ran_nothing(dirs):  # its setup failed: run again by name once the cause is fixed
            print(f"{source} ran nothing: run it again by name", file=sys.stderr)
            continue
        codes_now = [(n, c) for keys in merged(dirs).values() for n, c in keys.items()]
        spent = spent_of(dirs)
        if gone := sorted(n for n, c in codes_now if c == OUT_OF_MEMORY and n in spent):
            print(f"{source}: left not run, stopped past its memory with a worker alone: "
                  f"{' '.join(gone)}", file=sys.stderr)  # fmt: skip
        unrun = sorted(n for n, c in codes_now
                       if c is None or c == UNSTARTED
                       or c == OUT_OF_MEMORY and n not in spent)  # fmt: skip
        capped = sorted(n for n, c in codes_now if c == CAPPED)
        workers = rest_workers_for(need_of(dirs))
        parts = [(these, workers) for these in split_unrun(named, unrun, workers)]
        r = max(round_of(n) for n, _ in named) + 1
        for k, (these, w) in enumerate(parts + [([n], 1) for n in capped], 1):
            name = f"{source}.r{r}-{k}"
            names[name] = these
            out.append({"name": name, "area": first["area"], "lines": 0,
                        "size": f"{len(these)} changes", "modules": first["modules"],
                        "only": f"{name}.txt", "workers": w})  # fmt: skip
    if len(out) > MATRIX:
        print(f"{len(out) - MATRIX} jobs wait for the next round", file=sys.stderr)
        out = out[:MATRIX]
        names = {j["name"]: names[j["name"]] for j in out}
    return out, names


def split_unrun(named: list[tuple[str, Path]], unrun: list[str], workers: int) -> list[list[str]]:
    """A baseline job's changes left without an outcome, split into jobs of `workers` workers by
    its estimates and pace, dealt out so one function's changes are spread."""
    if not unrun:
        return []
    dirs = [d for _, d in named]
    worst = slowest(dirs)
    each = int(2 * REST_MINUTES * 60 * workers / worst) if worst else len(unrun)
    if (per_worker := pace(named)) is not None:
        each = min(each, int(per_worker * workers * REST_MINUTES / JOB_MINUTES / 2))
    parts = max(1, -(-len(unrun) // max(1, each)))
    return [unrun[k::parts] for k in range(parts)]


# ---- gathering CI runs -------------------------------------------------------------------------


def head_of(repo: str, run: str) -> str:
    """The commit a workflow run ran."""
    view = [shutil.which("gh") or "gh", "run", "view", run, "-R", repo,
            "--json", "headSha", "-q", ".headSha"]  # fmt: skip
    return subprocess.run(view, capture_output=True, text=True, check=True).stdout.strip()  # noqa: S603


def downloaded(runs: list[str]) -> dict[str, Path]:
    """The workflow runs' artifacts, downloaded once, by job name: a job run again in a later
    run replaces the earlier one."""
    jobs: dict[str, Path] = {}
    for given in runs:
        repo, _, run = given.rpartition(":")  # owner/repo:run for a fork's run
        repo = repo or REPO
        if not repo:
            raise Refused(f"run {run}: name its repository (owner/repo:{run}) or set config.repo")
        dest = SCRATCH / "mutate-ci" / run
        if not dest.exists():
            gh = [shutil.which("gh") or "gh", "run", "download", run, "-R", repo,
                  "-p", "mutation-*", "-D", str(dest)]  # fmt: skip
            subprocess.run(gh, check=True)  # noqa: S603 - our own command
        if not (dest / "run.json").exists():  # the commit it ran, for each module's content
            ran = {"repo": repo, "run": run, "commit": head_of(repo, run)}
            (dest / "run.json").write_text(json.dumps(ran) + "\n")
        for job in sorted(dest.glob("*/job.json")):
            jobs[json.loads(job.read_text())["name"]] = job.parent
    return jobs


def diffs(dirs: list[Path]) -> dict[str, list[str]]:
    """Each survivor's lines of `mutmut show`'s diff, by name, from the jobs' survivors.txt
    (a later job's over an earlier one's: the same code, so the same change)."""
    out: dict[str, list[str]] = {}
    for d in dirs:
        f = d / "survivors.txt"
        lines: list[str] = []
        for x in f.read_text().splitlines() if f.exists() else []:
            if x.startswith("# "):
                lines = out[x[2:].split(":")[0].strip()] = []
            else:
                lines.append(x)
    return out


@functools.cache
def source(content: str) -> str:
    """A file's text by its git blob id."""
    cmd = [shutil.which("git") or "git", "cat-file", "-p", content]
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, check=True).stdout  # noqa: S603


def function_of(name: str) -> str:
    """The function a change is in, from mutmut's name for it: `x__show__mutmut_8` is
    `_show`, `xǁSpanǁholds__mutmut_7` is `Span.holds`."""
    key = re.sub(r"__mutmut_\d+$", "", name.rsplit(".", 1)[1])
    return ".".join(key[1:].split("ǁ")[1:]) if key.startswith("xǁ") else key[2:]


@functools.lru_cache(maxsize=8)
def parsed(text: str) -> ast.Module:
    return ast.parse(text)


def function_node(text: str, function: str) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    """A function of a module, by its name (`Span.holds` for a method)."""
    *owner, fn = function.split(".")
    body = parsed(text).body
    for cls in owner:
        body = next((n.body for n in body if isinstance(n, ast.ClassDef) and n.name == cls), [])
    return next((n for n in body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
                 and n.name == fn), None)  # fmt: skip


def removed_lines(text: str, function: str, diff: list[str]) -> list[int] | None:
    """The lines of a module a change removes: where its unchanged and removed lines are found
    in its function, when found there once."""
    node = function_node(text, function)
    old = [x for x in diff if x[:1] in (" ", "-")]
    gone = [i for i, x in enumerate(old) if x[:1] == "-"]
    if node is None or not gone:
        return None
    start = (node.decorator_list[0].lineno if node.decorator_list else node.lineno) - 1
    lines = [x.strip() for x in text.splitlines()[start : node.end_lineno]]
    want = [x[1:].strip() for x in old]  # mutmut prints a method's code dedented
    at = [i for i in range(len(lines) - len(want) + 1) if lines[i : i + len(want)] == want]
    return [start + at[0] + i + 1 for i in gone] if len(at) == 1 else None


def line_of(text: str, function: str, diff: list[str]) -> int | None:
    """The line of a module where a change's first removed line is (`removed_lines`)."""
    found = removed_lines(text, function, diff)
    return found[0] if found else None


# ---- a change's tests, by its lines ------------------------------------------------------------
# The test map's run measures each test's setup, call and teardown in a context of its own
# (plugins/mutation_testmap.py), and a fixture shared between tests (any scope but a function's)
# as shared; `testmap` keeps, beside map.json, each module's lines and the tests that ran each
# (<testmap>/lines/<module>.json), and every test it measured (`_known.json`, with those whose
# path varies from run to run: Hypothesis's). A run given the map writes, for each change, the
# tests that ran the lines it changes, where its session reads them (plugins/mutation_change.py):
# a test that never runs a changed line can't tell the change apart, so leaving it out changes no
# outcome. Never fewer than the lines need: a test the map didn't measure, or whose path varies,
# always runs; a change on lines run by a shared fixture or outside any test, in its function's
# signature or decorators (run at import), in a function whose results are cached or that keeps
# state between calls (a later test reads what an earlier one ran), or whose lines aren't found
# keeps every test of its function.

LINES = "lines"  # the test map's folder of each module's lines
SHARED = "shared"  # the test map's phase for a fixture shared between tests


def statement_span(body: list[ast.stmt], line: int) -> tuple[int, int] | None:
    """The lines of the innermost statement in `body` holding `line`: a simple statement's
    whole; a compound one's header (the lines before its body: an `if`'s test, a `with`'s
    items), a handler's or a case's; the whole statement for a line in none of its parts (an
    `else:`). None outside every statement."""
    for node in body:
        if not node.lineno <= line <= (node.end_lineno or node.lineno):
            continue
        handlers = getattr(node, "handlers", []) or []
        cases = getattr(node, "cases", []) or []
        blocks = [getattr(node, f, None) or [] for f in ("body", "orelse", "finalbody")]
        blocks += [h.body for h in handlers] + [c.body for c in cases]
        if not any(blocks):
            return node.lineno, node.end_lineno or node.lineno
        first = (node.body or [None])[0]
        if first is not None and line < first.lineno:
            return node.lineno, first.lineno - 1
        for block in blocks:
            if found := statement_span(block, line):
                return found
        for part in [*handlers, *cases]:
            at = part.lineno if isinstance(part, ast.ExceptHandler) else part.pattern.lineno
            if at <= line < part.body[0].lineno:
                return at, part.body[0].lineno - 1
        return node.lineno, node.end_lineno or node.lineno
    return None


def cached(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Whether a decorator keeps the function's results (`functools.cache`, `lru_cache`,
    `cached_property`, a memo): a later test reads what an earlier one's call ran."""
    return any(w in ast.unparse(d).lower() for d in node.decorator_list for w in ("cache", "memo"))


def own_names(node: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    """The names local to a function's own call: its parameters and the names it assigns, not
    those only a function nested in it assigns."""
    args = node.args
    names = {a.arg for a in [*args.posonlyargs, *args.args, *args.kwonlyargs,
                             *filter(None, [args.vararg, args.kwarg])]}  # fmt: skip
    todo: list[ast.AST] = list(node.body)
    while todo:
        n = todo.pop()
        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            names.add(n.name)
            continue
        if isinstance(n, ast.Lambda):
            continue
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            names.add(n.id)
        todo.extend(ast.iter_child_nodes(n))
    return names


def keeps_state(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Whether the function writes state that outlives its call, which a later test may read
    without running the line that wrote it (a lazy setup, a memo): a `global`, a `nonlocal` of
    a name not its own (a function nested in it sharing its call's locals is not), or an item
    or attribute stored on a name that is neither a parameter nor its own local."""
    names = own_names(node)
    names |= {n.id for n in ast.walk(node) if isinstance(n, ast.Name)
              and isinstance(n.ctx, ast.Store)}  # fmt: skip
    for n in ast.walk(node):
        if isinstance(n, ast.Global):
            return True
        if isinstance(n, ast.Nonlocal) and not set(n.names) <= own_names(node):
            return True
        if isinstance(n, ast.Subscript | ast.Attribute) and isinstance(n.ctx, ast.Store | ast.Del):
            root = n.value
            while isinstance(root, ast.Subscript | ast.Attribute | ast.Call):
                root = root.func if isinstance(root, ast.Call) else root.value
            if not (isinstance(root, ast.Name) and root.id in names):
                return True
    return False


def changed_span(text: str, function: str, diff: list[str]) -> set[int] | None:
    """The lines whose runs a change can be told apart by: each statement it changes, whole
    (`statement_span`). None where every test of its function must run: its lines not found,
    a cached function or one that keeps state between calls, or a change in its signature or
    decorators, which run at import."""
    removed = removed_lines(text, function, diff)
    node = function_node(text, function)
    if not removed or node is None or cached(node) or keeps_state(node):
        return None
    top = node.decorator_list[0].lineno if node.decorator_list else node.lineno
    if any(top <= x < node.body[0].lineno for x in removed):
        return None
    span: set[int] = set()
    for x in removed:
        found = statement_span(node.body, x)
        if found is None:
            return None
        span.update(range(found[0], found[1] + 1))
    return span


@functools.lru_cache(maxsize=64)
def module_lines(folder: Path, module: str) -> dict | None:
    """A module's lines in the test map (`testmap`): {"tests": [id], "lines": {line: [index]},
    "shared": [line]}; None when the map has none."""
    try:
        got = json.loads((folder / f"{module}.json").read_text())
    except (OSError, ValueError):
        return None
    got["shared"] = set(got.get("shared", []))
    return got


def tests_by_lines(text: str, function: str, diff: list[str], mapped: dict) -> set[str] | None:
    """The tests that ran a change's lines (`changed_span`), by the map's lines of its module;
    None where every test of its function must run (`changed_span`, or a line run by a shared
    fixture or outside any test)."""
    span = changed_span(text, function, diff)
    if span is None or span & mapped["shared"]:
        return None
    lines, tests = mapped["lines"], mapped["tests"]
    return {tests[i] for x in sorted(span) for i in lines.get(str(x), [])}


def lay_in_lines(args, tests: list[str], deselect: list[str]) -> None:
    """With a test map that has its lines (`--map`, <map's folder>/lines), each change's tests by
    its lines, where its session reads them (`MUTATION_LINES`): <WORK>/lines/<change>.json,
    {"keep": [test]}, and the map's `_known.json`. A change with no file keeps every test of
    its function. The changes' diffs are made as mutmut makes them, in the tree."""
    args.lines = None
    folder = Path(args.map).resolve().parent / LINES if args.map else None
    out = WORK / LINES
    shutil.rmtree(out, ignore_errors=True)
    if folder is None or not (folder / "_known.json").exists():
        return
    known = json.loads((folder / "_known.json").read_text())
    configure(args.modules, tests, deselect)
    lay_out_mutants(args.modules)
    picked = chosen(args)
    names = {n: rel for rel, keys in codes(MUTANTS).items() for n in keys
             if not picked or any(n == p or fnmatch.fnmatch(n, p) for p in picked)}  # fmt: skip
    diffs = shown(names)
    out.mkdir(parents=True, exist_ok=True)
    shutil.copy2(folder / "_known.json", out / "_known.json")
    said: Counter = Counter()
    module_lines.cache_clear()
    for name, rel in sorted(names.items()):
        mapped = module_lines(folder, module_of(rel))
        text = (RUN_DIR / rel).read_text()
        keep = None if mapped is None else tests_by_lines(
            text, function_of(name), hunk(diffs.get(name, "")), mapped)  # fmt: skip
        if keep is None:
            said["every test of its function"] += 1
            continue
        said["the tests of its lines" if keep else "no test runs its lines"] += 1
        (out / f"{name}.json").write_text(json.dumps({"keep": sorted({*keep, *known["varies"]})}))
    args.lines = out
    print("tests by line: " + ", ".join(f"{n} {what}" for what, n in sorted(said.items())))


def survivor_entries(
    dirs: list[Path], content: dict[str, str], made: dict[str, list[str]] | None = None
) -> list[dict]:
    """The surviving changes of runs `export` kept, each with its module, function, line and
    the lines it removed and added, in the module's order; a change the jobs kept no diff of
    takes it from `made` (`remade`)."""
    by_name = {n: rel for rel, keys in merged(dirs).items() for n, c in keys.items() if c == 0}
    kept = diffs(dirs)
    out = []
    for name, rel in by_name.items():
        diff = kept.get(name) or (made or {}).get(name, [])
        function = function_of(name)
        found = diff and rel in content
        out.append({
            "name": name, "module": rel, "function": function,
            "line": line_of(source(content[rel]), function, diff) if found else None,
            "removed": [x[1:] for x in diff if x[:1] == "-"],
            "added": [x[1:] for x in diff if x[:1] == "+"],
        })  # fmt: skip
    number = lambda e: int(e["name"].rsplit("_", 1)[1])  # noqa: E731
    return sorted(out, key=lambda e: (e["module"], e["line"] or 0, e["function"], number(e)))


def unshown(dirs: list[Path]) -> dict[str, str]:
    """The survivors the jobs kept no diff of (a job stopped before its summary), by file."""
    kept = diffs(dirs)
    return {n: rel for rel, keys in merged(dirs).items() for n, c in keys.items()
            if c == 0 and not kept.get(n)}  # fmt: skip


def remade(missing: dict[str, str], content: dict[str, str]) -> dict[str, list[str]]:
    """The diffs of survivors no job kept, from mutmut's mutants made again in a tree of HEAD:
    the same code and mutmut name the same changes. A module whose code at HEAD is no longer
    what the runs mutated is left out."""
    at_head = head_blobs()
    same = {f for f in set(missing.values()) if f in at_head and content.get(f) == at_head[f]}
    asked = {n: src_path(f) for n, f in missing.items() if f in same}
    if not asked:
        return {}
    make_tree()
    configure(sorted(same), [])
    got = shown(asked, generate=True)
    print(f"{len(asked)} survivors' changes made again from mutmut's mutants of HEAD")
    return {n: hunk(d) for n, d in got.items() if d}


def unread_at_head(dirs: list[Path]) -> None:
    """Each job `export` kept without the changes it dropped as text nothing reads (a run made
    before the config's `unread_text`) given them, from mutmut's mutants of its modules made
    again in a tree of HEAD, where HEAD's code is what the job ran: the same code and mutmut name
    the same changes. A job with a module changed since keeps none, and its changes count."""
    lacking = [d for d in dirs if not (d / UNREAD_FILE).exists()]
    if not UNREAD or not lacking:
        return
    content, _ = contents(lacking)
    at_head = head_blobs()
    fit = [d for d in lacking
           if all(f in at_head and content.get(f) == at_head[f] for f in codes(d / "src"))]  # fmt: skip
    modules = sorted({f for d in fit for f in codes(d / "src")})
    if not modules:
        return
    make_tree()
    configure(modules, [])
    shown({}, generate=True)
    path = MUTANTS / UNREAD_FILE
    gone = set(path.read_text().split()) if path.exists() else set()
    for d in fit:
        these = sorted(n for keys in codes(d / "src").values() for n in keys if n in gone)
        (d / UNREAD_FILE).write_text("".join(f"{n}\n" for n in these))
    print(f"{len(gone)} changes to text nothing reads, made again from mutmut's mutants of HEAD, "
          f"left out of {len(fit)} jobs made before the rule")  # fmt: skip


def ran_nothing(dirs: list[Path]) -> bool:
    """Whether a job `export` kept, with those finishing its changes, was stopped before its
    first change had an outcome."""
    by_file, _ = outcomes_of(dirs)
    return not any(c[k] for c in by_file.values() for k in COUNTED[:-1])


def gather(args) -> int:
    """Baseline runs' artifacts downloaded, each area's first run recorded as `baseline-<area>`,
    and its survivors kept for the sweep. A job run again in a later run replaces the earlier
    one, and the jobs finishing a job's changes add theirs to its; an area with a job that ran
    nothing (stopped before its first change, with nothing finished for it since) is not
    recorded. An area with changes whose test run couldn't start is recorded with them not run,
    each named by function, and the gathering fails (1)."""
    jobs = downloaded(args.run)
    unread_at_head([d for d in jobs.values()
                    if not json.loads((d / "job.json").read_text()).get("unreached")])  # fmt: skip
    by_area: dict[str, list[Path]] = defaultdict(list)
    for d in jobs.values():
        by_area[json.loads((d / "job.json").read_text())["area"]].append(d)
    unreached = [
        d for d in jobs.values() if json.loads((d / "job.json").read_text()).get("unreached")
    ]
    print("area: changes, killed, survived, no tests, crashed, not run")
    unrun: list[str] = []
    differ: list[str] = []
    kept: list[tuple[str, list[Path], dict[str, str]]] = []
    for area, dirs in sorted(by_area.items()):
        by_file, _ = outcomes_of(dirs)
        c = counts(by_file)
        total = sum(c[k] for k in COUNTED)
        print(f"  {area:22} {total:6} {c['killed'] + c['timeout']:6} {c['survived']:6} "
              f"{c['no tests']:5} {c['crashed']:5} {c['not run']:5}")  # fmt: skip
        by_source: dict[str, list[Path]] = defaultdict(list)
        for d in dirs:
            if d not in unreached:
                by_source[source_of(json.loads((d / "job.json").read_text())["name"])].append(d)
        empty = [s for s, ds in sorted(by_source.items()) if ran_nothing(ds)]
        if empty:
            unrun += empty
            continue
        content, mixed = contents([d for d in dirs if d not in unreached])
        if mixed:  # the runs saw different code: its outcomes don't add up
            differ += mixed
            continue
        kept.append((area, dirs, content))
        keep_catchers(area, dirs)
        if not args.no_record:
            name = f"baseline-{slug(area)}"
            path = RECORDS / f"{name}.json"
            old = json.loads(path.read_text()) if path.exists() else {"name": name}
            path.parent.mkdir(parents=True, exist_ok=True)
            new = recorded(old, by_file, True, args, content, drops_of(dirs),
                           crashed_in(merged(dirs)))  # fmt: skip
            path.write_text(json.dumps(new, indent=2) + "\n")
    # The diffs no job kept, made again at once for every area, then each area's survivors.
    missing = {n: f for _, dirs, _ in kept for n, f in unshown(dirs).items()}
    made = remade(missing, {f: b for _, _, c in kept for f, b in c.items()}) if missing else {}
    keep = BASELINE if args.no_record else RECORDS / "survivors"  # an area's to a file
    keep.mkdir(parents=True, exist_ok=True)
    for area, dirs, content in kept:
        found = survivor_entries(dirs, content, made)
        lines = ",\n".join(json.dumps(e, ensure_ascii=False) for e in found)
        (keep / f"{slug(area)}.json").write_text(f"[\n{lines}\n]\n")
    print(f"survivors by area in {keep}")
    for d in unreached:
        job = json.loads((d / "job.json").read_text())
        print(f"no test file reaches {job['modules']} ({job['area']}): for its sweep")
    named = [(slug(a), drops_of(ds)) for a, ds, _ in kept]
    for area, these in named:
        for e in these:
            print(f"{area}: {e['job']} (run {e['run']}) dropped {e['test']}: {e['kind']}")
    if any(these for _, these in named):
        print("settle each dropped test before the records are committed")
    for area, dirs, _ in kept:
        for n in crashed_in(merged(dirs)):
            print(f"{slug(area)}: {n} crashed mutmut: look into it")
    # A change whose test run couldn't start is recorded not run, never as caught, and said.
    lost = said_unstarted({slug(a): unstarted(merged(ds)) for a, ds in sorted(by_area.items())},
                          f"{COMMAND} baseline --jobs <their jobs>, or a rest round")  # fmt: skip
    print(lost, end="")
    if unrun:
        print(f"ran nothing, so their areas are not recorded: {' '.join(sorted(unrun))}")
    if differ:
        print("changed between the runs, so their areas are not recorded (run them again on "
              f"one commit): {' '.join(differ)}")  # fmt: skip
    return 1 if unrun or differ or lost else 0


# ---- the baseline's loop, and staleness ---------------------------------------------------------


def gh(*args: str) -> str:
    cmd = [shutil.which("gh") or "gh", *args]
    return subprocess.run(cmd, capture_output=True, text=True, check=True).stdout  # noqa: S603


def gh_read(*args: str) -> str:
    """A gh read of a run, tried again after each of READ_WAITS when it fails: a run just
    started isn't listed at once, and the API fails now and then. Only reads: a dispatch tried
    again would start a second run."""
    for pause in READ_WAITS:
        try:
            return gh(*args)
        except subprocess.CalledProcessError as e:
            said = (e.stderr or "").strip().splitlines()
            print(f"gh {' '.join(args[:2])} failed ({said[-1] if said else e}): again in "
                  f"{pause} s", flush=True)  # fmt: skip
            time.sleep(pause)
    return gh(*args)


def dispatch(repo: str, ref: str, inputs: dict[str, str]) -> str:
    """Starts the mutation workflow; its run's id."""
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 60))
    fields = [x for k, v in inputs.items() if v for x in ("-f", f"{k}={v}")]
    out = gh("workflow", "run", WORKFLOW, "-R", repo, "--ref", ref, *fields)
    if m := re.search(r"/actions/runs/(\d+)", out):
        return m.group(1)
    for _ in range(20):  # an older gh prints no link: the newest dispatch since
        time.sleep(6)
        listed = json.loads(gh_read("run", "list", "-R", repo, "--workflow", WORKFLOW,
                                    "--branch", ref, "--event", "workflow_dispatch", "-L", "5",
                                    "--json", "databaseId,createdAt"))  # fmt: skip
        newer = [r for r in listed if r["createdAt"] >= since]
        if newer:
            return str(newer[0]["databaseId"])
    raise RuntimeError("the run started but can't be found: name it in the state file")


def status(repo: str, run: str) -> tuple[str, dict[str, int], list[str]]:
    """A run's status, its jobs counted by state, and those that failed."""
    got = json.loads(gh_read("run", "view", run, "-R", repo, "--json", "status,jobs"))
    count: dict[str, int] = {}
    failed = []
    for j in got["jobs"]:
        state = j["conclusion"] or j["status"]
        count[state] = count.get(state, 0) + 1
        if j["conclusion"] in ("failure", "cancelled"):
            failed.append(j["name"])
    return got["status"], count, failed


def wait(repo: str, run: str) -> list[str]:
    """Waits for a run to end, printing its jobs as they change; those that failed."""
    shown_ = None
    while True:
        st, count, failed = status(repo, run)
        line = ", ".join(f"{n} {k}" for k, n in sorted(count.items()))
        if line != shown_:
            print(f"{time.strftime('%b %d %H:%M')} run {run}: {line}", flush=True)
            shown_ = line
        if st == "completed":
            return failed
        time.sleep(POLL)


def unrun_after(runs: list[str]) -> tuple[list[str], int]:
    """The jobs that ran nothing, and the changes left unrun, over every run so far."""
    jobs = downloaded(runs)
    by_source: dict[str, list[Path]] = {}
    for name, d in jobs.items():
        if not json.loads((d / "job.json").read_text()).get("unreached"):
            by_source.setdefault(source_of(name), []).append(d)
    empty = sorted(s for s, ds in by_source.items() if ran_nothing(ds))
    left = 0
    for s, ds in by_source.items():
        if s not in empty:
            spent = spent_of(ds)
            left += sum(c is None or c == UNSTARTED or c in ALONE and n not in spent
                        for keys in merged(ds).values() for n, c in keys.items())  # fmt: skip
    return empty, left


def unstarted_after(runs: list[str]) -> str:
    """The changes whose test run couldn't start, over every run so far, by baseline job and
    function, and what to do about them; nothing when there are none."""
    jobs = downloaded(runs)
    by_source: dict[str, list[Path]] = {}
    for name, d in jobs.items():
        by_source.setdefault(source_of(name), []).append(d)
    lost = {s: unstarted(merged(ds)) for s, ds in sorted(by_source.items())}
    jobs_again = " ".join(s for s, these in lost.items() if these)
    return said_unstarted(lost, f"{COMMAND} baseline --jobs {jobs_again}")


def said_unstarted(by: dict[str, dict[str, tuple[list[int], int]]], again: str) -> str:
    """Each job's (or area's) changes whose test run couldn't start, by function, and what to
    do, `again` the command that runs them again; nothing when none has any."""
    by = {name: lost for name, lost in by.items() if lost}
    if not by:
        return ""
    whole = {f"{name} {fn}": found for name, lost in by.items() for fn, found in lost.items()}
    out = [f"{unstarted_count(whole)}. By function, of its changes:"]
    for name, lost in by.items():
        out += [f" {name}:", *unstarted_lines(lost)]
    out.append("Each job's log says what pytest refused. Fix the test that can't be started (a "
               f"function with every change unstarted has one), then run them again: {again}")  # fmt: skip
    return "\n".join(out) + "\n"


def load_state(args) -> dict:
    if STATE.exists() and not args.new:
        return json.loads(STATE.read_text())
    return {"repo": args.repo, "ref": args.ref, "runs": [], "left": []}


def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=1) + "\n")


def baseline(args) -> int:
    """The whole loop: the workflow started on `--ref` of `--repo`, waited for, its runs so far
    gathered without recording; a job that ran nothing stops it (`--jobs` runs it again by name
    once its cause is fixed); changes left unrun start a `rest` run over every run so far, round
    after round, until none is left; then every area is recorded. Its runs are kept in the state
    file, so it picks up where it stopped (`--new` starts afresh). It stops too when a round
    leaves as many unrun as the one before, or after `--rounds` rest rounds. A change whose test
    run couldn't start is one left unrun, so a later round runs it again and nothing is recorded
    while one is left; where the loop stops with any, it names each by job and function."""
    state = load_state(args)
    repo, ref = state["repo"], state["ref"]
    if not repo:
        raise Refused("name the repository: --repo owner/name, or config.repo")
    qualified = lambda run: f"{repo}:{run}"  # noqa: E731 - as gather and the rest input take it
    if args.jobs or not state["runs"]:
        inputs = {"areas": " ".join(args.areas), "jobs": " ".join(args.jobs or []),
                  "parallel": str(args.parallel)}  # fmt: skip
        state["runs"].append(qualified(dispatch(repo, ref, inputs)))
        save_state(state)
        print(f"started {state['runs'][-1]}")
    while True:
        last = state["runs"][-1]
        failed = wait(repo, last.rpartition(":")[2])
        if failed:
            print(f"failed in {last}: {' '.join(failed)} (their changes count as unrun)")
        empty, left = unrun_after(state["runs"])
        if empty:
            print(f"ran nothing: {' '.join(empty)}. Find the cause in their logs, fix it, "
                  f"then: {COMMAND} baseline --jobs {' '.join(empty)}")  # fmt: skip
            print(unstarted_after(state["runs"]), end="")
            return 1
        if not left:
            break
        rounds = state["left"]
        if rounds and left >= rounds[-1]:
            print(f"{left} changes still unrun, as many as the round before: stopped")
            print(unstarted_after(state["runs"]), end="")
            return 1
        if len(rounds) >= args.rounds:
            print(f"{left} changes still unrun after {len(rounds)} rounds: stopped")
            print(unstarted_after(state["runs"]), end="")
            return 1
        rounds.append(left)
        inputs = {"rest": " ".join(state["runs"]), "parallel": str(args.parallel)}
        state["runs"].append(qualified(dispatch(repo, ref, inputs)))
        save_state(state)
        print(f"{left} changes unrun: round {len(rounds)} started, {state['runs'][-1]}")
    print("nothing unrun: recording")
    return gather(argparse.Namespace(run=state["runs"], no_record=False))


def current(modules: list[str]) -> list[str]:
    """Each module's content in the checkout, as git names it."""
    files = [str(PROJECT / src_path(m)) for m in modules]
    cmd = [shutil.which("git") or "git", "hash-object", "--", *files]
    out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout  # noqa: S603
    return out.split()


def stale(_args) -> int:
    """The modules changed since their record's run, and those no run has recorded: the
    baseline's first run until an area's settling run, then the settling run."""
    recs = records()
    modules = sorted(project_modules())
    here = dict(zip(modules, current(modules), strict=True))
    changed = 0
    # A settled run changed since was run again by the baseline, not yet settled: that's newer.
    again = {m for r in recs if not r.get("pr") for m in r.get("first_content", {})}
    for r in recs:
        ran = r.get("content", {}) if r.get("pr") else r.get("first_content", {})
        these = [m for m in ran if here.get(m) != ran[m] and not (r.get("pr") and m in again)]
        if these:
            when = f"settled in #{r['pr']}" if r.get("pr") else "its first run"
            print(f"{r['name']}: changed since {when}: {' '.join(these)}")
            changed += len(these)
    recorded_ = {m for r in recs for m in [*r["modules"], *r.get("first_content", {})]}
    new = [m for m in modules if m not in recorded_]
    if new:
        print(f"in no run: {' '.join(new)}")
    if not changed and not new:
        print("every module is as its run mutated it")
    return 0


# ---- one change by hand ------------------------------------------------------------------------


def check(args) -> int:
    """One change against one test file, in the last run's mutants/, the changed code ahead of
    the installed one. The test file is copied in from the checkout first, so a test just
    written can be tried before it is committed."""
    mutants = MUTANTS
    test = test_name(args.test)
    if (PROJECT / test).exists() and PROJECT / test != mutants / test:
        shutil.copy2(PROJECT / test, mutants / test)
    env = {**os.environ, "PYTHONPATH": str(mutants_src()), "MUTANT_UNDER_TEST": args.change}
    env.pop("VIRTUAL_ENV", None)
    python = tree_python()
    flags = ["-q", "-p", "no:randomly", "-p", "no:xdist", "-p", "no:cacheprovider"]
    r = subprocess.run([python, "-m", "pytest", test, *flags], cwd=mutants, env=env)  # noqa: S603
    print("caught" if r.returncode else "not caught: every test passed with the change")
    return 0


# ---- the command line --------------------------------------------------------------------------


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=COMMAND, description=__doc__.split("\n\n")[0])
    p.add_argument("--config", default=str(CONFIG), help="the project's config (TOML)")
    sub = p.add_subparsers(dest="what", required=True)
    under = f"paths under {PROJECT_REL}/{SOURCE_DIR}".rstrip("/")
    r = sub.add_parser("run", help="mutate modules and run the tests that reach them")
    r.add_argument("modules", nargs="+", help=under)
    r.add_argument("--tests", nargs="*", help="test files to add to those importing the modules")
    r.add_argument("--workers", type=int, default=6)
    r.add_argument("--only", nargs="*", help="rerun only these changes (names or globs)")
    r.add_argument("--only-file", help="and those named in this file, one a line")
    r.add_argument("--limit", type=float, default=LIMIT_GB, help="stop past this many GB")
    r.add_argument("--worker-limit", type=float,
                   help="stop a change's worker past this many GB of its own; the change is "
                        "not run, for a later round with fewer workers (by default its share of "
                        "--limit, or worker_gb if more)")  # fmt: skip
    r.add_argument("--map", help="a test map (testmap's map.json): its tests are added")
    r.add_argument("--catchers", nargs="*",
                   help="more catchers to order the tests by: an area's file, or a job's "
                        "catchers.jsonl")  # fmt: skip
    r.add_argument("--stats",
                   help="a stats stage's merged stats (stats-merge's folder): mutmut loads them "
                        "and skips its clean run, when they are of this commit")  # fmt: skip
    s = sub.add_parser("stats", help="one part of a run's stats, every module mutated")
    s.add_argument("--part", required=True, help="k/n: the k-th of n parts")
    s.add_argument("--out", required=True, help="where part-<k>.json and its meta are kept")
    s.add_argument("--workers", type=int, default=os.cpu_count() or 4,
                   help="processes making the changes")  # fmt: skip
    s.add_argument("--limit", type=float, default=LIMIT_GB, help="stop past this many GB")
    s.add_argument("--worker-limit", type=float, help=argparse.SUPPRESS)
    sm = sub.add_parser("stats-merge", help="the stats parts as one, for the jobs")
    sm.add_argument("dir", help="the parts' folder (stats --out)")
    sm.add_argument("--out", required=True, help="where the merged stats and stats.json go")
    pf = sub.add_parser("preflight", help="collect every test file a job may use in mutants/")
    pf.add_argument("modules", nargs="*", help="with these modules' changes made (none by default)")
    sub.add_parser("summary", help="the last run's outcomes and survivors")
    c = sub.add_parser("check", help="one change against one test file")
    c.add_argument("change")
    c.add_argument("test")
    k = sub.add_parser("record", help="keep the last run in the records")
    k.add_argument("name", help="the run's name, such as taxes or routes-trades")
    k.add_argument("--first", action="store_true", help="the area's first run")
    k.add_argument("--pr", type=int, help="the pull request the run is settled in")
    k.add_argument("--found", nargs="*", help="issues of the bugs its survivors showed: '#412'")
    k.add_argument("--equivalent", type=int, help="survivors left as equivalents")
    k.add_argument("--from", dest="from_", nargs="*", help="directories `export` wrote")
    sub.add_parser("testrun", help="the fast tests under coverage, a context per test file")
    sub.add_parser("testmap", help="each module's reaching test files, from testrun's parts")
    pl = sub.add_parser("plan", help="the baseline's jobs, as JSON")
    pl.add_argument("--areas", nargs="*", default=AREA_GLOBS, help="area globs")
    pl.add_argument("--size", type=int, default=SIZE, help="code lines per job")
    pl.add_argument("--all", action="store_true", help="also modules whose run is current")
    pl.add_argument("--modules", nargs="*", help="only these modules (a trial)")
    pl.add_argument("--jobs", nargs="*", help="only these jobs, by name, run again")
    pl.add_argument("--parallel", type=int,
                    help="the jobs the run may run at once: a job of more changes than its "
                         "share is split")  # fmt: skip
    pl.add_argument("--least", type=int, default=LEAST_PER_JOB,
                    help="the fewest changes a job is split into")  # fmt: skip
    pl.add_argument(
        "--rest",
        nargs="*",
        help="instead, the changes these runs left unrun (as gather takes them)",
    )
    pl.add_argument("--changed",
                    help="instead, the changes on the lines written since this commit (a fix's "
                         "run)")  # fmt: skip
    pl.add_argument("--rest-dir", default=str(SCRATCH / "rest"),
                    help="where each such job's changes are written")  # fmt: skip
    e = sub.add_parser("export", help="the last run's outcomes, kept in a directory")
    e.add_argument("dir")
    e.add_argument("--name", required=True)
    e.add_argument("--area", required=True)
    e.add_argument("--modules", required=True)
    g = sub.add_parser("gather", help="a CI baseline run's artifacts, recorded by area")
    g.add_argument("run", nargs="+",
                   help="the workflow's run ids, the earliest first (owner/repo:id for a "
                        "fork's)")  # fmt: skip
    g.add_argument("--no-record", action="store_true", help="survivors and catchers only")
    b = sub.add_parser("baseline", help="the CI baseline's runs, round after round, recorded")
    b.add_argument("--repo", default=REPO, help="where the workflow runs")
    b.add_argument("--ref", default="main", help="the branch it runs")
    b.add_argument("--areas", nargs="*", default=AREA_GLOBS, help="area globs")
    b.add_argument("--jobs", nargs="*", help="run these jobs again by name, then go on")
    b.add_argument("--parallel", type=int, default=PARALLEL, help="jobs at once")
    b.add_argument("--rounds", type=int, default=5, help="rest rounds at most")
    b.add_argument("--new", action="store_true", help="start afresh, not where it stopped")
    sub.add_parser("stale", help="modules changed since their record's run")
    return p


COMMANDS = {"run": run, "preflight": preflight, "summary": summary, "check": check,
            "stats": stats, "stats-merge": stats_merge,
            "record": record, "testrun": testrun, "testmap": testmap, "plan": plan,
            "export": export, "gather": gather, "baseline": baseline, "stale": stale}  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    """The config named by --config (or the one already set up), then the command."""
    argv = sys.argv[1:] if argv is None else argv
    first = argparse.ArgumentParser(add_help=False)
    first.add_argument("--config")
    known, _ = first.parse_known_args(argv)
    try:
        if known.config:
            setup(known.config)
        elif not CONFIG.is_absolute():  # nothing set up yet: the default, here
            setup(CONFIG)
        args = parser().parse_args(argv)
        return COMMANDS[args.what](args)
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
