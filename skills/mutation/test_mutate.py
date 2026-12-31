"""Tests for mutate.py, against a tiny project in a throwaway git repository (`proj`): its config,
src/pkg/, its tests, and stand-ins for mutmut, the tree's Python, its install, gh and git where a
test needs them; and a flat project beside it (`flat`). Nothing reaches GitHub. Needs pytest; the
test map's test, coverage.

    python -m pytest skills/mutation/test_mutate.py
"""

import argparse
import json
import os
import subprocess
import sys
import threading
import tomllib

import mutate
import pytest

# The real ones, before _one_commit's stand-ins.
HEAD_OF, BLOB_AT, REMADE = mutate.head_of, mutate.blob_at, mutate.remade

CONFIG = """\
command = "tools/mutate"
project = "app"
package = "pkg"
scratch = ".dev"
records = "records"
repo = "someone/proj"
slow = "_slow$"
exclude = ["pkg/dev/*"]
install = [["fake-install"]]

[areas]
default = "core"
"""

MONEY = """import functools


class Span:
    def holds(self, x):
        return x


@functools.cache
def total(xs):
    return sum(xs)


def again(xs):
    return sum(xs)
"""

TEST_MONEY = "from pkg.money import total\n\n\ndef test_total():\n    assert total((1, 2)) == 3\n"


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True)


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def tool(path, source):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!{sys.executable}\n{source}")
    path.chmod(0o755)


@pytest.fixture(autouse=True)
def proj(tmp_path, monkeypatch):
    """A project in a git repository of its own, committed, its config set up; git kept from the
    user's own config, and the run made outside CI."""
    root = tmp_path / "repo"
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "Tester")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "tester@example.invalid")
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("MUTANT_UNDER_TEST", raising=False)
    write(root / "mutation.toml", CONFIG)
    write(root / ".gitignore", ".dev/\n")
    write(root / "app" / "pyproject.toml", '[project]\nname = "x"\n')
    write(root / "app" / "src" / "pkg" / "__init__.py", "")
    write(root / "app" / "src" / "pkg" / "money.py", MONEY)
    write(root / "app" / "src" / "pkg" / "ledger" / "post.py", "def post(x):\n    return x\n")
    write(root / "app" / "src" / "pkg" / "dev" / "tool.py", "def tool():\n    return 1\n")
    write(root / "app" / "tests" / "test_money.py", TEST_MONEY)
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    # The tests import the project's code on the tree as an installed project would.
    monkeypatch.setenv("PYTHONPATH", str(root / "app" / "src"))
    mutate.setup(root / "mutation.toml")
    BLOB_AT.cache_clear()
    mutate.source.cache_clear()
    return root


@pytest.fixture(autouse=True)
def _one_commit(monkeypatch):
    """The runs gathered here all ran one commit, where each module reads the same."""
    monkeypatch.setattr(mutate, "head_of", lambda repo, run: f"commit-{run}")
    monkeypatch.setattr(mutate, "blob_at", lambda repo, commit, rel: f"blob-{rel}")
    monkeypatch.setattr(mutate, "remade", lambda missing, content: {})  # no tree made here


def commit(root, message="more"):
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)


def meta(src, rel, codes):
    path = src / f"{rel}.meta"
    path.parent.mkdir(parents=True, exist_ok=True)
    keys = {f"{rel.replace('/', '.')}.x_f__mutmut_{i}": c for i, c in enumerate(codes, 1)}
    path.write_text(json.dumps({"exit_code_by_key": keys}))


def args(**kw):
    return argparse.Namespace(**{"pr": None, "found": None, "equivalent": None, **kw})


# ---- the config --------------------------------------------------------------------------------


def test_the_config_sets_where_everything_is(proj):
    assert mutate.PROJECT == proj / "app" and mutate.PACKAGE == "pkg"
    assert mutate.WORK == proj / ".dev" / "mutate"
    assert mutate.TREE == mutate.WORK / "tree" and mutate.RUN_DIR == mutate.TREE / "app"
    assert mutate.MUTANTS == mutate.RUN_DIR / "mutants"
    assert mutate.RECORDS == proj / "records" and mutate.REPO == "someone/proj"
    assert mutate.INSTALL == [["fake-install"]] and mutate.COMMAND == "tools/mutate"


def test_on_ci_a_run_works_in_the_checkout_itself(proj, monkeypatch):
    monkeypatch.setenv("CI", "true")
    mutate.setup(proj / "mutation.toml")
    assert mutate.IN_PLACE and mutate.TREE == proj and mutate.RUN_DIR == proj / "app"
    monkeypatch.setenv("CI", "")
    mutate.setup(proj / "mutation.toml")
    assert not mutate.IN_PLACE


@pytest.mark.parametrize(
    ("extra", "said"),
    [
        ("nope = 1\n", "config.nope: not a known field"),
        ('limit_gb = "a lot"\n', "config.limit_gb: must be number"),
        ('repo = "no-slash"\n', "config.repo:"),
        ("install = [[]]\n", "config.install[0]: needs at least 1 items"),
        ('[unfit]\n"tests/test_x.py" = ""\n', "config.unfit.tests/test_x.py: must not be empty"),
    ],
)
def test_a_config_that_doesnt_match_the_schema_is_refused_naming_the_field(
    proj, extra, said, capsys
):
    base = CONFIG.replace('repo = "someone/proj"\n', "").replace(
        'install = [["fake-install"]]\n', ""
    )
    text = base + extra if extra.startswith("[") else extra + base
    write(proj / "bad.toml", text)
    assert mutate.main(["--config", str(proj / "bad.toml"), "summary"]) == 2
    assert said in capsys.readouterr().err


def test_a_project_at_or_above_the_root_is_refused(proj):
    for where in (".", "../elsewhere", "/abs"):
        write(proj / "bad.toml", CONFIG.replace('project = "app"', f'project = "{where}"'))
        with pytest.raises(mutate.Refused, match=r"config\.project"):
            mutate.setup(proj / "bad.toml")


# ---- outcomes and records ----------------------------------------------------------------------


def test_outcomes_are_counted_by_file_and_the_odd_ones_count_as_not_run(tmp_path):
    # killed (1), survived (0), no tests (33), timeout (36), not run (None), suspicious (99),
    # crashed (set aside by the run), capped (not run, for a later round)
    meta(tmp_path, "pkg/taxes/dates.py", [1, 1, 0, 33, 36, None, 99, mutate.CRASHED, mutate.CAPPED])
    meta(tmp_path, "pkg/money.py", [3])
    by_file, _, survivors = mutate.outcomes(tmp_path)
    assert survivors == ["pkg.taxes.dates.py.x_f__mutmut_3"]
    c = mutate.counts(by_file)
    assert {k: c[k] for k in mutate.COUNTED} == {
        "killed": 3, "timeout": 1, "survived": 1, "no tests": 1, "crashed": 1, "not run": 3,
    }  # fmt: skip
    assert c["files"]["pkg/money.py"] == {
        "killed": 1, "timeout": 0, "survived": 0, "no tests": 0, "crashed": 0, "not run": 0,
    }  # fmt: skip


def test_a_change_whose_test_run_couldnt_start_is_not_run_and_a_timeouts_own_codes_are_timeouts(
    tmp_path,
):
    """mutmut's 255 is its worker's pytest run raising before any test's result (agents#53): not
    run, never a timeout, which counts as caught. Its timeouts keep their own codes."""
    meta(tmp_path, "pkg/money.py", [255, 36, 24, -24, 152, 1])
    assert mutate.UNSTARTED == 255
    by_file, _, _ = mutate.outcomes(tmp_path)
    c = mutate.counts(by_file)
    assert {k: c[k] for k in mutate.COUNTED} == {
        "killed": 1, "timeout": 4, "survived": 0, "no tests": 0, "crashed": 0, "not run": 1,
    }  # fmt: skip
    # named by its function, with which of its changes
    assert mutate.unstarted(mutate.codes(tmp_path)) == {"pkg.money.py.x_f": ([1], 6)}
    meta(tmp_path, "pkg/money.py", [255, 255, 255, 1, 255, 0, 255])
    meta(tmp_path, "pkg/ledger/post.py", [255, 255])
    lost = mutate.unstarted(mutate.codes(tmp_path))
    assert mutate.unstarted_lines(lost) == [
        "      5 of     7  pkg.money.py.x_f: changes 1-3, 5, 7",
        "      2 of     2  pkg.ledger.post.py.x_f: every change",
    ]
    assert mutate.unstarted_count(lost).startswith("7 changes' test runs couldn't start (mutmut")


def test_a_record_keeps_the_first_run_then_the_settling_one_with_each_files_content(tmp_path):
    meta(tmp_path, "pkg/money.py", [1, 0, 0])
    first, _, _ = mutate.outcomes(tmp_path)
    record = mutate.recorded({"name": "money"}, first, True, args())
    assert record["modules"] == ["pkg/money.py"]
    assert record["first"]["survived"] == 2 and "last" not in record
    meta(tmp_path, "pkg/money.py", [1, 1, 1])
    last, _, _ = mutate.outcomes(tmp_path)
    done = mutate.recorded(
        record, last, False, args(pr=40, found=["#97", "CR3-460", "#212", "CR3-452"], equivalent=0)
    )
    assert done["first"]["survived"] == 2 and done["last"]["killed"] == 3
    # A review's ids first, then issues, each by number.
    assert (done["pr"], done["equivalent"]) == (40, 0)
    assert done["found"] == ["CR3-452", "CR3-460", "#97", "#212"]
    # The content as git names it: no run's tree here, so the checkout's file.
    file = mutate.PROJECT / "src" / "pkg" / "money.py"
    named = subprocess.run(["git", "hash-object", str(file)], capture_output=True, text=True)
    assert done["content"] == {"pkg/money.py": named.stdout.strip()}


def test_a_record_names_each_modules_content_as_the_runs_tree_held_it(proj, tmp_path):
    """The run tested HEAD in its tree: a module changed in the checkout since is recorded as it
    ran."""
    tree = mutate.RUN_DIR / "src" / "pkg" / "money.py"
    write(tree, MONEY)
    write(mutate.PROJECT / "src" / "pkg" / "money.py", MONEY + "\n# changed since\n")
    meta(tmp_path, "pkg/money.py", [1])
    by_file, _, _ = mutate.outcomes(tmp_path)
    record = mutate.recorded({"name": "money"}, by_file, True, args())
    assert record["first_content"] == {"pkg/money.py": mutate.blob(tree)}


def test_a_settling_run_names_a_module_its_first_run_skipped(tmp_path):
    """A module the area's first run left out (current then, changed since) that its settling
    run mutates is one of the area's modules, with its content."""
    meta(tmp_path / "a", "pkg/money.py", [1, 0])
    first, _, _ = mutate.outcomes(tmp_path / "a")
    record = mutate.recorded({"name": "money"}, first, True, args())
    meta(tmp_path / "b", "pkg/money.py", [1, 1])
    meta(tmp_path / "b", "pkg/ledger/post.py", [1])
    last, _, _ = mutate.outcomes(tmp_path / "b")
    done = mutate.recorded(record, last, False, args(pr=40))
    assert done["modules"] == ["pkg/ledger/post.py", "pkg/money.py"]
    assert sorted(done["content"]) == done["modules"]
    assert sorted(done["first"]["files"]) == ["pkg/money.py"]


def test_record_reads_runs_export_kept(proj, tmp_path):
    for name, codes in [("a", [1, 0]), ("b", [1])]:
        meta(tmp_path / name / "src", f"pkg/{name}.py", codes)
    a = args(name="x", first=True, from_=[str(tmp_path / "a"), str(tmp_path / "b")])
    assert mutate.record(a) == 0
    got = json.loads((proj / "records" / "x.json").read_text())
    assert got["modules"] == ["pkg/a.py", "pkg/b.py"] and got["first"]["killed"] == 2


def test_record_refuses_no_run_a_settling_without_its_pull_request_or_first_run(capsys):
    assert mutate.main(["record", "core", "--first"]) == 1
    meta(mutate.MUTANTS / "src", "pkg/money.py", [1, 0])
    assert mutate.main(["record", "core"]) == 1
    assert mutate.main(["record", "core", "--pr", "5"]) == 1
    out = capsys.readouterr().out
    assert "no run yet" in out and "--pr N" in out and "no first run" in out


# ---- the plan ----------------------------------------------------------------------------------


def test_modules_are_packed_by_size_the_largest_first_and_a_large_one_alone():
    jobs = mutate.pack({"a.py": 700, "b.py": 400, "c.py": 300, "d.py": 1200, "e.py": 50}, 1000)
    assert jobs == [["d.py"], ["a.py", "c.py"], ["b.py", "e.py"]]


def test_the_modules_are_the_packages_with_code_but_none_excluded():
    assert mutate.project_modules() == {"pkg/ledger/post.py": 2, "pkg/money.py": 9}


def test_an_area_is_the_config_functions_or_the_modules_first_folder(monkeypatch):
    assert mutate.area_of("pkg/ledger/post.py") == "ledger"
    assert mutate.area_of("pkg/money.py") == "core"
    write(mutate.ROOT / "hooks" / "proj_areas.py",
          "def area_of(rel):\n    return 'server/x' if 'ledger' in rel else None\n")  # fmt: skip
    monkeypatch.syspath_prepend(str(mutate.ROOT / "hooks"))
    monkeypatch.setattr(mutate, "AREA_HOOK", "proj_areas:area_of")
    mutate._area_function.cache_clear()
    assert mutate.area_of("pkg/ledger/post.py") == "server/x"
    assert mutate.area_of("pkg/money.py") == "core"
    mutate._area_function.cache_clear()


def test_the_plan_groups_by_area_skips_current_modules_and_keeps_to_the_globs(monkeypatch):
    areas = {"pkg/ledger/post.py": "server/ledger", "pkg/ui/transactions.py": "server/ledger",
             "pkg/ledger/lots.py": "server/ledger", "pkg/money.py": "server/core",
             "pkg/loans/__init__.py": "server/loans"}  # fmt: skip
    monkeypatch.setattr(mutate, "area_of", areas.get)
    monkeypatch.setattr(mutate, "AREA_PREFIX", "server/")
    modules = {"pkg/ledger/post.py": 600, "pkg/ui/transactions.py": 600, "pkg/ledger/lots.py": 300,
               "pkg/money.py": 100, "pkg/loans/__init__.py": 500}  # fmt: skip
    jobs = mutate.plan_jobs(modules, ["server/ledger", "server/core"], 1000, {"pkg/ledger/lots.py"})
    assert [(j["name"], j["area"], j["lines"], j["modules"]) for j in jobs] == [
        ("core-1", "server/core", 100, "pkg/money.py"),
        ("ledger-1", "server/ledger", 600, "pkg/ledger/post.py"),
        ("ledger-2", "server/ledger", 600, "pkg/ui/transactions.py"),
    ]


def test_the_current_modules_are_those_whose_settled_run_matches_head(proj):
    money = git(proj, "rev-parse", "HEAD:app/src/pkg/money.py").stdout.strip()
    write(proj / "records" / "core.json", json.dumps(
        {"name": "core", "pr": 3, "modules": ["pkg/money.py", "pkg/ledger/post.py"],
         "content": {"pkg/money.py": money, "pkg/ledger/post.py": "old"}}))  # fmt: skip
    write(proj / "records" / "baseline-x.json", json.dumps(
        {"name": "baseline-x", "modules": ["pkg/ledger/post.py"]}))  # fmt: skip
    assert mutate.current_modules() == {"pkg/money.py"}


def test_a_module_takes_the_tests_the_map_says_reach_it(proj):
    """No test file imports ledger/post.py; the map names those that reach it another way."""
    write(proj / "app" / "tests" / "test_api.py", "def test_api():\n    pass\n")
    write(proj / "app" / "tests" / "test_world_slow.py", "def test_world():\n    pass\n")
    testmap = {"pkg/ledger/post.py": ["tests/test_api.py", "tests/test_world_slow.py"]}
    assert mutate.tests_for(["pkg/ledger/post.py"], []) == []
    assert mutate.tests_for(["pkg/ledger/post.py"], [], testmap) == ["tests/test_api.py"]
    assert mutate.mapped(["pkg/ledger/"], testmap) == set(testmap["pkg/ledger/post.py"])
    assert mutate.tests_for(["pkg/money.py"], []) == ["tests/test_money.py"]
    # And the test files named are added to those importing the module.
    assert mutate.tests_for(["pkg/money.py"], ["tests/test_waits.py", "test_waits.py"]) == [
        "tests/test_money.py", "tests/test_waits.py",
    ]  # fmt: skip


def test_the_unfit_files_are_never_a_runs_tests_and_its_single_tests_are_deselected(monkeypatch):
    monkeypatch.setattr(mutate, "UNFIT", {"tests/test_money.py": "reads its own source",
                                          "tests/test_x.py::test_y": "asks git"})  # fmt: skip
    assert mutate.fast_tests() == []
    assert mutate.unfit_ids() == ["tests/test_x.py::test_y"]
    assert mutate.pytest_args(mutate.unfit_ids())[-2:] == ["--deselect", "tests/test_x.py::test_y"]


def test_the_map_names_each_modules_test_files_from_the_contexts():
    coverage = pytest.importorskip("coverage")
    module = str(mutate.PROJECT / "src" / "pkg" / "money.py")
    mutate.TESTMAP.mkdir(parents=True)
    for part, ctx in enumerate(["tests/test_ids_money.py", "tests/test_ledger.py"]):
        data = coverage.CoverageData(basename=str(mutate.TESTMAP / ".coverage"), suffix=f"p{part}")
        data.set_context(ctx)
        data.add_lines({module: [1, 2]})
        data.set_context("")  # what ran outside a test: not a test file
        data.add_lines({module: [3]})
        data.write()
    assert mutate.testmap(None) == 0
    got = json.loads((mutate.TESTMAP / "map.json").read_text())
    assert got == {"pkg/money.py": ["tests/test_ids_money.py", "tests/test_ledger.py"]}


def test_the_test_runs_part_runs_the_fast_tests_with_each_files_context(
    tmp_path, monkeypatch, capsys
):
    log = tmp_path / "log"
    tool(tmp_path / "python", "import os, sys\nopen(os.environ['FAKE_LOG'], 'a').write("
         "' '.join(sys.argv[1:]) + ' ' + os.environ['COVERAGE_FILE'] + ' '"
         " + os.environ['PYTHONPATH'])\nsys.exit(3)\n")  # fmt: skip
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setattr(mutate.sys, "executable", str(tmp_path / "python"))
    monkeypatch.setattr(mutate, "TESTRUN_ARGS", ["-n", "auto"])
    assert mutate.main(["testrun"]) == 0
    assert "tests exited 3" in capsys.readouterr().out, "a failing test still maps"
    ran = log.read_text()
    assert ran.startswith("-m coverage run -m pytest -q -n auto -p mutation_testmap tests/")
    assert f"{mutate.TESTMAP / '.coverage'} {mutate.PLUGINS}" in ran


# ---- gathering CI runs -------------------------------------------------------------------------


def _job(run, name, area, rel, codes, estimates=None, memory=None):
    d = mutate.SCRATCH / "mutate-ci" / run / f"mutation-{name}"
    meta(d / "src", rel, codes)
    if estimates is not None:
        path = d / "src" / f"{rel}.meta"
        data = json.loads(path.read_text())
        data["estimated_durations_by_key"] = estimates
        path.write_text(json.dumps(data))
    job = {"name": name, "area": area, "modules": rel}
    (d / "job.json").write_text(json.dumps({**job, "memory": memory} if memory else job))
    return d


def _seen(workers=4, given=0, worker_peak=1.0, stopped=False):
    """A job's record of its workers and their memory, as `keep_memory` writes it: `given` 0 for
    a job given every change of its modules."""
    return {"workers": workers, "worker_gb": 3.0, "limit_gb": 12.0, "given": given,
            "peak_gb": worker_peak * workers, "worker_peak_gb": worker_peak,
            "stopped": stopped}  # fmt: skip


def test_gather_records_each_areas_first_run_from_its_jobs_and_keeps_its_survivors(proj):
    for name, rel, codes in [("ledger-1", "pkg/ledger/post.py", [1, 0]),
                             ("ledger-2", "pkg/ui/transactions.py", [1, 1, 33]),
                             ("core-1", "pkg/money.py", [0])]:  # fmt: skip
        area = "core" if name.startswith("core") else "ledger"
        d = _job("123", name, area, rel, codes)
        (d / "survivors.txt").write_text(f"# {name}\n")
    assert mutate.gather(argparse.Namespace(run=["123"], no_record=False)) == 0
    ledger = json.loads((proj / "records" / "baseline-ledger.json").read_text())
    assert ledger["modules"] == ["pkg/ledger/post.py", "pkg/ui/transactions.py"]
    first = ledger["first"]
    assert (first["killed"], first["survived"], first["no tests"]) == (3, 1, 1)
    assert "pr" not in ledger  # a first run, settled by the area's sweep
    assert json.loads((proj / "records" / "survivors" / "ledger.json").read_text()) == [
        {"name": "pkg.ledger.post.py.x_f__mutmut_2", "module": "pkg/ledger/post.py",
         "function": "f", "line": None, "removed": [], "added": []},
    ]  # fmt: skip
    assert (proj / "records" / "baseline-core.json").exists()


def test_gather_takes_a_later_runs_job_over_the_earlier_and_records_no_area_that_ran_nothing(
    proj,
):
    # Run 1: auth-1 stopped before its first change, keys-1 too; ledger-1 ran.
    _job("1", "auth-1", "auth", "pkg/auth/users.py", [None, None])
    _job("1", "keys-1", "keys", "pkg/keys/files.py", [None])
    _job("1", "ledger-1", "ledger", "pkg/ledger/post.py", [1, 0])
    # Run 2: auth-1 again, run; from a fork, by owner/repo:id. Both already downloaded.
    _job("2", "auth-1", "auth", "pkg/auth/users.py", [1, 1])
    assert mutate.gather(argparse.Namespace(run=["1", "someone/fork:2"], no_record=False)) == 1
    auth = json.loads((proj / "records" / "baseline-auth.json").read_text())
    assert (auth["first"]["killed"], auth["first"]["not run"]) == (2, 0)
    assert (proj / "records" / "baseline-ledger.json").exists()
    assert not (proj / "records" / "baseline-keys.json").exists()


def test_gather_takes_each_changes_outcome_from_whichever_job_finished_it(proj):
    users = "pkg/auth/users.py"
    _job("1", "auth-1", "auth", users, [1, None, None, None])
    _job("2", "auth-1.r1-1", "auth", users, [None, 0, 1, None])
    # keys-1 ran nothing, then a job finishing its changes ran one: its area is recorded.
    _job("1", "keys-1", "keys", "pkg/keys/files.py", [None, None])
    _job("2", "keys-1.r1-1", "keys", "pkg/keys/files.py", [None, 1])
    assert mutate.gather(argparse.Namespace(run=["1", "2"], no_record=False)) == 0
    first = json.loads((proj / "records" / "baseline-auth.json").read_text())["first"]
    assert (first["killed"], first["survived"], first["not run"]) == (2, 1, 1)
    assert sum(first[k] for k in mutate.COUNTED) == 4  # each change once, not once a job
    assert (proj / "records" / "baseline-keys.json").exists()


def test_gather_keeps_each_modules_content_as_its_runs_ran_it_and_refuses_code_that_differs(
    proj, monkeypatch, capsys
):
    users, roles = "pkg/auth/users.py", "pkg/auth/roles.py"
    d = _job("1", "auth-1", "auth", users, [1, None])
    # roles.py has nothing mutmut changes: its content is kept all the same.
    (d / "job.json").write_text(json.dumps(
        {"name": "auth-1", "area": "auth", "modules": f"{users} {roles}"}))  # fmt: skip
    _job("2", "auth-1.r1-1", "auth", users, [None, 0])
    assert mutate.gather(argparse.Namespace(run=["1", "2"], no_record=False)) == 0
    got = json.loads((proj / "records" / "baseline-auth.json").read_text())
    assert got["first_content"] == {roles: f"blob-{roles}", users: f"blob-{users}"}
    ran = json.loads((mutate.SCRATCH / "mutate-ci" / "2" / "run.json").read_text())
    assert ran["commit"] == "commit-2" and ran["repo"] == "someone/proj"
    # Run 2 saw another users.py: the outcomes don't add up, so the area isn't recorded.
    (proj / "records" / "baseline-auth.json").unlink()
    monkeypatch.setattr(mutate, "blob_at", lambda repo, commit, rel: f"{commit}-{rel}")
    assert mutate.gather(argparse.Namespace(run=["1", "2"], no_record=False)) == 1
    assert f"(run them again on one commit): {users}" in capsys.readouterr().out
    assert not (proj / "records" / "baseline-auth.json").exists()


# A job's dropped.txt, as a run writes it; an older run's names the unfit list the old way.
DROPPED_TXT = (
    "dropped tests/test_beside.py: it fails to collect in mutants/ and collects on the tree\n"
    "    FileNotFoundError: beside.txt\n"
    '  suggested for the unfit list (mutation.toml): "tests/test_beside.py" = "reads a path"\n'
    "  or made in the run's tree by mutation.toml's install commands\n"
    "dropped tests/test_src.py::test_reads[a b]: it fails in mutants/ and passes on the tree\n"
    "    AssertionError: mutmut\n"
    '  suggested for the unfit list (mutation.toml): "tests/test_src.py::test_reads[a b]" = '
    '"reads source"\n'
)
OLD_DROPPED_TXT = (
    "dropped tests/test_dev_sh.py: it fails to collect in the copy and collects on the tree\n"
    "    FileNotFoundError: web/pins\n"
    '  suggested for mutate.UNFIT: "tests/test_dev_sh.py": '
    '"reads a path the copy doesn\'t lay out"\n'
)


def test_gather_records_each_areas_dropped_tests_with_the_job_and_run_that_dropped_them(proj):
    """A committed record's drops must be settled (SKILL.md, *Tests a run can't use*), so each
    area's record names them: the test, its kind, the job and its run."""
    d = _job("1", "core-1", "core", "pkg/money.py", [1, 0])
    (d / "dropped.txt").write_text(DROPPED_TXT)
    old = _job("2", "core-1.r1-1", "core", "pkg/money.py", [None, 1])
    (old / "dropped.txt").write_text(OLD_DROPPED_TXT)
    _job("1", "ledger-1", "ledger", "pkg/ledger/post.py", [1])
    assert mutate.gather(argparse.Namespace(run=["1", "someone/fork:2"], no_record=False)) == 0
    core = json.loads((proj / "records" / "baseline-core.json").read_text())
    assert core["dropped"] == [
        {"test": "tests/test_beside.py", "kind": "reads a path", "job": "core-1", "run": "1"},
        {"test": "tests/test_dev_sh.py", "kind": "reads a path the copy doesn't lay out",
         "job": "core-1.r1-1", "run": "2"},
        {"test": "tests/test_src.py::test_reads[a b]", "kind": "reads source", "job": "core-1",
         "run": "1"},
    ]  # fmt: skip
    ledger = json.loads((proj / "records" / "baseline-ledger.json").read_text())
    assert ledger["dropped"] == []
    assert mutate.records_with_drops() == ["baseline-core"]


def test_a_local_record_names_the_local_runs_drops_and_a_settling_run_its_own(proj, tmp_path):
    meta(mutate.MUTANTS / "src", "pkg/money.py", [1, 0])
    mutate.WORK.mkdir(parents=True, exist_ok=True)
    mutate.DROPPED.write_text(OLD_DROPPED_TXT)
    assert mutate.record(args(name="core", first=True, from_=None)) == 0
    got = json.loads((proj / "records" / "core.json").read_text())
    assert got["dropped"] == [{"test": "tests/test_dev_sh.py",
                               "kind": "reads a path the copy doesn't lay out", "job": None,
                               "run": "local"}]  # fmt: skip
    mutate.DROPPED.unlink()  # the settling run dropped nothing
    assert mutate.record(args(name="core", first=False, pr=7, from_=None)) == 0
    assert json.loads((proj / "records" / "core.json").read_text())["dropped"] == []
    # From runs `export` kept: each job's own.
    d = tmp_path / "kept"
    meta(d / "src", "pkg/money.py", [1])
    (d / "job.json").write_text(json.dumps({"name": "core-2", "area": "core", "modules": "x"}))
    (d / "dropped.txt").write_text(OLD_DROPPED_TXT)
    assert mutate.record(args(name="other", first=True, from_=[str(d)])) == 0
    got = json.loads((proj / "records" / "other.json").read_text())
    assert [(e["test"], e["job"], e["run"]) for e in got["dropped"]] == [
        ("tests/test_dev_sh.py", "core-2", None)
    ]


def test_records_with_drops_read_a_missing_field_as_none_dropped(proj):
    write(proj / "records" / "old.json", json.dumps({"name": "old", "modules": []}))
    write(proj / "records" / "empty.json", json.dumps({"name": "empty", "modules": [],
                                                       "dropped": []}))  # fmt: skip
    assert mutate.records_with_drops() == []
    write(proj / "records" / "x.json", json.dumps(
        {"name": "x", "modules": [], "dropped": [{"test": "tests/test_a.py"}]}))  # fmt: skip
    assert mutate.records_with_drops() == ["x"]


SHOWN = """# pkg.money.x_f__mutmut_2: survived
--- src/pkg/money.py
+++ src/pkg/money.py
@@ -1,4 +1,4 @@
 def total(xs):
-    return sum(xs)
+    return None
"""


def test_a_changes_diff_reads_without_its_headers_and_its_function_from_its_name():
    assert mutate.hunk(SHOWN) == [" def total(xs):", "-    return sum(xs)", "+    return None"]
    assert mutate.hunk("") == []
    assert mutate.function_of("pkg.ui.profile.x__show__mutmut_8") == "_show"
    assert mutate.function_of("pkg.budgets.xǁSpanǁholds__mutmut_7") == "Span.holds"


def test_a_changes_line_is_where_its_lines_are_found_once_in_its_function():
    # The unchanged line above tells the two `return sum(xs)` apart; a decorator counts in.
    assert mutate.line_of(MONEY, "total", [" def total(xs):", "-    return sum(xs)"]) == 11
    assert mutate.line_of(MONEY, "again", ["-    return sum(xs)", "+    return None"]) == 15
    # A method's code, as mutmut prints it, dedented.
    assert mutate.line_of(MONEY, "Span.holds", [" def holds(self, x):", "-    return x"]) == 6
    assert mutate.line_of(MONEY, "total", ["-    return max(xs)"]) is None  # not there
    assert mutate.line_of(MONEY, "gone", ["-    return sum(xs)"]) is None
    twice = MONEY + "\n\ndef both(xs):\n    return 1\n    return 1\n"
    assert mutate.line_of(twice, "both", ["-    return 1", "+    return 2"]) is None


def test_gather_keeps_each_survivor_with_its_line_and_diff_and_makes_the_missing_ones(
    proj, monkeypatch
):
    monkeypatch.setattr(mutate, "source", lambda content: MONEY)
    money = "pkg/money.py"
    d = _job("1", "core-1", "core", money, [1, 0, 0])
    # The job's summary kept change 2's diff; change 3's job stopped before it.
    (d / "survivors.txt").write_text(
        "# pkg.money.py.x_f__mutmut_2\n def total(xs):\n-    return sum(xs)\n"
        "+    return None\n# pkg.money.py.x_f__mutmut_3\n"
    )
    asked = []

    def remade(missing, content):
        asked.append(missing)
        return {"pkg.money.py.x_f__mutmut_3": ["-    return sum(xs)", "+    return 0"]}

    monkeypatch.setattr(mutate, "remade", remade)
    assert mutate.gather(argparse.Namespace(run=["1"], no_record=False)) == 0
    assert asked == [{"pkg.money.py.x_f__mutmut_3": money}]
    got = json.loads((proj / "records" / "survivors" / "core.json").read_text())
    # `f` isn't in MONEY: the line is found in a named function only.
    assert [(e["name"][-1], e["line"], e["removed"], e["added"]) for e in got] == [
        ("2", None, ["    return sum(xs)"], ["    return None"]),
        ("3", None, ["    return sum(xs)"], ["    return 0"]),
    ]


def test_the_missing_diffs_are_made_again_only_where_heads_code_is_what_the_runs_mutated(
    proj, monkeypatch
):
    a, b = "pkg/money.py", "pkg/ledger/post.py"
    monkeypatch.setattr(mutate, "remade", REMADE)  # the real one, its tree's steps stubbed
    same = git(proj, "rev-parse", f"HEAD:app/src/{a}").stdout.strip()
    calls = []
    monkeypatch.setattr(mutate, "make_tree", lambda: calls.append("tree"))
    monkeypatch.setattr(mutate, "configure", lambda ms, tests: calls.append(("only", ms)))
    monkeypatch.setattr(mutate, "shown", lambda names, generate: calls.append(
        (names, generate)) or {n: SHOWN for n in names})  # fmt: skip
    got = mutate.remade({"m.x_f__mutmut_2": a, "d.x_g__mutmut_1": b}, {a: same, b: "old"})
    assert got == {"m.x_f__mutmut_2": mutate.hunk(SHOWN)}
    assert calls == ["tree", ("only", [a]), ({"m.x_f__mutmut_2": f"src/{a}"}, True)]
    assert mutate.remade({"d.x_g__mutmut_1": b}, {b: "old"}) == {}  # nothing the same: no tree


def test_a_runs_commit_and_artifacts_come_from_gh_and_a_files_content_from_git(
    proj, tmp_path, monkeypatch
):
    """`downloaded` fetches a run's artifacts once and keeps the commit it ran; `blob_at` fetches
    a commit the checkout lacks from the run's repository: from stand-ins for gh and git."""
    calls = tmp_path / "calls"
    tool(tmp_path / "bin" / "gh", f"""
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
open({str(calls)!r}, "a").write("gh " + " ".join(args) + "\\n")
if args[:2] == ["run", "view"]:
    print("c0ffee")
elif args[:2] == ["run", "download"]:
    d = Path(args[args.index("-D") + 1]) / "mutation-core-1"
    d.mkdir(parents=True)
    (d / "job.json").write_text(json.dumps({{"name": "core-1", "area": "core",
                                             "modules": "pkg/money.py"}}))
""")  # fmt: skip
    tool(tmp_path / "bin" / "git", f"""
import os, sys
args = sys.argv[1:]
open({str(calls)!r}, "a").write("git " + " ".join(args) + "\\n")
fetched = os.path.exists({str(tmp_path / "fetched")!r})
if args[0] == "fetch":
    open({str(tmp_path / "fetched")!r}, "w").close()
elif args[0] == "rev-parse":
    sys.exit(0 if fetched and print("b10b") is None else 128)
""")  # fmt: skip
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    monkeypatch.setattr(mutate, "head_of", HEAD_OF)
    for _ in range(2):
        jobs = mutate.downloaded(["someone/fork:9"])
    assert list(jobs) == ["core-1"]
    ran = json.loads((mutate.SCRATCH / "mutate-ci" / "9" / "run.json").read_text())
    assert ran == {"repo": "someone/fork", "run": "9", "commit": "c0ffee"}
    assert BLOB_AT.__wrapped__("someone/fork", "c0ffee", "pkg/money.py") == "b10b"
    said = calls.read_text().splitlines()
    dest = mutate.SCRATCH / "mutate-ci" / "9"
    assert said[0] == f"gh run download 9 -R someone/fork -p mutation-* -D {dest}"
    assert said[1] == "gh run view 9 -R someone/fork --json headSha -q .headSha"
    assert len([c for c in said if c.startswith("gh run download")]) == 1, "downloaded once"
    assert said[-3:] == [
        "git rev-parse c0ffee:app/src/pkg/money.py",
        "git fetch --no-tags -q https://github.com/someone/fork c0ffee",
        "git rev-parse c0ffee:app/src/pkg/money.py",
    ]


# ---- the rest of a job's changes; splitting ----------------------------------------------------


def test_the_changes_left_unrun_are_split_by_the_slowest_estimate_and_dealt_out():
    users = "pkg/auth/users.py"
    # A job may take 2 * 240 min * 4 workers of worst cases: 3 of 38,400 s each.
    worst = 2 * mutate.REST_MINUTES * 60 * mutate.REST_WORKERS / 3
    estimates = {"pkg.auth.users.py.x_f__mutmut_1": worst}
    # And no more than half what the first run finished in its 330 minutes, scaled to 240: of
    # 9 reached, 3 (at 8 reached, 2).
    codes = [1] * 9 + [None] * 7
    jobs = {
        "auth-1": _job("1", "auth-1", "auth", users, codes, estimates, _seen()),
        "core-1": _job("1", "core-1", "core", "pkg/money.py", [1, 0]),
        # Stopped before its first change: run again by name, not here.
        "keys-1": _job("1", "keys-1", "keys", "pkg/keys/files.py", [None]),
    }
    got, names = mutate.rest_jobs(jobs)
    assert [j["name"] for j in got] == ["auth-1.r1-1", "auth-1.r1-2", "auth-1.r1-3"]
    unrun = sorted(f"pkg.auth.users.py.x_f__mutmut_{i}" for i in range(10, 17))
    assert names["auth-1.r1-1"] == unrun[0::3]
    assert sorted(n for these in names.values() for n in these) == unrun
    assert got[0] == {"name": "auth-1.r1-1", "area": "auth", "lines": 0, "size": "3 changes",
                      "modules": users, "only": "auth-1.r1-1.txt", "workers": 4}  # fmt: skip
    # A round left changes unrun again: the next round's jobs are numbered after it.
    jobs["auth-1.r1-2"] = _job("2", "auth-1.r1-2", "auth", users,
                               [None] * 9 + [1, 1] + [None] * 5)  # fmt: skip
    again, names = mutate.rest_jobs(jobs)
    assert {j["name"].rsplit("-", 1)[0] for j in again} == {"auth-1.r2"}
    assert sorted(n for these in names.values() for n in these) == unrun[2:]
    # The first run reached fewer: the jobs are smaller than the estimates allow.
    fewer = _job("3", "auth-1", "auth", users, [1] * 8 + [None] * 8, estimates, _seen())
    assert [len(x) for x in mutate.rest_jobs({"auth-1": fewer})[1].values()] == [2, 2, 2, 2]


def test_a_later_round_is_sized_by_the_slowest_job_of_the_round_that_left_its_changes():
    money = "pkg/money.py"
    # The first run reached 30 of 50: jobs of 30 * 240 / 330 / 2, 10 each, for the 20 left.
    first = _job("1", "core-1", "core", money, [1] * 30 + [None] * 20, memory=_seen())
    assert [len(x) for x in mutate.rest_jobs({"core-1": first})[1].values()] == [10, 10]
    jobs = {"core-1": first}
    for name, codes in [
        ("core-1.r1-1", [None] * 30 + [1] * 10 + [None] * 10),  # finished its 10
        # Out of time at 4 of its 10: the 6 left are slower still, a job of 4 * 240 / 330 / 2.
        ("core-1.r1-2", [None] * 40 + [0] * 4 + [None] * 6),
        # Stopped before its first change: it says nothing of the pace.
        ("core-1.r1-3", [None] * 50),
    ]:
        jobs[name] = _job("2", name, "core", money, codes, memory=_seen(given=10))
    assert mutate.pace(list(jobs.items())) == 1.0, "4 changes by 4 workers"
    got, names = mutate.rest_jobs(jobs)
    assert [j["name"] for j in got] == [f"core-1.r2-{k}" for k in range(1, 7)]
    assert [len(x) for x in names.values()] == [1] * 6


def test_a_rest_round_passes_over_unreached_jobs_and_holds_what_the_matrix_cannot_take(
    monkeypatch, capsys
):
    first = _job("1", "auth-1", "auth", "pkg/auth/users.py", [1] * 4 + [None] * 6, None, _seen())
    unreached = _job("1", "keys-1", "keys", "pkg/keys/files.py", [None])
    job = json.loads((unreached / "job.json").read_text())
    (unreached / "job.json").write_text(json.dumps({**job, "unreached": True}))
    monkeypatch.setattr(mutate, "MATRIX", 2)
    got, names = mutate.rest_jobs({"auth-1": first, "keys-1": unreached})
    assert [j["name"] for j in got] == ["auth-1.r1-1", "auth-1.r1-2"]
    assert set(names) == {"auth-1.r1-1", "auth-1.r1-2"}
    assert "4 jobs wait for the next round" in capsys.readouterr().err


def test_the_plan_for_the_rest_writes_each_jobs_changes_for_run_to_read(tmp_path, capsys):
    _job("7", "auth-1", "auth", "pkg/auth/users.py", [1, None], {})
    out = tmp_path / "rest"
    assert mutate.main(["plan", "--rest", "someone/fork:7", "--rest-dir", str(out)]) == 0
    jobs = json.loads(capsys.readouterr().out)
    assert [j["name"] for j in jobs] == ["auth-1.r1-1"]
    listed = out / jobs[0]["only"]
    assert listed.read_text().split() == ["pkg.auth.users.py.x_f__mutmut_2"]
    # With --jobs, only those baseline jobs' unrun changes.
    _job("7", "keys-1", "keys", "pkg/keys/files.py", [1, None], {})
    named = ["plan", "--rest", "7", "--jobs", "keys-1", "--rest-dir", str(tmp_path / "r2")]
    assert mutate.main(named) == 0
    assert [j["name"] for j in json.loads(capsys.readouterr().out)] == ["keys-1.r1-1"]
    a = argparse.Namespace(only=["x.y__mutmut_1"], only_file=str(listed), workers=4)
    assert mutate.mutmut_command(a)[-2:] == ["x.y__mutmut_1", "pkg.auth.users.py.x_f__mutmut_2"]
    whole = argparse.Namespace(only=None, only_file=None, workers=4)
    assert mutate.mutmut_command(whole)[-1] == "4"


def test_the_plan_keeps_only_the_jobs_named_and_refuses_a_name_it_does_not_have(capsys):
    assert mutate.main(["plan", "--all"]) == 0
    every = json.loads(capsys.readouterr().out)
    assert [j["name"] for j in every] == ["core-1", "ledger-1"]
    assert mutate.main(["plan", "--all", "--jobs", "ledger-1"]) == 0
    assert json.loads(capsys.readouterr().out) == every[1:]
    assert mutate.main(["plan", "--all", "--jobs", "nowhere-9"]) == 1


def _names(module, n):
    return [f"{module.removesuffix('.py').replace('/', '.')}.x_f__mutmut_{i}"
            for i in range(1, n + 1)]  # fmt: skip


def test_a_full_run_splits_a_job_of_more_changes_than_its_share_of_the_run_dealt_out():
    loans, money = "pkg/ui/loans.py", "pkg/money.py"

    def job(name, area, lines, modules):
        return {"name": name, "area": area, "lines": lines, "size": f"{lines} lines",
                "modules": modules}  # fmt: skip

    jobs = [
        job("core-1", "core", 90, money),
        job("keys-1", "keys", 40, "pkg/keys/files.py"),  # no test reaches it
        job("loans-1", "loans", 982, loans),
    ]
    changes = {"core-1": _names(money, 2), "loans-1": _names(loans, 9)}
    # 11 changes over 3 jobs at once: a share of 4, so loans-1's 9 go to 3 jobs of 3.
    got, names = mutate.split_jobs(jobs, changes, 3, 2)
    assert [j["name"] for j in got] == [
        "core-1", "keys-1", "loans-1.r0-1", "loans-1.r0-2", "loans-1.r0-3"
    ]  # fmt: skip
    assert got[:2] == jobs[:2], "a job within its share runs whole"
    assert names["loans-1.r0-1"] == _names(loans, 9)[0::3]
    assert sorted(n for these in names.values() for n in these) == sorted(_names(loans, 9))
    assert got[2] == {**job("loans-1.r0-1", "loans", 0, loans), "size": "3 changes",
                      "only": "loans-1.r0-1.txt"}  # fmt: skip
    assert {mutate.source_of(j["name"]) for j in got[2:]} == {"loans-1"}
    assert {mutate.round_of(j["name"]) for j in got} == {0}
    # Never below `least`: a share of 5 here, so 2 jobs.
    assert [len(x) for x in mutate.split_jobs(jobs, changes, 3, 5)[1].values()] == [5, 4]
    assert mutate.split_jobs(jobs, changes, 3, 500) == (jobs, {})
    assert mutate.split_jobs(jobs, {}, 3, 2) == (jobs, {})


def test_a_split_jobs_changes_left_unrun_are_the_rest_of_the_job_it_was_split_from():
    loans = "pkg/ui/loans.py"
    # loans-1 split in two, each running its half; the second ran out of time at 1 of its 3,
    # the pace its round sets: a job each for the 2 left, numbered as rounds after the first.
    first = _job("1", "loans-1.r0-1", "loans", loans, [1, None, 1, None, 0, None], None,
                 _seen(given=3))  # fmt: skip
    second = _job("1", "loans-1.r0-2", "loans", loans, [None, 1] + [None] * 4, None,
                  _seen(given=3))  # fmt: skip
    got, names = mutate.rest_jobs({"loans-1.r0-1": first, "loans-1.r0-2": second})
    assert [j["name"] for j in got] == ["loans-1.r1-1", "loans-1.r1-2"]
    assert [x for these in names.values() for x in these] == [
        f"pkg.ui.loans.py.x_f__mutmut_{i}" for i in (4, 6)
    ]


def test_the_plan_of_a_full_run_splits_by_the_changes_mutmut_makes_and_writes_each_jobs(
    tmp_path, monkeypatch, capsys
):
    """`plan --parallel` makes the changes (mutmut's own generation, no test run) for the jobs a
    test reaches, and writes each split job's for `run --only-file`; `--jobs` runs a job again
    whole, by its name or a part's."""
    money, post = "pkg/money.py", "pkg/ledger/post.py"
    asked = []

    def changes_of(modules):
        asked.append(modules)
        return {m: _names(m, {money: 6, post: 4}[m]) for m in modules}

    monkeypatch.setattr(mutate, "changes_of", changes_of)
    out = tmp_path / "rest"
    plan = ["plan", "--all", "--modules", money, post, "--rest-dir", str(out)]
    assert mutate.main([*plan, "--parallel", "2", "--least", "1"]) == 0
    jobs = json.loads(capsys.readouterr().out)
    assert asked == [[money]], "no test reaches post.py"
    split = [j for j in jobs if j.get("only")]
    assert [j["name"] for j in split] == ["core-1.r0-1", "core-1.r0-2"]
    assert (out / "core-1.r0-2.txt").read_text().split() == _names(money, 6)[1::2]
    assert [j["modules"] for j in jobs if not j.get("only")] == [post]
    for again in ("core-1", "core-1.r0-2"):
        assert mutate.main([*plan, "--parallel", "2", "--least", "1", "--jobs", again]) == 0
        assert [j["name"] for j in json.loads(capsys.readouterr().out)] == [
            j["name"] for j in split
        ]
    # Without --parallel, the jobs as packed.
    assert mutate.main(plan) == 0
    assert not any(j.get("only") for j in json.loads(capsys.readouterr().out))
    assert len(asked) == 3


def test_a_fixs_run_takes_only_the_changes_on_the_lines_it_wrote():
    """A fix's run covers the changes on the lines it added or changed, every line a change takes
    away being one of them; a change only adding a line, or touching an older line, is left to
    its area's sweep."""
    added = {"return a + b", "if a > 0:"}
    diff = (
        "--- f.py\n+++ f.py\n@@ -1,2 +1,2 @@\n def f(a, b):\n-    return a + b\n+    return a - b\n"
    )
    assert mutate.on_added(diff, added)
    assert not mutate.on_added(diff.replace("return a + b", "return a * b"), added)
    both = "-    if a > 0:\n-    x = 1\n+    if a >= 0:\n"
    assert not mutate.on_added(both, added), "one of its lines is older"
    assert not mutate.on_added("+    pass\n", added), "takes nothing away"
    assert not mutate.on_added("-    \n+    x\n", added), "only a blank line"


# ---- the baseline's loop, and staleness ---------------------------------------------------------


def test_stale_names_modules_changed_since_their_latest_run_and_those_in_none(monkeypatch, capsys):
    a, b, c, d = (f"pkg/{x}.py" for x in "abcd")
    recs = [
        {"name": "baseline-core", "modules": [a], "first_content": {a: "a1", b: "b1"}},
        # Settled, then changed, then run again by the baseline: the baseline's is the latest.
        {"name": "values", "pr": 32, "modules": [a, c], "content": {a: "a0", c: "c1"}},
    ]
    monkeypatch.setattr(mutate, "records", lambda: recs)
    monkeypatch.setattr(mutate, "project_modules", lambda: {a: 1, b: 1, c: 1, d: 1})
    monkeypatch.setattr(mutate, "current", lambda ms: [{b: "b2", c: "c2"}.get(m, "a1") for m in ms])
    assert mutate.main(["stale"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        f"baseline-core: changed since its first run: {b}",
        f"values: changed since settled in #32: {c}",
        f"in no run: {d}",
    ]
    monkeypatch.setattr(mutate, "current", lambda ms: [{b: "b1", c: "c1"}.get(m, "a1") for m in ms])
    monkeypatch.setattr(mutate, "project_modules", lambda: {a: 1, b: 1, c: 1})
    assert mutate.main(["stale"]) == 0
    assert capsys.readouterr().out == "every module is as its run mutated it\n"


def test_the_baseline_runs_rest_rounds_until_nothing_is_unrun_then_records(proj, monkeypatch):
    started, left = [], iter([([], 30), ([], 4), ([], 0)])

    def dispatch(repo, ref, inputs):
        started.append(inputs)
        return str(100 + len(started))

    monkeypatch.setattr(mutate, "dispatch", dispatch)
    monkeypatch.setattr(mutate, "wait", lambda repo, run: [])
    monkeypatch.setattr(mutate, "unrun_after", lambda runs: next(left))
    gathered = []
    monkeypatch.setattr(mutate, "gather", lambda a: gathered.append(a.run) or 0)
    assert mutate.main(["baseline", "--repo", "someone/fork", "--ref", "base"]) == 0
    runs = ["someone/fork:101", "someone/fork:102", "someone/fork:103"]
    assert started[0] == {"areas": "*", "jobs": "", "parallel": "20"}
    assert started[1] == {"rest": " ".join(runs[:1]), "parallel": "20"}
    assert started[2] == {"rest": " ".join(runs[:2]), "parallel": "20"}
    assert gathered == [runs]
    assert json.loads(mutate.STATE.read_text())["runs"] == runs


def test_the_baseline_stops_on_a_job_that_ran_nothing_or_a_round_that_gains_nothing(
    monkeypatch, capsys
):
    started = []
    monkeypatch.setattr(mutate, "dispatch", lambda repo, ref, i: started.append(i) or "7")
    monkeypatch.setattr(mutate, "wait", lambda repo, run: [])
    monkeypatch.setattr(mutate, "gather", lambda a: pytest.fail("nothing to record"))
    monkeypatch.setattr(mutate, "unrun_after", lambda runs: (["store-5"], 10))
    monkeypatch.setattr(mutate, "unstarted_after", lambda runs: "")
    assert mutate.main(["baseline"]) == 1
    assert "then: tools/mutate baseline --jobs store-5" in capsys.readouterr().out
    # Fixed, it's run again by name, and the loop goes on where it stopped.
    left = iter([([], 12), ([], 12)])
    monkeypatch.setattr(mutate, "unrun_after", lambda runs: next(left))
    assert mutate.main(["baseline", "--jobs", "store-5"]) == 1
    assert started[1]["jobs"] == "store-5" and started[2]["rest"]
    assert "as many as the round before: stopped" in capsys.readouterr().out
    assert len(json.loads(mutate.STATE.read_text())["runs"]) == 3


def test_a_dispatch_reads_its_runs_id_from_the_link_gh_prints(monkeypatch):
    calls = []
    link = "https://github.com/someone/fork/actions/runs/42998791763\n"
    monkeypatch.setattr(mutate, "gh", lambda *a: calls.append(a) or link)
    assert mutate.dispatch("someone/fork", "base", {"rest": "1 2", "jobs": ""}) == "42998791763"
    assert calls == [("workflow", "run", "mutate.yml", "-R", "someone/fork", "--ref", "base",
                      "-f", "rest=1 2")]  # fmt: skip


def test_the_baseline_starts_its_run_finds_it_and_waits_for_its_end_through_gh(
    tmp_path, monkeypatch, capsys
):
    """`dispatch` takes the run's id from the link gh prints, or, from an older gh printing
    none, the newest dispatch since; `wait` prints the jobs as their states change and returns
    those that failed: against a stand-in for gh that answers at once."""
    views = tmp_path / "views"
    views.write_text(json.dumps([
        {"status": "in_progress", "jobs": [{"name": "a", "conclusion": None, "status": "queued"}]},
        {"status": "completed", "jobs": [{"name": "a", "conclusion": "success", "status": "x"},
                                         {"name": "b", "conclusion": "failure", "status": "x"}]},
    ]))  # fmt: skip
    tool(tmp_path / "bin" / "gh", f"""
import json, sys
from pathlib import Path
args = sys.argv[1:]
views = Path({str(views)!r})
if args[:2] == ["workflow", "run"]:
    print("created a run")  # an older gh: no link
elif args[:2] == ["run", "list"]:
    print(json.dumps([{{"databaseId": 77, "createdAt": "2999-01-01T00:00:00Z"}}]))
elif args[:2] == ["run", "view"]:
    left = json.loads(views.read_text())
    print(json.dumps(left[0]))
    views.write_text(json.dumps(left[1:] or left))
""")  # fmt: skip
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    import time as real

    at_once = argparse.Namespace(
        sleep=lambda _s: None, strftime=real.strftime, gmtime=real.gmtime, time=real.time,
        monotonic=real.monotonic,
    )  # fmt: skip
    monkeypatch.setattr(mutate, "time", at_once)
    assert mutate.dispatch("someone/fork", "main", {"areas": "*"}) == "77"
    assert mutate.wait("someone/fork", "77") == ["b"]
    out = capsys.readouterr().out.splitlines()
    assert [x.split(": ", 1)[1] for x in out] == ["1 queued", "1 failure, 1 success"]


def test_the_drivers_status_reads_try_again_after_a_short_wait_and_its_dispatch_never(
    monkeypatch, capsys
):
    """A run just started isn't listed at once, so gh's first look at it can fail: the
    baseline's reads of a run (its status, the newest dispatch) try again a few times after
    a short wait, then give up. The dispatch is never tried again: a second would start a
    second run."""
    calls, slept, failing = [], [], [2]
    view = json.dumps({"status": "completed", "jobs": [{"name": "a", "conclusion": "success",
                                                        "status": "completed"}]})  # fmt: skip

    def gh(*args):
        calls.append(args[:2])
        if failing[0]:
            failing[0] -= 1
            raise subprocess.CalledProcessError(
                1, ["gh", *args], stderr="could not find any workflow run with ID: 77\n"
            )
        return json.dumps([{"databaseId": 78, "createdAt": "2999-01-01T00:00:00Z"}]) if (
            args[:2] == ("run", "list")) else view  # fmt: skip

    import time as real

    monkeypatch.setattr(mutate, "gh", gh)
    monkeypatch.setattr(mutate, "time", argparse.Namespace(
        sleep=slept.append, strftime=real.strftime, gmtime=real.gmtime, time=real.time,
        monotonic=real.monotonic,
    ))  # fmt: skip
    assert mutate.wait("someone/fork", "77") == []
    assert calls == [("run", "view")] * 3
    assert slept == list(mutate.READ_WAITS[:2])
    out = capsys.readouterr().out
    assert "gh run view failed (could not find any workflow run with ID: 77): again in" in out
    # Every try failing: the last failure is raised.
    failing[0], slept[:] = len(mutate.READ_WAITS) + 1, []
    with pytest.raises(subprocess.CalledProcessError):
        mutate.status("someone/fork", "77")
    assert slept == list(mutate.READ_WAITS)
    # An older gh prints no link: the newest dispatch since is looked up the same way.
    calls[:], slept[:], failing[0] = [], [], 0
    monkeypatch.setattr(mutate, "gh", lambda *a: (calls.append(a[:2]) or "no link") if (
        a[:2] == ("workflow", "run")) else gh(*a))  # fmt: skip
    failing[0] = 1
    assert mutate.dispatch("someone/fork", "main", {"areas": "*"}) == "78"
    assert calls == [("workflow", "run"), ("run", "list"), ("run", "list")]
    # The dispatch failing: raised at once, never tried again.
    calls[:], failing[0] = [], 1
    monkeypatch.setattr(mutate, "gh", gh)
    with pytest.raises(subprocess.CalledProcessError):
        mutate.dispatch("someone/fork", "main", {"areas": "*"})
    assert calls == [("workflow", "run")]


def test_the_changes_left_after_the_runs_leave_out_jobs_that_ran_nothing():
    _job("1", "auth-1", "auth", "pkg/auth/users.py", [1, None, None])
    _job("2", "auth-1.r1-1", "auth", "pkg/auth/users.py", [None, 1, None])
    _job("1", "keys-1", "keys", "pkg/keys/files.py", [None, None])
    assert mutate.unrun_after(["1", "someone/fork:2"]) == (["keys-1"], 1)


# ---- the run's tree ----------------------------------------------------------------------------

# The tree's install: it makes the tree's Python and mutmut, stand-ins (below).
FAKE_INSTALL = r"""
import os, shutil, sys
from pathlib import Path
open(os.environ["FAKE_LOG"], "a").write(
    "install cwd=" + os.getcwd() + " venv=" + os.environ.get("VIRTUAL_ENV", "-") + "\n")
bin = Path(".venv/bin")
bin.mkdir(parents=True, exist_ok=True)
for name in ("python", "mutmut"):
    shutil.copy2(os.environ[f"FAKE_{name.upper()}"], bin / name)
"""

# The tree's Python: `mutation_diffs` answering from FAKE_DIFFS, and with "generate" writing the
# changes FAKE_CHANGES names as mutmut's .meta files; pytest, the real one, unless FAKE_EXIT
# says how it ends (check).
FAKE_PYTHON = rf"""
import json, os, sys
from pathlib import Path
log = os.environ.get("FAKE_LOG")
if log:
    open(log, "a").write(" ".join(sys.argv[1:]) + " PYTHONPATH=" + os.environ.get("PYTHONPATH", "")
                         + " MUTANT_UNDER_TEST=" + os.environ.get("MUTANT_UNDER_TEST", "") + "\n")
if sys.argv[1:2] and sys.argv[1].endswith("mutation_diffs.py"):
    asked = json.load(sys.stdin)
    if asked["generate"]:
        for rel, names in json.loads(os.environ["FAKE_CHANGES"]).items():
            meta = Path("mutants") / f"{{rel}}.meta"
            meta.parent.mkdir(parents=True, exist_ok=True)
            meta.write_text(json.dumps({{"exit_code_by_key": {{n: None for n in names}}}}))
    diffs = json.loads(os.environ.get("FAKE_DIFFS", "{{}}"))
    sys.stdout.write("\n" + json.dumps({{n: diffs.get(n, "") for n in asked["names"]}}))
elif sys.argv[1:3] == ["-m", "pytest"] and os.environ.get("FAKE_EXIT"):
    sys.exit(int(os.environ["FAKE_EXIT"]))
elif sys.argv[1:2] and sys.argv[1].endswith("mutation_launch.py"):  # mutmut's run, changed
    os.environ["FAKE_LAUNCH"] = sys.argv[2]
    os.execv(os.environ["FAKE_MUTMUT"], [os.environ["FAKE_MUTMUT"], "run", *sys.argv[3:]])
else:
    os.execv({sys.executable!r}, [{sys.executable!r}, *sys.argv[1:]])
"""

# mutmut: its stats and clean run, real pytest sessions in mutants/ stopped at the first failure
# (mutmut's `-x`), as mutmut runs them; then one change's worker, named as the watcher finds it,
# which waits to be stopped; then its outcome (the code it ended with) written as mutmut writes
# it, and a survivor. Through the launcher (FAKE_LAUNCH): "stats", its stats session alone, then
# its stats file; "run" on stats laid in, neither session (its stats loaded, its clean run
# skipped). With FAKE_CODE, the change ends with that code and no worker waits; with FAKE_STATS,
# the run keeps those as its stats, as mutmut does in mutants/.
FAKE_MUTMUT = rf"""
import json, os, shutil, subprocess, sys, tomllib
from pathlib import Path
open(os.environ["FAKE_LOG"], "a").write("mutmut " + " ".join(sys.argv[1:]) + "\n")
launch = os.environ.get("FAKE_LAUNCH", "")
laid = Path("mutants/mutmut-stats.json").exists()
if launch:
    open(os.environ["FAKE_LOG"], "a").write(
        f"launched {{launch}} laid={{laid}} part={{os.environ.get('FAKE_PART', '')}}\n")
name = "pkg.money.x_total__mutmut_1"
if os.environ.get("FAKE_HOLD"):  # held until the run is stopped
    import signal
    signal.pause()
settings = tomllib.loads(Path("pyproject.toml").read_text())["tool"]["mutmut"]
if Path("tests").is_dir():
    for part in ("src", "tests"):
        shutil.copytree(part, f"mutants/{{part}}", dirs_exist_ok=True)
    shutil.copy2("pyproject.toml", "mutants/pyproject.toml")
    path = os.pathsep.join([str(Path("mutants/src").resolve()), os.environ.get("PYTHONPATH", "")])
    sessions = (("stats", "failed to collect stats. runner returned 1"),
                ("", "Failed to run clean test"))
    sessions = sessions[:1] if launch == "stats" else () if launch == "run" and laid else sessions
    for mode, said in sessions:
        env = {{**os.environ, "MUTANT_UNDER_TEST": mode, "PYTHONPATH": path}}
        cmd = [{sys.executable!r}, "-m", "pytest", "--rootdir=.", "--tb=native", "-x", "-q",
               "-p", "no:randomly", *settings["pytest_add_cli_args_test_selection"],
               *settings["pytest_add_cli_args"]]
        r = subprocess.run(cmd, cwd="mutants", env=env, capture_output=True, text=True)
        if r.returncode:
            print(r.stdout + r.stderr + said)
            sys.exit(1)
if launch == "stats":
    Path("mutants/mutmut-stats.json").write_text(json.dumps({{
        "tests_by_mangled_function_name": {{
            "pkg.money.x_total": ["tests/test_money.py::test_total"]}},
        "duration_by_test": {{"tests/test_money.py::test_total": 0.5}}, "stats_time": 1.0,
        "function_hashes": {{}}, "config_fingerprint": {{"test_selection": "x"}}}}))
    sys.exit(0)
if os.environ.get("FAKE_STATS"):
    Path("mutants/mutmut-stats.json").write_text(os.environ["FAKE_STATS"])
if os.environ.get("FAKE_CODE"):
    code = int(os.environ["FAKE_CODE"])
else:
    held = "import signal; signal.pause()"
    named = f'exec -a "mutmut: {{name}}" "$0" -c "{{held}}"'
    code = subprocess.run(["bash", "-c", named, sys.executable]).returncode
meta = Path("mutants/src/pkg/money.py.meta")
meta.parent.mkdir(parents=True, exist_ok=True)
meta.write_text(json.dumps({{"exit_code_by_key": {{name: code,
                                                 "pkg.money.x_total__mutmut_2": 0}}}}))
print("2/2  done")
"""


@pytest.fixture
def stand_ins(proj, tmp_path, monkeypatch):
    """The tree's install, its Python and mutmut as stand-ins; time passing at once."""
    tool(tmp_path / "bin" / "fake-install", FAKE_INSTALL)
    tool(tmp_path / "stand-ins" / "python", FAKE_PYTHON)
    tool(tmp_path / "stand-ins" / "mutmut", FAKE_MUTMUT)
    monkeypatch.setenv("FAKE_PYTHON", str(tmp_path / "stand-ins" / "python"))
    monkeypatch.setenv("FAKE_MUTMUT", str(tmp_path / "stand-ins" / "mutmut"))
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "log"))
    monkeypatch.setenv("VIRTUAL_ENV", "/somewhere/else")
    pause = threading.Event()
    monkeypatch.setattr(mutate, "time", argparse.Namespace(
        sleep=lambda _s: pause.wait(0.02), monotonic=__import__("time").monotonic))  # fmt: skip
    return tmp_path / "log"


def mutmut_runs(log):
    return [x for x in log.read_text().splitlines() if x.startswith("mutmut run")]


def test_a_runs_tree_is_a_worktree_of_head_made_afresh_and_its_install_run_there(proj, stand_ins):
    """The tree holds what HEAD does, the checkout's files not committed none of it; an earlier
    tree's leftovers go, and git's record of it."""
    write(proj / "app" / "notes.txt", "not committed\n")
    mutate.make_tree()
    write(mutate.TREE / "leftover.txt", "from the last run\n")
    write(mutate.MUTANTS / "src" / "x.py", "")
    mutate.make_tree()
    assert (mutate.RUN_DIR / "src" / "pkg" / "money.py").read_text() == MONEY
    assert (
        not (mutate.RUN_DIR / "notes.txt").exists() and not (mutate.TREE / "leftover.txt").exists()
    )
    assert not mutate.MUTANTS.exists()
    head = git(proj, "rev-parse", "HEAD").stdout
    assert git(mutate.TREE, "rev-parse", "HEAD").stdout == head
    listed = git(proj, "worktree", "list", "--porcelain").stdout
    assert listed.count("worktree ") == 2, "the old tree's record pruned"
    installs = [x for x in stand_ins.read_text().splitlines() if x.startswith("install")]
    assert installs == [f"install cwd={mutate.RUN_DIR} venv=-"] * 2


def test_a_runs_tree_has_each_submodule_at_the_commit_head_pins_without_a_fetch(
    proj, tmp_path, stand_ins
):
    lib = tmp_path / "lib"
    write(lib / "data.txt", "one\n")
    git(lib, "init", "-q")
    commit(lib, "one")
    first = git(lib, "rev-parse", "HEAD").stdout.strip()
    git(proj, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(lib), "lib")
    commit(proj, "the submodule")
    write(lib / "data.txt", "two\n")
    commit(lib, "two")
    git(proj / "lib", "-c", "protocol.file.allow=always", "fetch", "-q", "origin")
    git(proj / "lib", "checkout", "-q", "FETCH_HEAD")
    assert (proj / "lib" / "data.txt").read_text() == "two\n", "the checkout's moved on"
    mutate.make_tree()
    assert (mutate.TREE / "lib" / "data.txt").read_text() == "one\n", "as HEAD pins it"
    assert git(mutate.TREE / "lib", "rev-parse", "HEAD").stdout.strip() == first
    mutate.make_tree()  # and again: the submodule's worktree made afresh too
    assert (mutate.TREE / "lib" / "data.txt").read_text() == "one\n"
    listed = git(proj / "lib", "worktree", "list", "--porcelain").stdout
    assert listed.count("worktree ") == 2


def test_on_ci_the_tree_is_the_checkout_and_nothing_is_refused(proj, stand_ins, monkeypatch):
    monkeypatch.setenv("CI", "1")
    mutate.setup(proj / "mutation.toml")
    write(proj / "app" / "tests" / "test_money.py", TEST_MONEY + "\n# not committed\n")
    mutate.refuse_dirty(["app/tests/test_money.py"])
    mutate.make_tree()
    assert not (mutate.WORK / "tree").exists() and (proj / "app" / ".venv" / "bin").is_dir()


def test_a_local_run_refuses_what_it_would_test_changed_and_not_committed(proj, stand_ins, capsys):
    """A run tests HEAD: a module under test or a test file it selects that differs from HEAD,
    or a test file not yet committed, would not be what it tests."""
    write(proj / "app" / "src" / "pkg" / "money.py", MONEY + "\n# changed\n")
    assert mutate.main(["run", "pkg/money.py"]) == 2
    err = capsys.readouterr().err
    assert "commit them first" in err and "app/src/pkg/money.py" in err
    git(proj, "checkout", "--", "app/src/pkg/money.py")
    write(proj / "app" / "tests" / "test_new.py", "def test_new():\n    pass\n")
    assert mutate.main(["run", "pkg/money.py", "--tests", "tests/test_new.py"]) == 2
    assert "?? app/tests/test_new.py" in capsys.readouterr().err
    assert mutate.main(["preflight"]) == 2, "the preflight's tests too"
    # A change elsewhere is not what the run tests.
    (proj / "app" / "tests" / "test_new.py").unlink()
    write(proj / "app" / "src" / "pkg" / "ledger" / "post.py", "def post(x):\n    return 1\n")
    write(proj / "README.md", "elsewhere\n")
    mutate.refuse_dirty(mutate.under_test(["pkg/money.py"], ["tests/test_money.py"]))


def test_mutmuts_tests_run_in_one_process_and_drop_a_passing_tests_folder(proj):
    write(mutate.RUN_DIR / "pyproject.toml", '[project]\nname = "x"\n\n[tool.mutmut]\nold = 1\n')
    mutate.configure(["pkg/money.py"], ["tests/test_money.py"], ["tests/test_a.py::test_b"])
    got = tomllib.loads((mutate.RUN_DIR / "pyproject.toml").read_text())["tool"]["mutmut"]
    assert "old" not in got
    assert got["only_mutate"] == ["src/pkg/money.py"]
    assert got["pytest_add_cli_args"] == [
        "-p", "no:xdist", "-p", "no:cacheprovider", "-o", "tmp_path_retention_policy=failed",
        "-p", "mutation_worker_name", "-p", "mutation_report", "-p", "mutation_change",
        "--deselect", "tests/test_a.py::test_b",
    ]  # fmt: skip
    assert got["process_isolation"] == "forkserver"


def test_configuring_again_replaces_mutmuts_settings(proj):
    # As a run configures: once, then again after each drop; the settings of the last stand alone.
    write(mutate.RUN_DIR / "pyproject.toml",
          '[project]\nname = "x"\n\n[tool.mutmut]\nold = ["a",\n  "b"]\n\n'
          '[tool.ruff]\nline-length = 99\n')  # fmt: skip
    mutate.configure(["pkg/money.py"], ["tests/test_money.py"])
    mutate.configure(["pkg/money.py"], ["tests/test_money.py"], ["tests/test_a.py::test_b"])
    mutate.configure(["pkg/dev/tool.py"], ["tests/test_tool.py"], ["tests/test_a.py::test_c"])
    text = (mutate.RUN_DIR / "pyproject.toml").read_text()
    got = tomllib.loads(text)
    assert set(got) == {"project", "tool"} and set(got["tool"]) == {"mutmut", "ruff"}
    assert got["tool"]["ruff"] == {"line-length": 99}
    mutmut = got["tool"]["mutmut"]
    assert "old" not in mutmut and mutmut["only_mutate"] == ["src/pkg/dev/tool.py"]
    assert mutmut["pytest_add_cli_args_test_selection"] == ["tests/test_tool.py"]
    assert mutmut["pytest_add_cli_args"][-2:] == ["--deselect", "tests/test_a.py::test_c"]
    assert text.count("[tool.mutmut]") == 1


def test_a_worker_past_its_memory_is_named_and_its_change_counted_not_run(tmp_path):
    """Its worker's growth stopped it, not a test: never killed."""
    workers = {11: ("m.x_f__mutmut_1", 0.8), 12: ("m.x_f__mutmut_2", 3.1),
               13: ("m.x_g__mutmut_1", 3.0)}  # fmt: skip
    assert mutate.runaways(workers, 3.0) == [12]
    meta(tmp_path, "pkg/money.py", [mutate.OUT_OF_MEMORY, 0])
    by_file, _, survivors = mutate.outcomes(tmp_path)
    assert by_file["pkg/money.py"]["not run"] == 1 and by_file["pkg/money.py"]["killed"] == 0
    assert len(survivors) == 1
    assert mutate.counts(by_file)["not run"] == 1


def test_the_signal_that_stops_a_worker_ends_python_with_the_code_counted_not_run():
    child = subprocess.Popen(
        [sys.executable, "-c", "import time; print('up', flush=True); time.sleep(60)"],
        stdout=subprocess.PIPE, text=True,
    )  # fmt: skip
    assert child.stdout.readline() == "up\n"  # the signal reaches Python once it is up
    os.kill(child.pid, -mutate.OUT_OF_MEMORY)
    assert child.wait(timeout=10) == mutate.OUT_OF_MEMORY


def test_a_changes_worker_takes_the_name_the_watcher_finds(monkeypatch):
    sys.path.insert(0, str(mutate.PLUGINS))
    try:
        import mutation_worker_name
    finally:
        sys.path.remove(str(mutate.PLUGINS))
    named = []
    monkeypatch.setattr(mutation_worker_name, "title", named.append)
    for under_test in ("stats", "fail", "", "pkg.money.x_parse__mutmut_3"):
        monkeypatch.setenv("MUTANT_UNDER_TEST", under_test)
        mutation_worker_name.pytest_configure(None)
    assert named == ["mutmut: pkg.money.x_parse__mutmut_3"]


def test_a_run_stops_a_worker_past_its_memory_and_ends_with_the_outcomes_and_survivors(
    proj, stand_ins, monkeypatch, capsys
):
    """`run`: the tree's mutmut over the module with the tests that reach it, its workers watched
    by name, one past `--worker-limit` stopped with the code counted not run, and at the end the
    outcomes by file and each survivor's change."""
    monkeypatch.setenv("FAKE_DIFFS", json.dumps({"pkg.money.x_total__mutmut_2": SHOWN}))
    got = mutate.main(["run", "pkg/money.py", "--workers", "2", "--worker-limit", "-1"])
    out = capsys.readouterr().out
    assert got == 0, out
    assert out.startswith("mutating pkg/money.py\nwith 1 test files: test_money.py\n")
    assert "stopped pkg.money.x_total__mutmut_1" in out
    assert "  pkg/money.py " in out and "1 survivors" in out
    by_file, _, survivors = mutate.outcomes(mutate.MUTANTS / "src")
    assert by_file["pkg/money.py"]["not run"] == 1 and by_file["pkg/money.py"]["killed"] == 0
    assert (mutate.WORK / "survivors.txt").read_text().startswith(f"# {survivors[0]}\n def total")
    settings = tomllib.loads((mutate.RUN_DIR / "pyproject.toml").read_text())["tool"]["mutmut"]
    assert settings["only_mutate"] == ["src/pkg/money.py"]
    assert settings["pytest_add_cli_args_test_selection"] == ["tests/test_money.py"]
    assert len(mutmut_runs(stand_ins)) == 1
    assert mutate.summary(None) == 0


def _stats(*tests):
    return json.dumps({"tests_by_mangled_function_name": {"pkg.money.x_total": list(tests)}})


def test_a_run_with_a_change_whose_test_run_couldnt_start_fails_and_names_it_and_why(
    proj, stand_ins, monkeypatch, capsys
):
    """mutmut ends a change with 255 when its pytest run raised, as on a test id pytest can't find
    again: the run counts it not run, ends failed (4) with its other outcomes kept, and names the
    change by its function with what pytest says of that function's tests."""
    monkeypatch.setenv("FAKE_CODE", "255")
    monkeypatch.setenv("FAKE_STATS", _stats("tests/test_money.py::test_total",
                                            "tests/test_money.py::test_gone"))  # fmt: skip
    got = mutate.main(["run", "pkg/money.py"])
    out = capsys.readouterr().out
    assert got == mutate.UNSTARTED_EXIT == 4, out
    by_file, _, survivors = mutate.outcomes(mutate.MUTANTS / "src")
    assert dict(by_file["pkg/money.py"]) == {"not run": 1, "survived": 1}, "never a timeout"
    assert "1 survivors" in out and survivors == ["pkg.money.x_total__mutmut_2"]
    assert ("\n1 change's test run couldn't start (mutmut's exit 255): it is not run, and doesn't "
            "count as caught. By function, of its changes:\n"
            "      1 of     2  pkg.money.x_total: change 1\n"
            "pytest, given the 2 tests of pkg.money.x_total by the ids mutmut's stats noted, "
            "refuses them (its exit 4):\n  ERROR: not found: ") in out  # fmt: skip
    assert "tests/test_money.py::test_gone" in out.split("refuses them")[1]
    # its record says so too
    assert mutate.record(args(name="core", first=True, from_=None)) == 0
    assert json.loads((proj / "records" / "core.json").read_text())["first"]["not run"] == 1
    said = capsys.readouterr().out
    assert "1 change's test run couldn't start" in said and "pkg.money.x_total: change 1" in said
    # ids pytest finds when asked afresh: the cause is in the run's own sessions
    monkeypatch.setenv("FAKE_STATS", _stats("tests/test_money.py::test_total"))
    assert mutate.main(["run", "pkg/money.py"]) == 4
    out = capsys.readouterr().out
    assert "finds them when asked afresh (its exit 0): the cause is in the run's own" in out
    # and stats that don't name the function's tests
    monkeypatch.setenv("FAKE_STATS", json.dumps({"tests_by_mangled_function_name": {}}))
    assert mutate.main(["run", "pkg/money.py"]) == 4
    assert "don't name the tests of pkg.money.x_total" in capsys.readouterr().out


@pytest.mark.parametrize("code", [36, 24, -24, 152])
def test_a_run_whose_change_timed_out_by_mutmuts_own_codes_counts_it_a_timeout_and_passes(
    proj, stand_ins, monkeypatch, capsys, code
):
    monkeypatch.setenv("FAKE_CODE", str(code))
    assert mutate.main(["run", "pkg/money.py"]) == 0
    by_file, _, _ = mutate.outcomes(mutate.MUTANTS / "src")
    assert dict(by_file["pkg/money.py"]) == {"timeout": 1, "survived": 1}
    assert "couldn't start" not in capsys.readouterr().out


def test_a_run_past_the_memory_limit_is_stopped_and_fails(proj, stand_ins, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_HOLD", "1")
    got = mutate.main(["run", "pkg/money.py", "--limit", "-1"])
    out = capsys.readouterr().out
    assert got == 1 and "stopping: " in out and "past the -1 GB limit" in out
    assert mutate._mutmut_pids() == [], "nothing of the run left"
    assert json.loads((mutate.WORK / mutate.MEMORY_FILE).read_text())["stopped"] is True
    assert "no run yet" in out


def test_modules_no_test_reaches_are_run_as_nothing_exported_as_unreached_and_named(
    proj, monkeypatch, capsys
):
    """A module no test file imports or maps to (one run only as a subprocess, say)."""
    monkeypatch.setattr(mutate, "make_tree", lambda: pytest.fail("no tree without tests"))
    write(proj / "map.json", "{}")
    post = "pkg/ledger/post.py"
    assert mutate.main(["run", post, "--map", str(proj / "map.json")]) == 0
    run = mutate.SCRATCH / "mutate-ci" / "7"
    out = run / "mutation-ledger-3"
    assert mutate.main(["export", str(out), "--name", "ledger-3", "--area", "ledger",
                        "--modules", post]) == 0  # fmt: skip
    assert json.loads((out / "job.json").read_text())["unreached"] is True
    meta(run / "mutation-ledger-1" / "src", "pkg/ledger/lots.py", [1])
    (run / "mutation-ledger-1" / "job.json").write_text(json.dumps(
        {"name": "ledger-1", "area": "ledger", "modules": "x"}))  # fmt: skip
    capsys.readouterr()
    assert mutate.main(["gather", "7"]) == 0  # recorded, the unreached named
    assert f"no test file reaches {post}" in capsys.readouterr().out
    assert (proj / "records" / "baseline-ledger.json").exists()


def test_export_keeps_each_survivors_diff_from_the_mutants_when_the_run_was_stopped(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(mutate, "_mutmut_pids", lambda: [])
    meta(mutate.MUTANTS / "src", "pkg/money.py", [1, 0])
    asked = []
    monkeypatch.setattr(mutate, "shown", lambda names: asked.append(names) or
                        {n: SHOWN for n in names})  # fmt: skip
    out = tmp_path / "out"
    assert mutate.main(["export", str(out), "--name", "core-1", "--area", "core",
                        "--modules", "x"]) == 0  # fmt: skip
    assert asked == [{"pkg.money.py.x_f__mutmut_2": "src/pkg/money.py"}]
    assert (out / "survivors.txt").read_text() == (
        "# pkg.money.py.x_f__mutmut_2\n def total(xs):\n-    return sum(xs)\n+    return None\n"
    )


def test_a_plan_makes_its_changes_in_the_tree_and_a_fix_keeps_those_on_its_lines(
    proj, stand_ins, monkeypatch, capsys, tmp_path
):
    """`changes_of` reads the changes mutmut makes in the tree; `plan --changed` keeps those
    whose removed lines a commit since the base wrote."""
    money = "pkg/money.py"
    names = _names(money, 3)
    monkeypatch.setenv("FAKE_CHANGES", json.dumps({f"src/{money}": names}))
    assert mutate.changes_of([money]) == {money: names}
    base = git(proj, "rev-parse", "HEAD").stdout.strip()
    src = proj / "app" / "src" / money
    src.write_text(src.read_text().replace("    return sum(xs)\n\n\ndef again",
                                           "    return sum(xs, 0)\n\n\ndef again"))  # fmt: skip
    commit(proj, "fix")
    diffs = {
        names[0]: "@@ -1 +1 @@\n def total(xs):\n-    return sum(xs, 0)\n+    return None\n",
        names[1]: "@@ -1 +1 @@\n def again(xs):\n-    return len(xs)\n+    return None\n",
    }
    monkeypatch.setenv("FAKE_DIFFS", json.dumps(diffs))
    out = tmp_path / "rest"
    assert mutate.main(["plan", "--changed", base, "--rest-dir", str(out)]) == 0
    jobs = json.loads(capsys.readouterr().out)
    assert [(j["name"], j["modules"], j["size"]) for j in jobs] == [
        ("core.c-1", money, "1 changes")
    ]
    assert (out / "core.c-1.txt").read_text().split() == [names[0]]
    git(proj, "commit", "-q", "--allow-empty", "-m", "nothing")
    assert mutate.changed_jobs(git(proj, "rev-parse", "HEAD").stdout.strip()) == ([], {})


def test_check_runs_one_change_against_one_test_file_ahead_of_the_installed_code(
    proj, stand_ins, monkeypatch, capsys
):
    """`check` copies the test file in from the checkout, so one just written, not committed,
    can be tried: it never refuses a change not committed."""
    mutate.make_tree()
    (mutate.MUTANTS / "tests").mkdir(parents=True)
    write(proj / "app" / "tests" / "test_new.py", "def test_new():\n    pass\n")
    for code, said in (("1", "caught"), ("0", "not caught: every test passed with the change")):
        monkeypatch.setenv("FAKE_EXIT", code)
        assert mutate.main(["check", "pkg.money.x_total__mutmut_1", "test_new.py"]) == 0
        assert capsys.readouterr().out.strip() == said
    assert (mutate.MUTANTS / "tests" / "test_new.py").exists(), "copied in first"
    ran = next(x for x in stand_ins.read_text().splitlines() if x.startswith("-m pytest"))
    assert ran.startswith("-m pytest tests/test_new.py -q -p no:randomly")
    assert ran.endswith(f"PYTHONPATH={mutate.MUTANTS / 'src'} "
                        "MUTANT_UNDER_TEST=pkg.money.x_total__mutmut_1")  # fmt: skip


# ---- tests a run can't use: as they collect --------------------------------------------------

UNCOLLECTED = {
    # Reads, as pytest collects it, a file beside the tests that mutants/ doesn't hold.
    "test_beside.py": (
        "from pathlib import Path\n\n"
        "BESIDE = (Path(__file__).parents[1] / 'beside.txt').read_text()\n\n\n"
        "def test_beside():\n    assert BESIDE\n"
    ),
    # Fails to collect anywhere.
    "test_broken.py": "raise RuntimeError('broken everywhere')\n",
}


@pytest.fixture
def uncollected(proj, stand_ins):
    write(proj / "app" / "beside.txt", "here\n")
    for name, text in UNCOLLECTED.items():
        write(proj / "app" / "tests" / name, text)
    commit(proj, "tests that don't collect in mutants/")
    return proj


def test_a_file_that_fails_to_collect_in_mutants_alone_is_dropped_and_the_run_goes_on(
    uncollected, stand_ins, tmp_path, capsys
):
    """A file that fails to collect in mutants/ is dropped, proven on the tree (where it
    collects), reported with its error and a guessed kind for the unfit list, and left as it
    is: mutmut's stats stop at a collection error."""
    got = mutate.main(["run", "pkg/money.py", "--worker-limit", "-1",
                       "--tests", "tests/test_beside.py"])  # fmt: skip
    out = capsys.readouterr().out
    assert got == 0, out
    assert "dropped tests/test_beside.py: it fails to collect in mutants/" in out
    assert "FileNotFoundError" in out and "beside.txt" in out
    assert (f'suggested for the unfit list (mutation.toml): "tests/test_beside.py" = '
            f'"{mutate.LAID_OUT}"') in out  # fmt: skip
    assert "or made in the run's tree by mutation.toml's install commands" in out
    settings = tomllib.loads((mutate.RUN_DIR / "pyproject.toml").read_text())["tool"]["mutmut"]
    assert settings["pytest_add_cli_args_test_selection"] == ["tests/test_money.py"]
    assert "FileNotFoundError" in mutate.DROPPED.read_text()
    assert (uncollected / "app" / "tests" / "test_beside.py").read_text() == UNCOLLECTED[
        "test_beside.py"
    ]
    by_file, _, _ = mutate.outcomes(mutate.MUTANTS / "src")
    assert by_file["pkg/money.py"]["survived"] == 1, "mutmut ran, after the drop"
    kept = tmp_path / "kept"
    assert mutate.main(["export", str(kept), "--name", "core-1", "--area", "core",
                        "--modules", "pkg/money.py"]) == 0  # fmt: skip
    assert "dropped tests/test_beside.py" in (kept / "dropped.txt").read_text(), "in the artifact"
    assert "==== tests/test_beside.py" in (kept / "dropped-errors.txt").read_text()


def test_a_file_that_fails_to_collect_on_the_tree_too_stops_the_run_before_mutmut(
    uncollected, stand_ins, capsys
):
    got = mutate.main(["run", "pkg/money.py", "--worker-limit", "-1",
                       "--tests", "tests/test_broken.py"])  # fmt: skip
    out = capsys.readouterr().out
    assert got == 1
    assert "tests/test_broken.py fails to collect on the tree too" in out
    assert "broken everywhere" in out
    assert mutmut_runs(stand_ins) == []
    assert not mutate.DROPPED.exists()


@pytest.mark.parametrize(
    ("error", "ran", "kind"),
    [
        ("FileNotFoundError: [Errno 2] No such file or directory: '/x/web/pins'", False,
         mutate.LAID_OUT),
        ("subprocess.CalledProcessError: Command '['git', 'ls-files']' returned 128", True,
         "asks git about a path mutants/ holds outside the repository's files"),
        ('  File "inspect.py", in getsource\nOSError: could not get source code', True,
         "reads a module's source, which mutants/ holds as mutmut's rewrite"),
        ("ModuleNotFoundError: No module named 'pkg.gone'", False,
         "imports what mutants/ doesn't hold"),
        ("RuntimeError: odd", False, "fails to collect in mutants/ alone (see its error)"),
        ("AssertionError: odd", True, "fails in mutants/ alone (see its error)"),
    ],
)  # fmt: skip
def test_a_dropped_tests_kind_is_guessed_from_its_error(error, ran, kind):
    assert mutate.kind_of(error, ran) == kind


def test_an_error_in_brief_is_the_test_files_line_and_the_exception_however_pytest_ends_it():
    """pytest ends an assertion's text with what it truncated: the exception's line is kept, and
    each line held to a length a log reads."""
    error = (
        "Traceback (most recent call last):\n"
        '  File "/x/site-packages/_pytest/runner.py", line 361, in from_call\n'
        "    result = func()\n"
        f'  File "/{"t" * 200}/mutants/tests/test_a.py", line 9, in test_b\n'
        '    assert "mutmut" not in inspect.getsource(m)\n'
        "AssertionError: assert 'mutmut' not in '" + "x" * 500 + "'\n"
        "  \n"
        "  ...Full output truncated (2288 lines hidden), use '-vv' to show\n"
    )
    lines = mutate.short(error).splitlines()
    assert lines[0] == f'    File "/{"t" * 200}/mutants/tests/test_a.py", line 9, in test_b'
    assert lines[1] == '    assert "mutmut" not in inspect.getsource(m)'
    assert lines[2].startswith("    AssertionError: assert 'mutmut' not in 'xxx")
    assert len(lines) == 3 and len(lines[2]) <= 4 + 160 and lines[2].endswith("…")
    assert mutate.short("RuntimeError: broken everywhere") == "    RuntimeError: broken everywhere"


# Collects only as mutmut's stats run: in its stats mode, mutants/' code ahead of the installed.
IN_STATS_MODE = """import os

import pkg

assert os.environ["MUTANT_UNDER_TEST"] == "stats"
assert "/mutants/src/pkg" in pkg.__file__
"""


def test_the_preflight_collects_every_fast_test_file_in_mutants_as_the_stats_do(
    uncollected, capsys
):
    """`preflight`: the tree made as a run makes it, and every test file a job may use collected
    in its mutants/ in mutmut's stats mode, each that fails named with why."""
    write(uncollected / "app" / "tests" / "test_stats_mode.py", IN_STATS_MODE)
    write(uncollected / "app" / "tests" / "test_world_slow.py", "raise RuntimeError('never')\n")
    commit(uncollected)
    assert mutate.main(["preflight"]) == 1
    out = capsys.readouterr().out
    assert "a run drops tests/test_beside.py: it fails to collect in mutants/" in out
    assert "tests/test_broken.py fails to collect on the tree too" in out
    assert "2 of 4 test files fail to collect in mutants/" in out
    assert "test_world_slow" not in out, "a slow file is never a job's"
    assert "test_stats_mode" not in out and "test_money" not in out
    for name in ("test_beside.py", "test_broken.py"):
        (uncollected / "app" / "tests" / name).unlink()
    commit(uncollected)
    assert mutate.main(["preflight"]) == 0
    assert "every one of 2 test files collects in mutants/" in capsys.readouterr().out


def test_a_preflight_for_modules_collects_with_their_changes_made(
    proj, stand_ins, monkeypatch, capsys
):
    """Named modules' changes are made in the tree first (mutmut's generation), so the tests
    collect against the code a run of them imports."""
    asked = []

    def made(names, generate=False):
        asked.append(generate)
        mutate.lay_out_mutants([])  # mutmut lays out mutants/ as the plain tree does
        return {}

    monkeypatch.setattr(mutate, "shown", made)
    assert mutate.main(["preflight", "pkg/money.py"]) == 0, capsys.readouterr().out
    assert asked == [True]
    settings = tomllib.loads((mutate.RUN_DIR / "pyproject.toml").read_text())["tool"]["mutmut"]
    assert settings["only_mutate"] == ["src/pkg/money.py"]


# ---- tests a run can't use: as they run --------------------------------------------------------

FAILING = {
    # Fails only in mutants/, which holds no beside.txt; passes on the tree.
    "test_mutants_only.py": (
        "from pathlib import Path\n\nimport pkg.money\n\n\n"
        "def test_beside():\n    assert (Path(__file__).parents[1] / 'beside.txt').read_text()\n"
    ),
    # Fails only in mutmut's clean run in mutants/ (its mode ""), not in its stats.
    "test_clean_only.py": (
        "import os\n\nimport pkg.money\n\n\n"
        "def test_clean():\n"
        "    clean = os.environ.get('MUTANT_UNDER_TEST') == ''\n"
        "    assert not (clean and '/mutants/' in __file__)\n"
    ),
    # Fails everywhere.
    "test_wrong.py": "import pkg.money\n\n\ndef test_wrong():\n    assert 1 == 2\n",
}


@pytest.fixture
def failing(proj, stand_ins):
    write(proj / "app" / "beside.txt", "here\n")
    for name, text in FAILING.items():
        write(proj / "app" / "tests" / name, text)
    commit(proj, "tests that fail in mutants/")
    return proj


def run_with(*tests):
    selection = [x for t in tests for x in ("--tests", f"tests/{t}")]
    return mutate.main(["run", "pkg/money.py", "--worker-limit", "-1", *selection])


def test_a_test_that_fails_in_mutmuts_stats_alone_is_dropped_and_mutmut_runs_again(
    failing, stand_ins, capsys
):
    """mutmut's stats stop at the first failing test. The run finds every test that fails in
    mutants/, runs each on the tree, where this one passes, drops it (deselected) with its
    error in brief and an unfit-list entry, and runs mutmut again without it; the test itself
    is left as it is."""
    tests = failing / "app" / "tests"
    (tests / "test_clean_only.py").unlink()
    (tests / "test_wrong.py").unlink()
    commit(failing)
    got = mutate.main(["run", "pkg/money.py", "--worker-limit", "-1"])
    out = capsys.readouterr().out
    assert got == 0, out
    assert "a test failed in mutmut's stats: finding every test that fails in mutants/" in out
    test = "tests/test_mutants_only.py::test_beside"
    assert f"dropped {test}: it fails in mutants/ and passes on the tree" in out
    assert "FileNotFoundError" in out and "test_mutants_only.py" in out
    assert f'suggested for the unfit list (mutation.toml): "{test}" = "{mutate.LAID_OUT}"' in out
    assert "mutmut again, without 1 dropped" in out
    assert len(mutmut_runs(stand_ins)) == 2
    settings = tomllib.loads((mutate.RUN_DIR / "pyproject.toml").read_text())["tool"]["mutmut"]
    assert settings["pytest_add_cli_args"][-2:] == ["--deselect", test]
    assert (
        test in settings["pytest_add_cli_args"]
        and "tests/test_mutants_only.py" in (settings["pytest_add_cli_args_test_selection"])
    ), "the file's other tests still run"
    assert f"dropped {test}" in mutate.DROPPED.read_text()
    errors = mutate.ERRORS.read_text()
    assert errors.startswith(f"==== {test}\n") and "beside.txt" in errors and "Traceback" in errors
    assert (tests / "test_mutants_only.py").read_text() == FAILING["test_mutants_only.py"]
    by_file, _, _ = mutate.outcomes(mutate.MUTANTS / "src")
    assert by_file["pkg/money.py"]["survived"] == 1, "mutmut ran its changes, after the drop"


def test_a_test_that_fails_in_mutmuts_clean_run_alone_is_found_in_that_mode_and_dropped(
    failing, stand_ins, capsys
):
    (failing / "app" / "tests" / "test_wrong.py").unlink()
    (failing / "app" / "tests" / "test_mutants_only.py").unlink()
    commit(failing)
    got = mutate.main(["run", "pkg/money.py", "--worker-limit", "-1"])
    out = capsys.readouterr().out
    assert got == 0, out
    assert "a test failed in mutmut's clean run" in out
    assert "dropped tests/test_clean_only.py::test_clean: it fails in mutants/" in out
    assert len(mutmut_runs(stand_ins)) == 2


def test_every_test_that_fails_in_mutants_is_found_at_once_and_one_failing_on_the_tree_stops(
    failing, stand_ins, capsys
):
    """mutmut stopped at the first; the run finds all three. One fails on the tree too: a real
    failure, so the run stops, dropping nothing and never running mutmut again."""
    got = mutate.main(["run", "pkg/money.py", "--worker-limit", "-1"])
    out = capsys.readouterr().out
    assert got == 1, out
    assert "tests/test_wrong.py::test_wrong fails on the tree too: a real failure" in out
    assert "assert 1 == 2" in out
    assert "stopped: fix these first" in out
    assert "dropped" not in out and not mutate.DROPPED.exists()
    assert len(mutmut_runs(stand_ins)) == 1
    assert not (mutate.MUTANTS / "src" / "pkg" / "money.py.meta").exists()


def test_a_test_on_the_unfit_list_by_its_id_is_deselected_from_the_start(
    failing, stand_ins, monkeypatch, capsys
):
    (failing / "app" / "tests" / "test_wrong.py").unlink()
    (failing / "app" / "tests" / "test_clean_only.py").unlink()
    commit(failing)
    unfit = {"tests/test_mutants_only.py::test_beside": "reads beside.txt, not in mutants/"}
    monkeypatch.setattr(mutate, "UNFIT", unfit)
    got = mutate.main(["run", "pkg/money.py", "--worker-limit", "-1"])
    out = capsys.readouterr().out
    assert got == 0, out
    assert "dropped" not in out and len(mutmut_runs(stand_ins)) == 1


def test_the_report_plugin_writes_only_for_sessions_that_run_the_code_unchanged(
    tmp_path, monkeypatch
):
    """A change's session fails by design when a test catches it, and the forced failure always
    does: neither is a test that fails in mutants/."""
    sys.path.insert(0, str(mutate.PLUGINS))
    try:
        import mutation_report
    finally:
        sys.path.remove(str(mutate.PLUGINS))
    report = argparse.Namespace(failed=True, nodeid="tests/test_a.py::test_b", longreprtext="E")
    monkeypatch.setattr(mutation_report, "_failed", {})
    mutation_report.pytest_runtest_logreport(report)
    out = tmp_path / "failed.json"
    monkeypatch.setenv("MUTATION_FAILED", str(out))
    for mode, written in (("pkg.x_f__mutmut_1", False), ("fail", False), ("stats", True),
                          ("", True)):  # fmt: skip
        out.unlink(missing_ok=True)
        monkeypatch.setenv("MUTANT_UNDER_TEST", mode)
        mutation_report.pytest_sessionfinish(None, 1)
        assert out.exists() == written, mode
    assert json.loads(out.read_text()) == {"mode": "", "failed": {"tests/test_a.py::test_b": "E"}}


# ---- a crash of mutmut's fork server ------------------------------------------------------------

# mutmut as it runs changes in forkserver mode: its changes (FAKE_N of them) in its .meta, kept
# across runs in the same mutants/ as mutmut keeps them; those named on its command line (globs
# too), every one of them, or else every one without an outcome; `--max-children` at once, each
# outcome saved as it comes. A change FAKE_CRASH names takes the fork server down with every
# change in flight beside it, as mutmut 3 reports it; FAKE_CRASH_EARLY, before any change runs.
CRASHING_MUTMUT = r"""
import fnmatch, json, os, sys
from pathlib import Path
open(os.environ["FAKE_LOG"], "a").write("mutmut " + " ".join(sys.argv[1:]) + "\n")
print("    done in 9ms (1 files mutated, 0 ignored, 0 unmodified)")
crash = ("mutmut.workers.isolation.ForkServerCrashError: Fork server crashed unexpectedly "
         "(exit code: -1)")
if os.environ.get("FAKE_CRASH_EARLY"):
    print("Traceback (most recent call last):\n" + crash + "\nLost 0 in-flight mutant(s):\n")
    sys.exit(1)
at = sys.argv.index("--max-children")
children, named = int(sys.argv[at + 1]), sys.argv[at + 2:]
meta = Path("mutants/src/pkg/money.py.meta")
meta.parent.mkdir(parents=True, exist_ok=True)
if not meta.exists():
    names = [f"pkg.money.x_total__mutmut_{i}" for i in range(1, int(os.environ["FAKE_N"]) + 1)]
    meta.write_text(json.dumps({"exit_code_by_key": {n: None for n in names}}))
codes = json.loads(meta.read_text())["exit_code_by_key"]
if named:
    todo = [n for n in codes if any(n == x or fnmatch.fnmatch(n, x) for x in named)]
else:
    todo = [n for n, c in codes.items() if c is None]
print("Running mutation testing")
crashing = set(json.loads(os.environ.get("FAKE_CRASH", "[]")))
for k in range(0, len(todo), children):
    flight = todo[k : k + children]
    if crashing & set(flight):
        print("Traceback (most recent call last):\n" + crash)
        print(f"Lost {len(flight)} in-flight mutant(s):")
        for n in flight[:10]:
            print(f"  - {n}")
        if len(flight) > 10:
            print(f"  ... and {len(flight) - 10} more")
        print("\nThis usually indicates a bug in pytest or conftest.py.\n")
        print("To resume: mutmut run\n(Completed mutants are saved; lost ones will be re-run)")
        sys.exit(1)
    for n in flight:
        codes[n] = 1
        meta.write_text(json.dumps({"exit_code_by_key": codes}))
print(f"{len(todo)}/{len(todo)}  done")
"""


@pytest.fixture
def crashing(stand_ins, tmp_path, monkeypatch):
    """mutmut as it crashes (CRASHING_MUTMUT), over 6 changes."""
    tool(tmp_path / "stand-ins" / "crashing-mutmut", CRASHING_MUTMUT)
    monkeypatch.setenv("FAKE_MUTMUT", str(tmp_path / "stand-ins" / "crashing-mutmut"))
    monkeypatch.setenv("FAKE_N", "6")
    return stand_ins


def change(i):
    return f"pkg.money.x_total__mutmut_{i}"


def money_codes():
    return mutate.codes(mutate.MUTANTS / "src")["pkg/money.py"]


def crash_on(monkeypatch, *changes):
    monkeypatch.setenv("FAKE_CRASH", json.dumps([change(i) for i in changes]))


def test_changes_in_flight_in_a_crash_are_set_aside_as_crashed_and_mutmut_resumes_without_them(
    crashing, monkeypatch, capsys
):
    """mutmut keeps each outcome as it comes, so a crash loses only the changes in flight: each
    is named crashed, its outcome saved where mutmut keeps it, and mutmut goes on in the same
    mutants/ with the rest. The changes beside the crash are run; the crashed ones never again."""
    crash_on(monkeypatch, 3)
    got = mutate.main(["run", "pkg/money.py", "--workers", "2"])
    out = capsys.readouterr().out
    assert got == 0, out
    assert mutmut_runs(crashing) == ["mutmut run --max-children 2"] * 2
    assert money_codes() == {change(1): 1, change(2): 1, change(3): mutate.CRASHED,
                             change(4): mutate.CRASHED, change(5): 1, change(6): 1}  # fmt: skip
    assert f"mutmut's fork server crashed: {change(3)}, {change(4)} set aside as crashed" in out
    assert "mutmut resumed without them (1 of 10)" in out
    assert f"\n2 crashed (mutmut's fork server died while they ran):\n  {change(3)}\n" in out
    log = (mutate.WORK / "mutmut.log").read_text()
    assert log.count("Running mutation testing") == 2 and mutate.RESUMED in log
    assert mutate.summary(None) == 0 and "2 crashed" in capsys.readouterr().out
    out_dir = mutate.SCRATCH / "kept"
    assert mutate.main(["export", str(out_dir), "--name", "core-1", "--area", "core",
                        "--modules", "pkg/money.py"]) == 0  # fmt: skip
    assert json.loads((out_dir / "job.json").read_text())["crashed"] == [change(3), change(4)]
    _, survivors = mutate.outcomes_of([out_dir])
    assert survivors == [], "a crashed change is no survivor"


def test_a_crash_on_resume_sets_those_aside_too_and_a_crashed_change_is_never_run_again(
    crashing, monkeypatch, capsys
):
    crash_on(monkeypatch, 1, 3)
    got = mutate.main(["run", "pkg/money.py", "--workers", "2"])
    out = capsys.readouterr().out
    assert got == 0, out
    assert len(mutmut_runs(crashing)) == 3
    crashed = [n for n, c in money_codes().items() if c == mutate.CRASHED]
    assert crashed == [change(i) for i in range(1, 5)]
    assert money_codes()[change(5)] == money_codes()[change(6)] == 1


def test_a_run_of_chosen_changes_resumes_with_those_of_them_left_unrun(
    crashing, monkeypatch, capsys
):
    """mutmut runs every change named on its command line again, so a resume names only those
    of the run's choice still without an outcome."""
    crash_on(monkeypatch, 2)
    picked = mutate.SCRATCH / "picked.txt"
    write(picked, f"{change(4)}\n{change(5)}\n")
    got = mutate.main(["run", "pkg/money.py", "--workers", "2", "--only", change(1), change(2),
                       "pkg.money.x_total__mutmut_3", "--only-file", str(picked)])  # fmt: skip
    out = capsys.readouterr().out
    assert got == 0, out
    _, resumed = mutmut_runs(crashing)
    assert resumed == f"mutmut run --max-children 2 {change(3)} {change(4)} {change(5)}"
    assert money_codes()[change(6)] is None, "never chosen"
    # Nothing left of the choice once the crash is set aside: mutmut is not run again.
    crash_on(monkeypatch, 5)
    capsys.readouterr()
    assert mutate.main(["run", "pkg/money.py", "--workers", "2", "--only", change(4),
                        change(5)]) == 0  # fmt: skip
    assert len(mutmut_runs(crashing)) == 3


def test_a_run_that_crashes_past_its_resumes_stops_with_what_it_finished(
    crashing, monkeypatch, capsys
):
    monkeypatch.setattr(mutate, "CRASH_ROUNDS", 1)
    crash_on(monkeypatch, 1, 3)
    got = mutate.main(["run", "pkg/money.py", "--workers", "2"])
    out = capsys.readouterr().out
    assert got == 1, out
    assert len(mutmut_runs(crashing)) == 2
    assert "mutmut's fork server crashed again after 1 resumes: the rest is left unrun" in out
    assert money_codes()[change(3)] == mutate.CRASHED, "named crashed all the same"
    assert money_codes()[change(5)] is None, "for a later round"
    assert "by file:" in out, "the outcomes so far are printed"


def test_a_crash_before_any_change_ran_stops_the_run(crashing, monkeypatch, capsys):
    monkeypatch.setenv("FAKE_CRASH_EARLY", "1")
    got = mutate.main(["run", "pkg/money.py", "--workers", "2"])
    out = capsys.readouterr().out
    assert got == 1, out
    assert len(mutmut_runs(crashing)) == 1 and "set aside" not in out


CRASH_LOG = """\
⠋ Generating mutants\r⠙ Generating mutants
    done in 879ms (3 files mutated, 372 ignored, 0 unmodified)
Running mutation testing
Traceback (most recent call last):
  File "isolation.py", line 718, in wait_for_result
mutmut.workers.isolation.ForkServerCrashError: Fork server crashed unexpectedly (exit code: -1)
Lost 12 in-flight mutant(s):
  - pkg.a.x_f__mutmut_25
  - pkg.a.x_f__mutmut_28
{more}
This usually indicates a bug in pytest or conftest.py.
"""


def test_a_crash_is_read_from_mutmuts_log_the_changes_it_names_and_how_many_it_lost():
    named = ["pkg.a.x_f__mutmut_25", "pkg.a.x_f__mutmut_28"]
    text = CRASH_LOG.format(more="  ... and 10 more\n")
    assert mutate.crash_in(text) == (named, 12)
    assert mutate.crash_in(CRASH_LOG.format(more="")) == (named, 12)
    # Before any change ran (its stats, its clean run): no changes' crash.
    assert mutate.crash_in(text.replace("Running mutation testing\n", "")) is None
    assert mutate.crash_in("Running mutation testing\nFailed to run clean test\n") is None
    # Only the attempt since the last resume counts.
    assert mutate.crash_in(text + mutate.RESUMED + "\nRunning mutation testing\n6/6 done\n") is None


def test_gather_and_record_name_each_crashed_change_and_count_it_not_run(proj, tmp_path, capsys):
    d = _job("1", "core-1", "core", "pkg/money.py", [1, mutate.CRASHED, None])
    _job("2", "core-1.r1-1", "core", "pkg/money.py", [None, None, 1])
    assert mutate.gather(argparse.Namespace(run=["1", "2"], no_record=False)) == 0
    core = json.loads((proj / "records" / "baseline-core.json").read_text())
    assert core["crashed"] == ["pkg.money.py.x_f__mutmut_2"]
    first = core["first"]
    assert (first["killed"], first["crashed"], first["not run"]) == (2, 1, 0)
    assert "core: pkg.money.py.x_f__mutmut_2 crashed mutmut" in capsys.readouterr().out
    assert mutate.record(args(name="kept", first=True, from_=[str(d)])) == 0
    assert json.loads((proj / "records" / "kept.json").read_text())["crashed"] == [
        "pkg.money.py.x_f__mutmut_2"
    ]
    meta(mutate.MUTANTS / "src", "pkg/money.py", [mutate.CRASHED, 1])
    assert mutate.record(args(name="core", first=True, from_=None)) == 0
    got = json.loads((proj / "records" / "core.json").read_text())
    assert got["crashed"] == ["pkg.money.py.x_f__mutmut_1"]
    assert "1 changes crashed mutmut: look into each" in capsys.readouterr().out
    meta(mutate.MUTANTS / "src", "pkg/money.py", [1, 1])
    assert mutate.record(args(name="core", first=False, pr=7, from_=None)) == 0
    assert json.loads((proj / "records" / "core.json").read_text())["crashed"] == []


# ---- a change's session: its tests' order, its catcher, its cap -------------------------------

CHANGE = "pkg.money.x_total__mutmut_2"
T = "tests/test_t.py::test_"


def _session(tmp_path, tests, change, *args, stats=None, **env):
    """A pytest session with `mutation_change`, as mutmut runs a change's: in mutants/, its
    tests named, `MUTANT_UNDER_TEST` set; mutmut's per-test times from its stats file there."""
    d = tmp_path / "mutants"
    write(d / "tests" / "test_t.py", tests)
    if stats is not None:
        write(d / "mutmut-stats.json", json.dumps({"duration_by_test": stats}))
    env = {**os.environ, "MUTANT_UNDER_TEST": change, "PYTHONPATH": str(mutate.PLUGINS), **env}
    cmd = [sys.executable, "-m", "pytest", "--rootdir=.", "-q", "-p", "no:randomly",
           "-p", "no:cacheprovider", "-p", "mutation_change", *args]  # fmt: skip
    return subprocess.run(cmd, cwd=d, env=env, capture_output=True, text=True, timeout=60)  # noqa: S603


def _plugin():
    sys.path.insert(0, str(mutate.PLUGINS))
    try:
        import mutation_change
    finally:
        sys.path.remove(str(mutate.PLUGINS))
    return mutation_change


def test_a_changes_session_runs_its_functions_catchers_first_then_the_rest_fastest_first(
    tmp_path,
):
    tests = "".join(f"def test_{x}():\n    pass\n\n\n" for x in "abcde")
    stats = {T + "a": 5.0, T + "b": 1.0, T + "c": 3.0, T + "d": 0.5}  # e: no time, last
    known = {"pkg.money.x_total": [T + "c", T + "gone"], "pkg.money.x_again": [T + "a"]}
    write(tmp_path / "catchers.json", json.dumps(known))

    def order(change):
        r = _session(tmp_path, tests, change, "--collect-only", stats=stats,
                     MUTATION_CATCHERS=str(tmp_path / "catchers.json"))  # fmt: skip
        assert r.returncode == 0, r.stdout + r.stderr
        return [x.removeprefix(T) for x in r.stdout.splitlines() if "::" in x]

    assert order(CHANGE) == ["c", "d", "b", "a", "e"]
    assert order("pkg.money.x_other__mutmut_1") == ["d", "b", "c", "a", "e"]  # no catchers
    assert order("stats") == ["a", "b", "c", "d", "e"]  # not a change's session: as collected


def test_a_caught_changes_first_failing_test_is_recorded_and_nothing_else_is(tmp_path):
    tests = ("def test_pass():\n    pass\n\n\ndef test_one():\n    assert 0\n\n\n"
             "def test_two():\n    assert 0\n")  # fmt: skip
    stats = {T + "pass": 0.1, T + "one": 0.2, T + "two": 0.3}
    caught = tmp_path / "catchers.jsonl"
    for change in (CHANGE, "pkg.money.x_again__mutmut_7", "stats", ""):
        r = _session(tmp_path, tests, change, "-x", stats=stats, MUTATION_CAUGHT=str(caught))
        assert r.returncode == 1, r.stdout + r.stderr
    _session(tmp_path, "def test_pass():\n    pass\n", CHANGE, MUTATION_CAUGHT=str(caught))
    assert [json.loads(x) for x in caught.read_text().splitlines()] == [
        {"function": "pkg.money.x_total", "change": CHANGE, "test": T + "one"},
        {"function": "pkg.money.x_again", "change": "pkg.money.x_again__mutmut_7",
         "test": T + "one"},
    ]  # fmt: skip


def test_a_change_past_its_cap_ends_with_the_code_counted_not_run(tmp_path):
    plugin = _plugin()
    assert plugin.CAPPED == mutate.CAPPED and mutate.OUTCOME[mutate.CAPPED] == "not run"
    slow = "import time\n\n\ndef test_slow():\n    time.sleep(60)\n"
    r = _session(tmp_path, slow, CHANGE, stats={T + "slow": 0.1}, MUTATION_CAP="1")
    assert r.returncode == mutate.CAPPED
    # The cap is the config's, or 3 times the tests' measured time if that is longer.
    assert (plugin.cap_for(1200, 100), plugin.cap_for(1200, 500)) == (1200, 1500)


def test_a_runs_changes_get_the_configs_cap_and_a_change_run_alone_none(proj):
    assert mutate.CHANGE_MINUTES == 20
    write(proj / "mutation.toml", "change_minutes = 5\n" + CONFIG)
    mutate.setup(proj / "mutation.toml")
    env = mutate.change_env(argparse.Namespace(only=None, only_file=None))
    assert env == {"MUTATION_CAP": "300", "MUTATION_CATCHERS": str(mutate.WORK / "catchers.json"),
                   "MUTATION_CAUGHT": str(mutate.MUTANTS / "catchers.jsonl")}  # fmt: skip
    some = argparse.Namespace(only=["pkg.money.x_total__mutmut_*"], only_file=None)
    assert mutate.change_env(some)["MUTATION_CAP"] == "300"
    alone = argparse.Namespace(only=[CHANGE], only_file=None)
    assert mutate.change_env(alone)["MUTATION_CAP"] == "0"  # its own job: uncapped
    write(proj / "mutation.toml", "change_minutes = 0\n" + CONFIG)
    with pytest.raises(mutate.Refused, match="change_minutes: must be at least 1"):
        mutate.setup(proj / "mutation.toml")


def test_a_capped_change_runs_again_alone_in_a_later_round_and_never_over_an_outcome():
    users = "pkg/auth/users.py"
    n = [f"pkg.auth.users.py.x_f__mutmut_{i}" for i in range(5)]  # n[1] .. n[4]
    capped = mutate.CAPPED
    jobs = {"auth-1": _job("1", "auth-1", "auth", users, [1, capped, None, capped])}
    assert mutate.unrun_after(["1"]) == ([], 3)
    _, names = mutate.rest_jobs(jobs)
    assert names == {"auth-1.r1-1": [n[3]], "auth-1.r1-2": [n[2]], "auth-1.r1-3": [n[4]]}
    # Round 1: the change capped before is killed alone; a capped one never undoes an outcome.
    jobs["auth-1.r1-1"] = _job("2", "auth-1.r1-1", "auth", users, [capped, None, 0, None])
    jobs["auth-1.r1-2"] = _job("2", "auth-1.r1-2", "auth", users, [None, 1, None, None])
    assert mutate.merged(list(jobs.values()))[users] == {
        n[1]: 1, n[2]: 1, n[3]: 0, n[4]: capped}  # fmt: skip
    assert mutate.rest_jobs(jobs)[1] == {"auth-1.r2-1": [n[4]]}


def test_a_change_whose_test_run_couldnt_start_runs_again_in_a_later_round_and_is_named(
    proj, capsys
):
    """An unstarted change is one left unrun: a later round runs it again, an outcome stands over
    it and it never undoes one; gathering records it not run, names it and fails."""
    users = "pkg/auth/users.py"
    n = [f"pkg.auth.users.py.x_f__mutmut_{i}" for i in range(5)]  # n[1] .. n[4]
    jobs = {"auth-1": _job("1", "auth-1", "auth", users, [1, 255, None, 255])}
    assert mutate.unrun_after(["1"]) == ([], 3)
    _, names = mutate.rest_jobs(jobs)
    assert names == {"auth-1.r1-1": [n[2], n[3], n[4]]}
    jobs["auth-1.r1-1"] = _job("2", "auth-1.r1-1", "auth", users, [255, 0, 1, 255])
    assert mutate.merged(list(jobs.values()))[users] == {n[1]: 1, n[2]: 0, n[3]: 1, n[4]: 255}
    assert mutate.unrun_after(["1", "2"]) == ([], 1)
    assert mutate.rest_jobs(jobs)[1] == {"auth-1.r2-1": [n[4]]}
    assert mutate.unstarted_after(["1", "2"]) == (
        "1 change's test run couldn't start (mutmut's exit 255): it is not run, and doesn't "
        "count as caught. By function, of its changes:\n"
        " auth-1:\n"
        "      1 of     4  pkg.auth.users.py.x_f: change 4\n"
        "Each job's log says what pytest refused. Fix the test that can't be started (a function "
        "with every change unstarted has one), then run them again: "
        "tools/mutate baseline --jobs auth-1\n"
    )
    _job("1", "core-1", "core", "pkg/money.py", [1, 0])
    assert mutate.gather(argparse.Namespace(run=["1", "2"], no_record=False)) == 1
    out = capsys.readouterr().out
    assert "1 change's test run couldn't start" in out
    assert " auth:\n      1 of     4  pkg.auth.users.py.x_f: change 4\n" in out
    first = json.loads((proj / "records" / "baseline-auth.json").read_text())["first"]
    assert (first["killed"], first["timeout"], first["survived"], first["not run"]) == (2, 0, 1, 1)
    # with none, nothing is said and the gathering passes
    _job("3", "auth-1.r2-1", "auth", users, [None, None, None, 1])
    assert mutate.unstarted_after(["1", "2", "3"]) == ""
    assert mutate.gather(argparse.Namespace(run=["1", "2", "3"], no_record=False)) == 0
    assert "couldn't start" not in capsys.readouterr().out


def test_the_baseline_names_the_changes_whose_test_run_couldnt_start_where_it_stops(
    monkeypatch, capsys
):
    """Nothing is recorded while one is left: the loop runs them again, and stops when a round
    gains nothing, naming them."""
    users = "pkg/auth/users.py"
    started = []

    def dispatch(repo, ref, inputs):
        started.append(inputs)
        return str(len(started))

    monkeypatch.setattr(mutate, "dispatch", dispatch)
    monkeypatch.setattr(mutate, "wait", lambda repo, run: ["auth-1"])
    monkeypatch.setattr(mutate, "gather", lambda a: pytest.fail("nothing to record"))
    _job("1", "auth-1", "auth", users, [1, 255, 255])
    _job("2", "auth-1.r1-1", "auth", users, [None, 255, 255])
    assert mutate.main(["baseline"]) == 1
    assert started[1] == {"rest": "someone/proj:1", "parallel": "20"} and len(started) == 2
    out = capsys.readouterr().out
    assert "2 changes still unrun, as many as the round before: stopped\n2 changes' test runs "\
           "couldn't start (mutmut's exit 255)" in out  # fmt: skip
    assert " auth-1:\n      2 of     3  pkg.auth.users.py.x_f: changes 2-3\n" in out
    assert out.rstrip().endswith("then run them again: tools/mutate baseline --jobs auth-1")


def test_a_change_stopped_past_its_workers_memory_runs_again_with_more_until_one_worker(
    monkeypatch, capsys
):
    """With fewer workers beside it, each allowed more than it had; stopped with a worker alone,
    which allows the most, it is left not run. An outcome always stands over it."""
    monkeypatch.setattr(mutate, "CI_LIMIT_GB", 12.0)
    users = "pkg/auth/users.py"
    n = [f"pkg.auth.users.py.x_f__mutmut_{i}" for i in range(4)]  # n[1] .. n[3]
    oom = mutate.OUT_OF_MEMORY
    # Run before jobs kept their memory: stopped at the config's 3 GB, so 3 workers of 3.3 GB.
    jobs = {"auth-1": _job("1", "auth-1", "auth", users, [1, oom, None])}
    assert mutate.unrun_after(["1"]) == ([], 2)
    got, names = mutate.rest_jobs(jobs)
    assert names == {"auth-1.r1-1": [n[2], n[3]]}, "with the changes left unrun"
    assert got[0]["workers"] == 3
    # Stopped there at 3.4 GB: 2 workers, of 5 GB each.
    jobs["auth-1.r1-1"] = _job("2", "auth-1.r1-1", "auth", users, [None, oom, 1], None,
                               _seen(workers=3, given=2, worker_peak=3.4))  # fmt: skip
    got, names = mutate.rest_jobs(jobs)
    assert (names, got[0]["workers"]) == ({"auth-1.r2-1": [n[2]]}, 2)
    # Stopped with a worker alone: left, said, and counted as nothing left to run.
    jobs["auth-1.r2-1"] = _job("3", "auth-1.r2-1", "auth", users, [None, oom, None], None,
                               _seen(workers=1, given=1, worker_peak=10.2))  # fmt: skip
    assert mutate.rest_jobs(jobs) == ([], {})
    assert f"auth-1: left not run, stopped past its memory with a worker alone: {n[2]}" in (
        capsys.readouterr().err)  # fmt: skip
    assert mutate.unrun_after(["1", "2", "3"]) == ([], 0)
    # Stopped again elsewhere, it never undoes an outcome.
    jobs["auth-1.r3-1"] = _job("4", "auth-1.r3-1", "auth", users, [oom, 0, None])
    assert mutate.merged(list(jobs.values()))[users] == {n[1]: 1, n[2]: 0, n[3]: 1}


def test_a_worker_may_use_its_share_of_the_runs_limit_and_a_rest_job_runs_what_its_memory_allows(
    monkeypatch,
):
    """Plain values: the run's limit less its headroom, shared by its workers, never under the
    config's `worker_gb`; a rest job's workers, the most whose share is more than a worker of its
    module was seen to use, up to `rest_workers`."""
    assert (mutate.WORKER_GB, mutate.HEADROOM_GB, mutate.REST_WORKERS) == (3.0, 2.0, 4)
    assert [mutate.allowance(12, w) for w in (1, 2, 3, 4)] == [10.0, 5.0, 10 / 3, 3.0]
    assert mutate.allowance(15, 6) == 3.0, "a full-width job keeps the config's worker_gb"
    monkeypatch.setattr(mutate, "CI_LIMIT_GB", 12.0)
    needs = [0.0, 2.9, 3.0, 3.3, 3.4, 4.1, 4.9, 5.0, 9.9, 10.0, 14.0]
    assert [mutate.rest_workers_for(n) for n in needs] == [4, 4, 3, 3, 2, 2, 2, 1, 1, 1, 1]
    monkeypatch.setattr(mutate, "REST_WORKERS", 2)
    assert mutate.rest_workers_for(0.0) == 2


def test_a_runs_worker_may_use_its_share_of_the_limit_and_the_job_keeps_what_they_used(
    proj, stand_ins, monkeypatch, capsys
):
    """A change run alone has the runner to itself: its worker may use the run's limit less the
    headroom; a run of fewer workers allows each more, never under `worker_gb`; `--worker-limit`
    stands when given. The run's workers and the memory they used go in the job's record."""
    caps = []

    def runaways(workers, cap):
        caps.append(cap)
        return list(workers)  # each one stopped, so the stand-in's held worker ends

    monkeypatch.setattr(mutate, "runaways", runaways)
    one = "pkg.money.x_total__mutmut_1"
    for given, cap in [(["--only", one], 10.0), (["--workers", "2"], 5.0),
                       (["--workers", "4"], 3.0),
                       (["--only", one, "--worker-limit", "2"], 2.0)]:  # fmt: skip
        caps.clear()
        assert mutate.main(["run", "pkg/money.py", "--limit", "12", *given]) == 0
        assert caps and set(caps) == {cap}, given
    capsys.readouterr()
    assert mutate.main(["run", "pkg/money.py", "--limit", "12", "--only", one]) == 0
    out = mutate.SCRATCH / "mutate-ci" / "8" / "mutation-core-1"
    assert mutate.main(["export", str(out), "--name", "core-1", "--area", "core",
                        "--modules", "pkg/money.py"]) == 0  # fmt: skip
    seen = json.loads((out / "job.json").read_text())["memory"]
    assert {k: seen[k] for k in ("workers", "worker_gb", "limit_gb", "given", "stopped")} == {
        "workers": 1, "worker_gb": 10.0, "limit_gb": 12.0, "given": 1,
        "stopped": False}  # fmt: skip
    assert seen["peak_gb"] >= 0 and seen["worker_peak_gb"] >= 0
    # A run of the modules' every change: given none by name.
    assert mutate.main(["run", "pkg/money.py", "--workers", "2"]) == 0
    seen = json.loads((mutate.WORK / mutate.MEMORY_FILE).read_text())
    assert (seen["workers"], seen["given"]) == (2, 0)
    capsys.readouterr()


def test_a_memory_hungry_modules_rest_runs_fewer_workers_each_with_many_changes(
    monkeypatch, capsys
):
    """The case that sized every job at one change: a round whose jobs of one change each
    finished it, and whose others were stopped past the run's limit after a few, says nothing of
    the pace; the changes left, those stopped past their worker's memory among them, go to jobs
    of as many workers as a worker's memory seen allows, each given what its estimates allow."""
    monkeypatch.setattr(mutate, "CI_LIMIT_GB", 12.0)
    views = "pkg/store/views.py"
    oom = mutate.OUT_OF_MEMORY
    # The slowest change's tests take 4,320 s: a job of 2 workers is given 2 * 240 min * 2 of
    # them, 13 changes.
    estimates = {"pkg.store.views.py.x_f__mutmut_1": 2 * mutate.REST_MINUTES * 60 * 3 / 20}
    codes = [1] * 10 + [oom] * 4 + [None] * 56  # 70 changes, run before jobs kept their memory
    jobs = {"store-2": _job("1", "store-2", "store", views, codes, estimates)}
    alone = [_seen(workers=1, given=1, worker_peak=4.1)] * 2
    stopped = [_seen(given=30, worker_peak=3.0, stopped=True)] * 2
    # Two of those stopped past their memory, 13 and 14, finished alone; 15 to 18 of the unrun
    # finished before their jobs were stopped past the run's limit.
    finished = [[None] * 12 + [1], [None] * 13 + [0], [None] * 14 + [1, 1, 1], [None] * 17 + [1]]
    for k, (these, seen) in enumerate(zip(finished, alone + stopped), 1):
        jobs[f"store-2.r1-{k}"] = _job("2", f"store-2.r1-{k}", "store", views, these, None, seen)
    assert mutate.pace(list(jobs.items())) is None
    got, names = mutate.rest_jobs(jobs)
    left = sorted(f"pkg.store.views.py.x_f__mutmut_{i}" for i in [11, 12, *range(19, 71)])
    assert sorted(n for these in names.values() for n in these) == left
    # A worker was seen to use 4.1 GB: 2 workers of 5 GB, 13 changes a job for the 54 left.
    assert [(j["workers"], j["size"]) for j in got] == [(2, "11 changes")] * 4 + [
        (2, "10 changes")]  # fmt: skip
    assert names["store-2.r2-1"] == left[0::5]


def test_catchers_go_from_a_jobs_artifact_to_the_areas_record_and_into_the_next_run(
    proj, tmp_path, monkeypatch
):
    monkeypatch.setattr(mutate, "_mutmut_pids", list)
    monkeypatch.setattr(mutate, "shown", lambda names: {n: SHOWN for n in names})
    f, g = "pkg.money.x_total", "pkg.money.x_again"
    t = "tests/test_money.py::test_"

    def caught(*rows):
        return "".join(json.dumps({"function": fn, "change": f"{fn}__mutmut_{i}", "test": t + x})
                       + "\n" for fn, i, x in rows)  # fmt: skip

    run = mutate.SCRATCH / "mutate-ci" / "5"
    for job, rows in [("core-1", [(f, 1, "a"), (f, 2, "b"), (g, 1, "a")]),
                      ("core-1.r1-1", [(f, 2, "c"), (f, 3, "c")])]:  # fmt: skip
        meta(mutate.MUTANTS / "src", "pkg/money.py", [1, 1, 1])
        write(mutate.MUTANTS / "catchers.jsonl", caught(*rows))
        out = run / f"mutation-{job}"
        assert mutate.main(["export", str(out), "--name", job, "--area", "core",
                            "--modules", "pkg/money.py"]) == 0  # fmt: skip
        assert (out / "catchers.jsonl").read_text() == caught(*rows)
    write(proj / "records" / "catchers" / "core.json", json.dumps({f: {f"{f}__mutmut_9": t + "z"}}))
    assert mutate.gather(argparse.Namespace(run=["5"], no_record=False)) == 0
    # Merged with the area's file: a later job's catcher of a change over an earlier one's.
    assert json.loads((proj / "records" / "catchers" / "core.json").read_text()) == {
        f: {f"{f}__mutmut_1": t + "a", f"{f}__mutmut_2": t + "c", f"{f}__mutmut_3": t + "c",
            f"{f}__mutmut_9": t + "z"},
        g: {f"{g}__mutmut_1": t + "a"},
    }  # fmt: skip
    # A run lays in its areas' catchers, and any more it is given, each function's tests ranked
    # by the changes they caught, the most first.
    more = tmp_path / "more.jsonl"
    more.write_text(caught((f, 4, "b"), (f, 5, "b")))
    mutate.lay_in_catchers(["pkg/money.py"], [str(more)])
    assert json.loads((mutate.WORK / "catchers.json").read_text()) == {
        f: [t + "b", t + "c", t + "a", t + "z"], g: [t + "a"]}  # fmt: skip


# ---- stats once per run ------------------------------------------------------------------------


def _more_tests(proj):
    for name in ("test_b.py", "test_c.py"):
        write(proj / "app" / "tests" / name, "def test_here():\n    pass\n")
    commit(proj, "more tests")


def test_a_stats_part_is_mutmuts_stats_alone_over_every_module_kept_with_its_commit(
    proj, stand_ins, capsys
):
    """`stats --part k/n`: every module mutated (so every function is traced) and every n-th
    test file from the k-th, through the launcher's stats mode; the file kept as part-<k>.json
    beside its commit, its place in the split and its drops."""
    _more_tests(proj)
    out = proj / "parts"
    assert mutate.main(["stats", "--part", "2/3", "--out", str(out), "--worker-limit", "-1"]) == 0
    settings = tomllib.loads((mutate.RUN_DIR / "pyproject.toml").read_text())["tool"]["mutmut"]
    assert settings["only_mutate"] == ["src/pkg/ledger/post.py", "src/pkg/money.py"]
    assert settings["pytest_add_cli_args_test_selection"] == ["tests/test_c.py"]
    assert "launched stats laid=False part=" in stand_ins.read_text()
    made = json.loads((out / "part-2.json").read_text())
    assert made["duration_by_test"] == {"tests/test_money.py::test_total": 0.5}
    meta = json.loads((out / "part-2.meta.json").read_text())
    head = git(proj, "rev-parse", "HEAD").stdout.strip()
    assert meta == {"commit": head, "part": 2, "parts": 3, "uncollected": {}, "failing": {}}
    assert mutate.main(["stats", "--part", "4/3", "--out", str(out)]) == 2
    assert "--part 4/3: k/n" in capsys.readouterr().err


def test_a_stats_part_splits_by_the_projects_own_parts_when_the_config_names_them(
    proj, stand_ins
):
    """With `ci.part_env`, a part runs every fast test file, the variable set to `k/n`: the
    project's tests keep their own part (split by measured time, say)."""
    _more_tests(proj)
    write(proj / "mutation.toml", CONFIG + '\n[ci]\npart_env = "FAKE_PART"\n')
    mutate.setup(proj / "mutation.toml")
    assert mutate.main(["stats", "--part", "2/3", "--out", str(proj / "parts"),
                        "--worker-limit", "-1"]) == 0  # fmt: skip
    settings = tomllib.loads((mutate.RUN_DIR / "pyproject.toml").read_text())["tool"]["mutmut"]
    assert settings["pytest_add_cli_args_test_selection"] == [
        "tests/test_b.py", "tests/test_c.py", "tests/test_money.py"]  # fmt: skip
    assert "launched stats laid=False part=2/3" in stand_ins.read_text()


def _part(folder, k, n, commit, reach, took, **drops):
    write(folder / f"part-{k}.json", json.dumps({
        "tests_by_mangled_function_name": reach, "duration_by_test": took, "stats_time": 2.0,
        "function_hashes": {"pkg.money.x_total": "abc"}, "config_fingerprint": {"x": "y"},
        "function_dependencies": {}, "watched_file_hashes": {}, "git_commit": commit}))  # fmt: skip
    meta = {"commit": commit, "part": k, "parts": n, "uncollected": {}, "failing": {}, **drops}
    write(folder / f"part-{k}.meta.json", json.dumps(meta))


def test_the_stats_parts_merge_by_union_into_what_mutmut_loads_and_a_gap_is_refused(
    tmp_path, capsys
):
    """The parts' tests of each function join, each test's time kept; only the fields mutmut's
    `load_stats` reads, none that would have it start afresh in a job (its config's
    fingerprint, its hashes, its commit). A part missing, or parts of two commits, refuse."""
    parts, out = tmp_path / "parts", tmp_path / "stats"
    a, b = "tests/test_a.py::test_", "tests/test_b.py::test_"
    _part(parts, 1, 2, "c1", {"pkg.m.x_f": [a + "1"], "pkg.m.x_g": [a + "1"]}, {a + "1": 1.0},
          failing={a + "2": "boom"})  # fmt: skip
    args = argparse.Namespace(dir=str(parts), out=str(out))
    assert mutate.stats_merge(args) == 1
    assert "stats part(s) 2 of 2 missing" in capsys.readouterr().err
    _part(parts, 2, 2, "c1", {"pkg.m.x_f": [b + "1"]}, {b + "1": 3.0},
          uncollected={"tests/test_c.py": "no"})  # fmt: skip
    assert mutate.stats_merge(args) == 0
    made = json.loads((out / mutate.STATS_FILE).read_text())
    assert made == {
        "tests_by_mangled_function_name": {"pkg.m.x_f": [a + "1", b + "1"], "pkg.m.x_g": [a + "1"]},
        "duration_by_test": {a + "1": 1.0, b + "1": 3.0},
        "stats_time": 4.0,
    }
    assert json.loads((out / "stats.json").read_text()) == {
        "commit": "c1", "parts": 2, "uncollected": {"tests/test_c.py": "no"},
        "failing": {a + "2": "boom"}}  # fmt: skip
    _part(parts, 2, 2, "c2", {}, {})
    assert mutate.stats_merge(args) == 1
    assert "of 2 commits" in capsys.readouterr().err


def test_a_run_on_a_stats_stage_of_its_commit_lays_them_in_skips_the_clean_run_and_keeps_drops(
    proj, stand_ins, tmp_path, capsys
):
    """`run --stats`: the merged stats laid into the fresh mutants/ where mutmut loads them, its
    run through the launcher, which skips its clean run; the stage's drops among the run's tests
    dropped here too, and named in its drops. Stats of another commit are passed over."""
    head = git(proj, "rev-parse", "HEAD").stdout.strip()
    parts, stats = tmp_path / "parts", tmp_path / "stats"
    gone = "tests/test_money.py::test_gone"
    _part(parts, 1, 1, head, {"pkg.money.x_total": ["tests/test_money.py::test_total"]},
          {"tests/test_money.py::test_total": 0.5},
          failing={gone: "Traceback\nAssertionError: boom", "tests/test_x.py::test_y": "no"},
          uncollected={"tests/test_z.py": "ImportError: z"})  # fmt: skip
    assert mutate.stats_merge(argparse.Namespace(dir=str(parts), out=str(stats))) == 0
    got = mutate.main(["run", "pkg/money.py", "--worker-limit", "-1", "--stats", str(stats)])
    out = capsys.readouterr().out
    assert got == 0, out
    assert "mutmut loads them and skips its clean run" in out
    assert "launched run laid=True" in stand_ins.read_text()
    settings = tomllib.loads((mutate.RUN_DIR / "pyproject.toml").read_text())["tool"]["mutmut"]
    assert settings["pytest_add_cli_args"][-2:] == ["--deselect", gone]
    assert "tests/test_x.py::test_y" not in settings["pytest_add_cli_args"], "not the run's"
    dropped = mutate.DROPPED.read_text()
    assert f"dropped {gone}: it fails in mutants/ and passes on the tree" in dropped
    assert "test_z" not in dropped
    assert mutate.drops_in(mutate.DROPPED, "j", "1")[0]["test"] == gone, "as gather reads it"
    # Another commit's stats: mutmut makes its own, with its clean run.
    write(proj / "README.md", "on\n")
    commit(proj)
    stand_ins.write_text("")
    assert mutate.main(["run", "pkg/money.py", "--worker-limit", "-1", "--stats", str(stats)]) == 0
    assert "not this commit: mutmut makes its own" in capsys.readouterr().out
    assert "launched" not in stand_ins.read_text() and mutmut_runs(stand_ins)


def test_a_mutmut_command_goes_through_the_launcher_for_a_stats_part_or_stats_laid_in():
    whole = argparse.Namespace(only=None, only_file=None, workers=4)
    assert mutate.mutmut_command(whole)[:2] == [str(mutate.RUN_DIR / ".venv" / "bin" / "mutmut"),
                                                "run"]  # fmt: skip
    for launch in ("stats", "run"):
        some = argparse.Namespace(only=["x.y__mutmut_1"], only_file=None, workers=4, launch=launch)
        assert mutate.mutmut_command(some) == [mutate.tree_python(), str(mutate.LAUNCH), launch,
                                               "--max-children", "4", "x.y__mutmut_1"]  # fmt: skip


def _launcher():
    sys.path.insert(0, str(mutate.PLUGINS))
    try:
        import mutation_launch
    finally:
        sys.path.remove(str(mutate.PLUGINS))
    return mutation_launch


def test_the_launcher_patches_only_the_mutmut_it_is_pinned_to(monkeypatch):
    """The launcher's two changes stand on mutmut's `_run` calling its stats, its listing of the
    changes and its clean run, in that order, in the version pinned: any other refuses."""
    launch = _launcher()

    def _run():  # as mutmut 3.8.0's, in brief
        collect_or_load_stats(runner)  # noqa: F821
        collect_source_file_mutation_data(mutant_names=())  # noqa: F821
        runner.run_clean_tests(tests=[])  # noqa: F821

    main = argparse.Namespace(_run=_run)
    monkeypatch.setattr(launch.importlib.metadata, "version", lambda _name: launch.PINNED)
    assert launch.as_pinned(main) is None
    monkeypatch.setattr(launch.importlib.metadata, "version", lambda _name: "3.9.0")
    assert "mutmut 3.9.0 is installed" in launch.as_pinned(main)
    monkeypatch.setattr(launch.importlib.metadata, "version", lambda _name: launch.PINNED)

    def _moved():
        runner.run_clean_tests(tests=[])  # noqa: F821
        collect_or_load_stats(runner)  # noqa: F821
        collect_source_file_mutation_data(mutant_names=())  # noqa: F821

    assert "no longer calls" in launch.as_pinned(argparse.Namespace(_run=_moved))
    launch.stats_only(main)
    with pytest.raises(launch.StatsMade):
        main.collect_source_file_mutation_data(mutant_names=())
    assert launch.main(["browse"]) == launch.REFUSED


REAL_MUTMUT = """\
def total(xs, start=0):
    out = start
    for x in xs:
        if x > 10:
            out += x * 2
        else:
            out += x
    return out


def label(n):
    if n < 0:
        return "negative"
    return "zero" if n == 0 else "positive"
"""

REAL_TESTS = """\
from pkg.calc import label, total


def test_small():
    assert total([1, 2]) == 3


def test_big():
    assert total([11]) == 22


def test_negative():
    assert label(-1) == "negative"


def test_zero():
    assert label(0) == "zero"
"""


def test_with_the_real_mutmut_the_launchers_stats_and_a_run_on_them_match_mutmuts_own(tmp_path):
    """mutmut itself (skipped where it isn't installed): the launcher's stats part makes the
    stats file and runs no change; a run on it, its clean run skipped, gives every change the
    outcome mutmut's own run gives it. Fails when a mutmut changes what the launcher stands on."""
    pytest.importorskip("mutmut")
    from importlib.metadata import version

    launch = _launcher()
    if version("mutmut") != launch.PINNED:
        pytest.skip(f"mutmut {version('mutmut')}, not the pinned {launch.PINNED}")

    def project(where):
        write(where / "pyproject.toml", '[project]\nname = "pkg"\nversion = "0"\n\n'
              '[tool.mutmut]\nsource_paths = ["src"]\nprocess_isolation = "forkserver"\n'
              'also_copy = ["tests"]\n')  # fmt: skip
        write(where / "src" / "pkg" / "__init__.py", "")
        write(where / "src" / "pkg" / "calc.py", REAL_MUTMUT)
        write(where / "tests" / "test_calc.py", REAL_TESTS)
        return where

    def outcomes(where):
        return {k: v for m in (where / "mutants").rglob("*.meta")
                for k, v in json.loads(m.read_text())["exit_code_by_key"].items()}  # fmt: skip

    env = {k: v for k, v in os.environ.items() if not k.startswith(("MUTANT", "PYTEST"))}
    env["PYTHONPATH"] = str(mutate.PLUGINS)

    def mutmut(where, *argv):
        cmd = [sys.executable, "-c", "import sys; from mutmut.__main__ import cli; cli()", *argv]
        if argv[0] in ("stats", "run-on"):
            cmd = [sys.executable, str(mutate.LAUNCH), argv[0].removesuffix("-on"), *argv[1:]]
        r = subprocess.run(cmd, cwd=where, env=env, capture_output=True, text=True, timeout=300)  # noqa: S603
        assert r.returncode == 0, r.stdout + r.stderr
        return r.stdout + r.stderr

    own = project(tmp_path / "own")
    mutmut(own, "run", "--max-children", "2")
    staged = project(tmp_path / "staged")
    said = mutmut(staged, "stats", "--max-children", "2")
    assert "stats made" in said
    assert set(outcomes(staged).values()) == {None}, "no change run"
    made = json.loads((staged / "mutants" / "mutmut-stats.json").read_text())
    assert sorted(made["tests_by_mangled_function_name"]["pkg.calc.x_label"]) == [
        "tests/test_calc.py::test_negative", "tests/test_calc.py::test_zero"]  # fmt: skip
    laid = project(tmp_path / "laid")
    merged = mutate.merged_stats([staged / "mutants" / "mutmut-stats.json"])
    write(laid / "mutants" / "mutmut-stats.json", json.dumps(merged))
    said = mutmut(laid, "run-on", "--max-children", "2")
    assert "clean run skipped" in said and "Running stats" not in said
    assert outcomes(laid) == outcomes(own) and None not in outcomes(own).values()


# ---- a change's tests, by its lines -----------------------------------------------------------

LINED = """\
import functools


def total(xs, start=0):
    out = start
    for x in xs:
        if (x >
                10):
            out += x * 2
        else:
            out += x
    return out


@functools.cache
def square(n):
    return n * n


class Span:
    @property
    def size(self):
        try:
            return len(
                self.parts,
            )
        except (TypeError,
                AttributeError):
            return 0
        finally:
            pass
"""


def test_a_changes_lines_are_its_statements_whole_and_its_signature_or_a_cache_keep_every_test():
    """A change's lines: each statement it changes, whole (a call over three lines, an `if`'s
    test over two, a handler's types); None, every test of its function, for a change in the
    signature or decorators (run at import), in a cached function, or not found there."""
    span = mutate.changed_span
    assert span(LINED, "total", ["-    out = start", "+    out = None"]) == {5}
    head = [" for x in xs:", "-    if (x >", "+    if (x >=", "             10):"]
    assert span(LINED, "total", head) == {7, 8}
    assert span(LINED, "total", ["-            10):", "+            11):"]) == {7, 8}
    assert span(LINED, "total", ["-        out += x * 2", "+        out = x * 2"]) == {9}
    assert span(LINED, "total", ["-def total(xs, start=0):", "+def total(xs, start=1):"]) is None
    assert span(LINED, "square", ["-    return n * n", "+    return n / n"]) is None, "cached"
    assert span(LINED, "Span.size", ["-            self.parts,", "+            None,"]) == {
        24, 25, 26}  # fmt: skip
    assert span(LINED, "Span.size", ["-            AttributeError):", "+            None):"]) == {
        27, 28}  # fmt: skip
    assert span(LINED, "Span.size", ["-            return 0", "+            return 1"]) == {29}
    assert span(LINED, "Span.size", ["-    def size(self):", "+    def size(this):"]) is None
    assert span(LINED, "total", ["-    nowhere", "+    here"]) is None
    assert mutate.statement_span(mutate.function_node(LINED, "total").body, 10) == (7, 11), (
        "an else: line, in no part: the whole statement")  # fmt: skip


STATEFUL = """\
_MEMO = {}
_READY = None


def lazy():
    global _READY
    if _READY is None:
        _READY = 1
    return _READY


def memo(k):
    if k not in _MEMO:
        _MEMO[k] = k * 2
    return _MEMO[k]


def deep(k):
    _MEMO.get("x", {})["y"] = k
    return k


def own(k, into):
    seen = {}
    seen[k] = 1
    into.items[k] = seen
    return seen


class Box:
    def put(self, k):
        self.k = k
        return k


def wraps(app):
    held = None
    seen = []

    def inner(m):
        nonlocal held
        held = m
        seen.append(m)
        return app(m)

    return inner(held)


def counter():
    def bump():
        nonlocal total
        total += 1

    bump()
    return 0
"""


def test_a_function_that_keeps_state_between_calls_keeps_every_test():
    """A later test may read what an earlier one's call wrote (a lazy setup, a memo) without
    running the line that wrote it: a `global`, or a store on a name neither a parameter nor
    the function's own local, keeps every test of its function; its own and its parameters'
    stores don't."""
    span = mutate.changed_span
    assert span(STATEFUL, "lazy", ["-        _READY = 1", "+        _READY = 2"]) is None
    assert span(STATEFUL, "memo", ["-    return _MEMO[k]", "+    return None"]) is None
    assert span(STATEFUL, "deep", ["-    return k", "+    return None"]) is None
    assert span(STATEFUL, "own", ["-    return seen", "+    return None"]) == {27}
    assert span(STATEFUL, "Box.put", ["-        return k", "+        return None"]) == {33}
    # A nested function sharing the call's own locals keeps nothing past the call.
    assert span(STATEFUL, "wraps", ["-        seen.append(m)", "+        seen.append(None)"]) == {
        43}  # fmt: skip
    assert span(STATEFUL, "counter", ["-    return 0", "+    return 1"]) is None, "not its own"


def test_the_maps_lines_name_the_tests_that_ran_each_and_set_apart_shared_and_import_lines():
    """A module's lines from its contexts: a test's setup, call or teardown runs a line; a
    shared fixture's (`|shared`), or the import's (no context), is set apart; a test file's
    context alone (an older map's) gives its file and no lines."""
    a, b = "tests/test_a.py::test_one", "tests/test_b.py::test_two[x|y]"
    files, lines = mutate.module_map({
        1: [""], 3: [f"{a}|setup", f"{b}|call"], 4: [f"{b}|teardown"], 5: [f"{a}|shared"],
        6: [f"{a}|call", f"{b}|call"]})  # fmt: skip
    assert files == ["tests/test_a.py", "tests/test_b.py"]
    assert lines == {"tests": [a, b], "lines": {"3": [0, 1], "4": [1], "6": [0, 1]},
                     "shared": [1, 5]}  # fmt: skip
    files, lines = mutate.module_map({1: ["tests/test_a.py", ""], 2: ["tests/test_b.py"]})
    assert files == ["tests/test_a.py", "tests/test_b.py"] and lines is None
    mapped = {**lines_of({"tests": [a, b], "lines": {"5": [0], "9": [1]}, "shared": [7]})}
    assert mutate.tests_by_lines(LINED, "total", ["-    out = start", "+    out = 1"], mapped) == {
        a}  # fmt: skip
    assert mutate.tests_by_lines(LINED, "total", ["-        out += x * 2", "+        out = 0"],
                                 mapped) == {b}  # fmt: skip
    assert mutate.tests_by_lines(LINED, "total", ["-    return out", "+    return None"],
                                 mapped) == set(), "no test runs it"  # fmt: skip
    shared = {**mapped, "shared": {9}}
    assert mutate.tests_by_lines(LINED, "total", ["-        out += x * 2", "+        out = 0"],
                                 shared) is None, "a shared fixture's line"  # fmt: skip


def lines_of(got):
    return {**got, "shared": set(got["shared"])}


def test_the_map_keeps_each_modules_lines_every_test_it_measured_and_those_whose_path_varies():
    coverage = pytest.importorskip("coverage")
    module = str(mutate.PROJECT / "src" / "pkg" / "money.py")
    mutate.TESTMAP.mkdir(parents=True)
    a, b = "tests/test_money.py::test_a", "tests/test_ledger.py::test_b"
    for part, ctx in enumerate([f"{a}|call", f"{b}|setup"]):
        data = coverage.CoverageData(basename=str(mutate.TESTMAP / ".coverage"), suffix=f"p{part}")
        data.set_context(ctx)
        data.add_lines({module: [2, part + 3]})
        data.write()
    write(mutate.TESTMAP / "varies-1.txt", f"{a}\n")
    write(mutate.TESTMAP / "varies-2.txt", "")
    assert mutate.testmap(None) == 0
    assert json.loads((mutate.TESTMAP / "map.json").read_text()) == {
        "pkg/money.py": ["tests/test_ledger.py", "tests/test_money.py"]}  # fmt: skip
    got = json.loads((mutate.TESTMAP / "lines" / "pkg" / "money.py.json").read_text())
    tests = got["tests"]
    assert {x: sorted(tests[i] for i in ix) for x, ix in got["lines"].items()} == {
        "2": sorted([a, b]), "3": [a], "4": [b]}  # fmt: skip
    assert json.loads((mutate.TESTMAP / "lines" / "_known.json").read_text()) == {
        "known": sorted([a, b]), "varies": [a]}  # fmt: skip


def test_the_test_maps_plugin_measures_each_test_and_a_shared_fixture_apart(tmp_path):
    """The plugin under coverage: a test's setup, call and teardown each a context of its own;
    a session fixture's setup as shared, the test it was made for named; Hypothesis's tests
    named as varying."""
    coverage = pytest.importorskip("coverage")
    pytest.importorskip("hypothesis")
    d = tmp_path / "p"
    write(d / "src" / "lib.py", "def made():\n    return 1\n\n\ndef used(n):\n    return n + 1\n")
    write(d / "tests" / "conftest.py", "import pytest\nfrom lib import made\n\n\n"
          "@pytest.fixture(scope='session')\ndef thing():\n    return made()\n")  # fmt: skip
    write(d / "tests" / "test_t.py", "from hypothesis import given, strategies as st\n"
          "from lib import used\n\n\ndef test_one(thing):\n    assert used(thing) == 2\n\n\n"
          "@given(st.integers())\ndef test_any(n):\n    assert used(n) == n + 1\n")  # fmt: skip
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(mutate.PLUGINS), str(d / "src")]),
           "COVERAGE_FILE": str(d / ".coverage"), "MUTATION_VARIES": str(d / "varies.txt"),
           "COVERAGE_CORE": "ctrace"}  # as testrun runs it: a line in every context it ran in
    cmd = [sys.executable, "-m", "coverage", "run", "--source", str(d / "src"), "-m", "pytest",
           "-q", "-p", "no:randomly", "-p", "no:cacheprovider", "-p", "mutation_testmap", "tests"]
    r = subprocess.run(cmd, cwd=d, env=env, capture_output=True, text=True, timeout=120)  # noqa: S603
    assert r.returncode == 0, r.stdout + r.stderr
    data = coverage.CoverageData(basename=str(d / ".coverage"))
    data.read()
    by_line = data.contexts_by_lineno(str(d / "src" / "lib.py"))
    one, any_ = "tests/test_t.py::test_one", "tests/test_t.py::test_any"
    assert set(by_line[2]) == {f"{one}|shared"}
    assert set(by_line[6]) == {f"{one}|call", f"{any_}|call"}
    assert (d / "varies.txt").read_text() == f"{any_}\n"


def test_a_changes_session_keeps_only_the_tests_of_its_lines_and_any_the_map_never_measured(
    tmp_path,
):
    tests = "".join(f"def test_{x}():\n    pass\n\n\n" for x in "abcd")
    lines = tmp_path / "lines"
    write(lines / "_known.json", json.dumps({"known": [T + x for x in "abc"], "varies": []}))
    write(lines / f"{CHANGE}.json", json.dumps({"keep": [T + "b"]}))
    write(lines / "pkg.money.x_total__mutmut_3.json", json.dumps({"keep": []}))

    def ran(change, folder=lines):
        r = _session(tmp_path, tests, change, "-rA", MUTATION_LINES=str(folder))
        return r.returncode, sorted(x.split("::")[1] for x in r.stdout.splitlines()
                                    if x.startswith("PASSED "))  # fmt: skip

    assert ran(CHANGE) == (0, ["test_b", "test_d"]), "d: not measured, kept"
    assert ran("pkg.money.x_total__mutmut_9") == (0, ["test_a", "test_b", "test_c", "test_d"])
    write(lines / "_known.json", json.dumps({"known": [T + x for x in "abcd"], "varies": []}))
    assert ran("pkg.money.x_total__mutmut_3") == (5, []), "none left: no tests"
    write(lines / "_known.json", "not json")
    assert ran("pkg.money.x_total__mutmut_3")[1] == ["test_a", "test_b", "test_c", "test_d"]
    assert ran("stats")[1] == ["test_a", "test_b", "test_c", "test_d"], "not a change's session"


def test_a_run_given_a_map_with_lines_writes_each_changes_tests_where_its_session_reads_them(
    proj, stand_ins, monkeypatch, capsys
):
    """Each change of the run's modules (of those it chose) gets the tests that ran its lines,
    with those whose path varies; a change whose lines can't decide gets no file (every test of
    its function); its sessions read the folder."""
    write(proj / "app" / "src" / "pkg" / "money.py", LINED)
    commit(proj)
    names = {f"pkg.money.x_total__mutmut_{i}": d for i, d in enumerate([
        ["-    out = start", "+    out = None"], ["-        out += x * 2", "+        out = 0"],
        ["-def total(xs, start=0):", "+def total(xs, start=1):"]], 1)}  # fmt: skip
    diffs = {n: "--- a\n+++ b\n@@ -1 +1 @@\n" + "\n".join(d) for n, d in names.items()}
    monkeypatch.setenv("FAKE_CHANGES", json.dumps({"src/pkg/money.py": list(names)}))
    monkeypatch.setenv("FAKE_DIFFS", json.dumps(diffs))
    a, v = "tests/test_money.py::test_a", "tests/test_money.py::test_v"
    folder = proj / "map" / "lines"
    write(proj / "map" / "map.json", json.dumps({"pkg/money.py": ["tests/test_money.py"]}))
    write(folder / "_known.json", json.dumps({"known": [a, v], "varies": [v]}))
    write(folder / "pkg" / "money.py.json", json.dumps({"tests": [a], "lines": {"5": [0]},
                                                         "shared": []}))  # fmt: skip
    mutate.make_tree()
    args = argparse.Namespace(map=str(proj / "map" / "map.json"), modules=["pkg/money.py"],
                              only=None, only_file=None)  # fmt: skip
    mutate.lay_in_lines(args, ["tests/test_money.py"], [])
    assert args.lines == mutate.WORK / "lines"
    kept = {p.stem: json.loads(p.read_text()) for p in args.lines.glob("pkg.*.json")}
    assert kept == {"pkg.money.x_total__mutmut_1": {"keep": [a, v]},
                    "pkg.money.x_total__mutmut_2": {"keep": [v]}}  # fmt: skip
    assert "tests by line: 1 every test of its function, 1 no test runs its lines, 1 the tests " \
           "of its lines" in capsys.readouterr().out  # fmt: skip
    assert mutate.change_env(args)["MUTATION_LINES"] == str(args.lines)
    args.only = ["pkg.money.x_total__mutmut_2"]
    mutate.lay_in_lines(args, ["tests/test_money.py"], [])
    assert [p.stem for p in args.lines.glob("pkg.*.json")] == ["pkg.money.x_total__mutmut_2"]
    args.map = None
    mutate.lay_in_lines(args, ["tests/test_money.py"], [])
    assert args.lines is None and not (mutate.WORK / "lines").exists()


def test_a_stats_part_drops_a_test_that_fails_in_mutants_alone_searching_only_its_part(
    failing, stand_ins, monkeypatch, capsys
):
    """A test that fails in a stats part's session is found as a run finds it, every test of the
    part run on past a failure, with the part's variable set (the project's tests keep their part,
    not all of them); dropped, it is named in the part's drops and the part goes on."""
    tests = failing / "app" / "tests"
    (tests / "test_clean_only.py").unlink()
    (tests / "test_wrong.py").unlink()
    commit(failing)
    write(failing / "mutation.toml", CONFIG + '\n[ci]\npart_env = "FAKE_PART"\n')
    mutate.setup(failing / "mutation.toml")
    searched = []
    real = mutate.reported

    def seen(what, args, cwd, python, env):
        searched.append((what, cwd, env.get("FAKE_PART")))
        return real(what, args, cwd, python, env)

    monkeypatch.setattr(mutate, "reported", seen)
    out = failing / "parts"
    got = mutate.main(["stats", "--part", "1/2", "--out", str(out), "--worker-limit", "-1"])
    said = capsys.readouterr().out
    assert got == 0, said
    test = "tests/test_mutants_only.py::test_beside"
    assert f"dropped {test}: it fails in mutants/ and passes on the tree" in said
    assert ("tests", mutate.MUTANTS, "1/2") in searched, "the search keeps the part's tests"
    meta = json.loads((out / "part-1.meta.json").read_text())
    assert list(meta["failing"]) == [test] and meta["uncollected"] == {}


# ---- text nothing reads ------------------------------------------------------------------------


def _unread():
    sys.path.insert(0, str(mutate.PLUGINS))
    try:
        import mutation_unread
    finally:
        sys.path.remove(str(mutate.PLUGINS))
    return mutation_unread


RULE = {"keywords": ["unscoped"],
        "calls": ["log.debug", "log.info", "log.warning", "log.error", "log.exception"]}  # fmt: skip

UNREAD_ORIG = """\
def x_f__mutmut_orig(db, n):
    rows = db.read(n, unscoped="alerts: evaluate")
    log.info("read %s rows", len(rows))
    self.log.warning(f"few rows: {n}")
    db.keep(n, reason="kept")
    return n == "all"
"""


@pytest.mark.parametrize(
    ("old", "new", "dropped"),
    [
        ('unscoped="alerts: evaluate"', 'unscoped="XXalerts: evaluateXX"', True),  # a reason
        ('unscoped="alerts: evaluate"', 'unscoped="ALERTS: EVALUATE"', True),
        ('"read %s rows"', '"XXread %s rowsXX"', True),  # a log's message
        ('f"few rows: {n}"', 'f"FEW ROWS: {n}"', True),  # a method's logger, an f-string's text
        ('unscoped="alerts: evaluate"', "unscoped=None", False),  # not text: the reason gone
        ('reason="kept"', 'reason="XXkeptXX"', False),  # a keyword the rule doesn't name
        ('n == "all"', 'n == "XXallXX"', False),  # text the code reads
        ("len(rows))", "len(None))", True),  # a log's value: a diagnostic's too
        ('"read %s rows", len(rows)', '"read %s rows", ', True),  # an argument gone
        ('"read %s rows", len', '"read %s rows", exc_info=True, extra={"n": 1}, x=len', True),
        ('f"few rows: {n}"', 'f"few rows: {n + 1}"', True),
        ("self.log.warning(", "self.log.error(", False),  # another call, not its arguments
        ("log.info(", "print(", False),
    ],
)
def test_a_change_only_to_text_nothing_reads_is_told_apart_from_any_other(old, new, dropped):
    unread = _unread()
    mutant = UNREAD_ORIG.replace("x_f__mutmut_orig", "x_f__mutmut_1")
    assert old in mutant
    mutant = mutant.replace(old, new, 1)
    got = unread.unread_in(UNREAD_ORIG + "\n" + mutant, ["pkg.m.x_f__mutmut_1"], RULE)
    assert got == (["pkg.m.x_f__mutmut_1"] if dropped else [])


def test_text_nothing_reads_needs_a_rule_and_a_change_of_text_and_a_calls_name_or_its_tail():
    unread = _unread()
    import ast

    call = ast.parse("self.log.info('x')").body[0].value
    assert unread.is_unread_call(call.func, ["log.info"])
    assert not unread.is_unread_call(call.func, ["log.warning"])
    assert not unread.is_unread_call(ast.parse("f()('x')").body[0].value.func, ["*"])
    same = UNREAD_ORIG.replace("x_f__mutmut_orig", "x_f__mutmut_1")
    assert unread.unread_in(UNREAD_ORIG + "\n" + same, ["pkg.m.x_f__mutmut_1"], RULE) == [], (
        "no difference is no change to text"
    )
    assert unread.unread_in("def (:", ["pkg.m.x_f__mutmut_1"], RULE) == []
    for given in ("", "null", "{}", '{"keywords": []}', "not json", "[1]"):
        os.environ["MUTATION_UNREAD"] = given
        try:
            assert unread.rule_from_env() is None, given
        finally:
            del os.environ["MUTATION_UNREAD"]


def test_dropping_takes_the_changes_out_of_mutmuts_meta_files_and_names_them(tmp_path):
    unread = _unread()
    mutants = tmp_path / "mutants"
    module = mutants / "src" / "pkg" / "m.py"
    mutated = UNREAD_ORIG.replace("x_f__mutmut_orig", "x_f__mutmut_1").replace(
        '"read %s rows"', '"XXread %s rowsXX"')  # fmt: skip
    kept = UNREAD_ORIG.replace("x_f__mutmut_orig", "x_f__mutmut_2").replace('"all"', '"XXallXX"')
    write(module, "class C:\n    pass\n\n" + UNREAD_ORIG + "\n" + mutated + "\n" + kept)
    keys = {"pkg.m.x_f__mutmut_1": None, "pkg.m.x_f__mutmut_2": None}
    write(module.with_name("m.py.meta"), json.dumps({
        "exit_code_by_key": keys, "durations_by_key": {}, "hash_by_function_name": {},
        "estimated_durations_by_key": {"pkg.m.x_f__mutmut_1": 1.0}}))  # fmt: skip
    assert unread.drop(mutants, None) == set(), "no rule, nothing dropped"
    assert unread.drop(mutants, RULE) == {"pkg.m.x_f__mutmut_1"}
    data = json.loads(module.with_name("m.py.meta").read_text())
    assert data["exit_code_by_key"] == {"pkg.m.x_f__mutmut_2": None}
    assert data["estimated_durations_by_key"] == {}
    assert (mutants / "unread.txt").read_text() == "pkg.m.x_f__mutmut_1\n"
    assert unread.drop(mutants, RULE) == {"pkg.m.x_f__mutmut_1"}, "and again, from its list"


def test_the_config_sets_the_text_nothing_reads_and_every_run_then_goes_through_the_launcher(proj):
    whole = argparse.Namespace(only=None, only_file=None, workers=4)
    assert mutate.UNREAD is None and mutate.unread_env() == {}
    write(proj / "mutation.toml", CONFIG + '\n[unread_text]\nkeywords = ["unscoped"]\n'
          'calls = ["log.info"]\n')  # fmt: skip
    mutate.setup(proj / "mutation.toml")
    assert mutate.UNREAD == {"keywords": ["unscoped"], "calls": ["log.info"]}
    assert json.loads(mutate.unread_env()["MUTATION_UNREAD"]) == mutate.UNREAD
    assert mutate.mutmut_command(whole)[1:3] == [str(mutate.LAUNCH), "full"]
    laid = argparse.Namespace(only=None, only_file=None, workers=4, launch="run")
    assert mutate.mutmut_command(laid)[2] == "run"
    assert mutate.change_env(whole)["MUTATION_UNREAD"] == mutate.unread_env()["MUTATION_UNREAD"]
    write(proj / "mutation.toml", CONFIG + '\n[unread_text]\nwords = ["x"]\n')
    with pytest.raises(mutate.Refused, match="unread_text.words"):
        mutate.setup(proj / "mutation.toml")


def test_the_changes_a_job_dropped_as_unread_are_in_no_outcome_its_export_and_gathers_alike(
    proj, tmp_path, monkeypatch
):
    """`export` keeps the job's unread.txt; its names are left out of every merge, an earlier
    run's outcome of one (a job made before the rule) too: not survivors, in no total."""
    monkeypatch.setattr(mutate, "_mutmut_pids", list)
    meta(mutate.MUTANTS / "src", "pkg/money.py", [1, 0])
    write(mutate.MUTANTS / "unread.txt", "pkg.money.py.x_f__mutmut_3\n")
    out = tmp_path / "kept"
    assert mutate.main(["export", str(out), "--name", "core-1.r1-1", "--area", "core",
                        "--modules", "pkg/money.py"]) == 0  # fmt: skip
    assert (out / "unread.txt").read_text() == "pkg.money.py.x_f__mutmut_3\n"
    before = _job("1", "core-1", "core", "pkg/money.py", [1, 0, 0, None])
    got = mutate.merged([before, out])["pkg/money.py"]
    assert "pkg.money.py.x_f__mutmut_3" not in got and got["pkg.money.py.x_f__mutmut_4"] is None
    by_file, survivors = mutate.outcomes_of([before, out])
    assert survivors == ["pkg.money.py.x_f__mutmut_2"]
    assert mutate.counts(by_file)["survived"] == 1 and sum(by_file["pkg/money.py"].values()) == 3


def test_a_job_made_before_the_rule_gets_its_unread_changes_from_mutmuts_of_head(
    proj, monkeypatch
):
    """Where HEAD's code is what the job ran; a job with a module changed since keeps none."""
    monkeypatch.setattr(mutate, "UNREAD", RULE)
    same = _job("1", "core-1", "core", "pkg/money.py", [1, 0])
    moved = _job("1", "core-2", "core", "pkg/ledger/post.py", [0])
    at_head = {"pkg/money.py": "aaa", "pkg/ledger/post.py": "new"}
    monkeypatch.setattr(mutate, "head_blobs", lambda: at_head)
    monkeypatch.setattr(mutate, "contents", lambda dirs: ({"pkg/money.py": "aaa",
                                                           "pkg/ledger/post.py": "old"}, []))  # fmt: skip
    made = []
    monkeypatch.setattr(mutate, "make_tree", lambda: None)
    monkeypatch.setattr(mutate, "configure", lambda modules, tests: made.append(modules))

    def shown(names, generate=False):
        write(mutate.MUTANTS / "unread.txt", "pkg.money.py.x_f__mutmut_2\n")
        return {}

    monkeypatch.setattr(mutate, "shown", shown)
    mutate.unread_at_head([same, moved])
    assert made == [["pkg/money.py"]]
    assert (same / "unread.txt").read_text() == "pkg.money.py.x_f__mutmut_2\n"
    assert not (moved / "unread.txt").exists()
    made.clear()
    mutate.unread_at_head([same])
    assert made == [], "a job with its list keeps it"


UNREAD_REAL = """\
import logging

log = logging.getLogger("pkg")


def read(rows, n):
    picked = [r for r in rows if r > n]
    log.info("picked %s of %s", len(picked), len(rows))
    return fetch(picked, unscoped="calc: rows past n")


def fetch(rows, unscoped=None):
    return rows
"""

UNREAD_TESTS = """\
from pkg.calc import read


def test_read():
    assert read([1, 5, 9], 4) == [5, 9]
"""


def test_with_the_real_mutmut_the_changes_to_text_nothing_reads_are_never_run_nor_counted(
    tmp_path,
):
    """mutmut itself (skipped where it isn't installed): through the launcher with the rule,
    the changes to the log call's arguments and the read's reason are gone from mutants/ before any
    runs, named in unread.txt; every other change has its outcome, as mutmut's own run gives it;
    and a run naming only dropped changes runs nothing."""
    pytest.importorskip("mutmut")
    from importlib.metadata import version

    launch = _launcher()
    if version("mutmut") != launch.PINNED:
        pytest.skip(f"mutmut {version('mutmut')}, not the pinned {launch.PINNED}")

    def project(where):
        write(where / "pyproject.toml", '[project]\nname = "pkg"\nversion = "0"\n\n'
              '[tool.mutmut]\nsource_paths = ["src"]\nprocess_isolation = "forkserver"\n'
              'also_copy = ["tests"]\n')  # fmt: skip
        write(where / "src" / "pkg" / "__init__.py", "")
        write(where / "src" / "pkg" / "calc.py", UNREAD_REAL)
        write(where / "tests" / "test_calc.py", UNREAD_TESTS)
        return where

    def outcomes(where):
        return {k: v for m in (where / "mutants").rglob("*.meta")
                for k, v in json.loads(m.read_text())["exit_code_by_key"].items()}  # fmt: skip

    env = {k: v for k, v in os.environ.items() if not k.startswith(("MUTANT", "PYTEST"))}
    env["PYTHONPATH"] = str(mutate.PLUGINS)

    def run(where, *argv, rule=None):
        cmd = [sys.executable, "-c", "import sys; from mutmut.__main__ import cli; cli()", *argv]
        if rule is not None:
            cmd = [sys.executable, str(mutate.LAUNCH), "full", *argv[1:]]
        r = subprocess.run(cmd, cwd=where, env={**env, "MUTATION_UNREAD": json.dumps(rule)},  # noqa: S603
                           capture_output=True, text=True, timeout=300)  # fmt: skip
        assert r.returncode == 0, r.stdout + r.stderr
        return r.stdout + r.stderr

    own = project(tmp_path / "own")
    run(own, "run", "--max-children", "2")
    ruled = project(tmp_path / "ruled")
    said = run(ruled, "run", "--max-children", "2", rule=RULE)
    gone = set((ruled / "mutants" / "unread.txt").read_text().split())
    assert gone and f"{len(gone)} changes to text nothing reads not generated" in said
    shown = {n: launch_diff(own, n) for n in gone}
    for name, diff in shown.items():
        changed = [x for x in diff.splitlines() if x[:1] in "+-" and x[:3] not in ("+++", "---")]
        assert changed and all("log.info(" in x or "calc: rows past n" in x.lower()
                   for x in changed), (name, diff)  # fmt: skip
    assert any("len(" in x and "None" in x for n in gone for x in shown[n].splitlines()
               if x.startswith("+")), "a log's value, not only its message"  # fmt: skip
    assert set(outcomes(ruled)) == set(outcomes(own)) - gone
    assert outcomes(ruled) == {k: v for k, v in outcomes(own).items() if k not in gone}
    assert None not in outcomes(ruled).values()
    again = project(tmp_path / "again")
    said = run(again, "run", "--max-children", "2", *sorted(gone)[:2], rule=RULE)
    assert "every change named is to text nothing reads: nothing to run" in said


def launch_diff(where, name):
    """mutmut's diff of a change, in a project it ran in."""
    cmd = [sys.executable, "-c", "import sys; from mutmut.__main__ import cli; cli()", "show", name]
    r = subprocess.run(cmd, cwd=where, capture_output=True, text=True, timeout=60)  # noqa: S603
    return r.stdout


# ---- a flat layout ----------------------------------------------------------------------------

FLAT_CONFIG = """\
command = "tools/mutate"
project = "lib"
layout = "flat"
package = "calc"
tests = "."
also_copy = ["cases.json"]
scratch = ".dev"
records = "records"
install = [["fake-install"]]

[areas]
default = "calc"
"""

CALC = "def double(n):\n    return n * 2\n"

TEST_CALC = """\
import json
from pathlib import Path

from calc import double

CASES = json.loads((Path(__file__).parent / "cases.json").read_text())


def test_double():
    assert [double(n) for n, _ in CASES] == [m for _, m in CASES]
"""

# mutmut over a flat project, by the settings the run wrote alone: it copies its `source_paths`
# and `also_copy` into mutants/, puts mutants/ ahead on the path as mutmut does, runs the tests it
# was given there once, and gives each module of `only_mutate` two changes, named as mutmut names
# them from the module's path, one killed and one a survivor.
FLAT_MUTMUT = rf"""
import json, os, shutil, subprocess, sys, tomllib
from pathlib import Path
open(os.environ["FAKE_LOG"], "a").write("mutmut " + " ".join(sys.argv[1:]) + "\n")
settings = tomllib.loads(Path("pyproject.toml").read_text())["tool"]["mutmut"]
for part in [*settings["source_paths"], *settings["also_copy"]]:
    at = Path("mutants") / part
    at.parent.mkdir(parents=True, exist_ok=True)
    if Path(part).is_dir():
        shutil.copytree(part, at, dirs_exist_ok=True)
    else:
        shutil.copy2(part, at)
path = os.pathsep.join([str(Path("mutants").resolve()), os.environ.get("PYTHONPATH", "")])
cmd = [{sys.executable!r}, "-m", "pytest", "--rootdir=.", "--tb=native", "-x", "-q",
       *settings["pytest_add_cli_args_test_selection"], *settings["pytest_add_cli_args"]]
r = subprocess.run(cmd, cwd="mutants", env={{**os.environ, "MUTANT_UNDER_TEST": "", "PYTHONPATH": path}},
                   capture_output=True, text=True)
if r.returncode:
    print(r.stdout + r.stderr + "Failed to run clean test")
    sys.exit(1)
for module in settings["only_mutate"]:
    name = module.removesuffix(".py").replace("/", ".").removeprefix("src.") + ".x_double__mutmut_"
    Path(f"mutants/{{module}}.meta").write_text(
        json.dumps({{"exit_code_by_key": {{name + "1": 1, name + "2": 0}}}}))
print("2/2  done")
"""


@pytest.fixture
def flat(proj, monkeypatch):
    """A flat project in the repository, committed, its config set up: lib/calc.py, its test, the
    test's data and a conftest.py beside it, a file that is none of them, and no pyproject.toml."""
    write(proj / "flat.toml", FLAT_CONFIG)
    write(proj / "lib" / "calc.py", CALC)
    write(proj / "lib" / "test_calc.py", TEST_CALC)
    write(proj / "lib" / "conftest.py", "")
    write(proj / "lib" / "cases.json", "[[1, 2], [3, 6]]\n")
    write(proj / "lib" / "notes.py", "NOTES = 1\n")
    commit(proj)
    monkeypatch.setenv("PYTHONPATH", str(proj / "lib"))
    mutate.setup(proj / "flat.toml")
    return proj


def test_the_layout_is_src_and_tests_unless_the_config_says_flat(proj, flat):
    assert (mutate.SOURCE_DIR, mutate.TESTS_DIR, mutate.ALSO_COPY) == ("", "", ["cases.json"])
    assert mutate.src_path("calc.py") == "calc.py" and mutate.repo_path("calc.py") == "lib/calc.py"
    assert mutate.mutants_src() == mutate.MUTANTS == mutate.TREE / "lib" / "mutants"
    mutate.setup(proj / "mutation.toml")
    assert (mutate.SOURCE_DIR, mutate.TESTS_DIR, mutate.ALSO_COPY) == ("src", "tests", [])
    assert mutate.src_path("pkg/money.py") == "src/pkg/money.py"
    assert mutate.module_of("src/pkg/money.py") == "pkg/money.py"
    assert mutate.repo_path("pkg/money.py") == "app/src/pkg/money.py"
    assert mutate.mutants_src() == mutate.MUTANTS / "src"
    assert mutate.source_paths(mutate.PROJECT) == ["src"]
    assert mutate.test_paths(mutate.PROJECT) == ["tests"]
    assert mutate.measured_module("/ci/repo/app/src/pkg/ledger/post.py") == "pkg/ledger/post.py"
    assert mutate.measured_module("/ci/repo/app/tests/test_money.py") is None


def test_a_flat_layout_names_its_modules_and_tests_from_the_project_folder(flat):
    """The code and the tests sit in the project folder itself: a module and a test file are
    named by their paths from there, and what the tests read is theirs too."""
    assert mutate.project_modules() == {"calc.py": 2}
    assert [mutate.test_name(f) for f in mutate.fast_tests()] == ["test_calc.py"]
    assert mutate.tests_for(["calc.py"], ["somewhere/test_more.py"]) == [
        "test_calc.py", "test_more.py"]  # fmt: skip
    assert mutate.under_test(["calc.py"], ["test_calc.py"]) == [
        "lib/calc.py", "lib/test_calc.py", "lib/cases.json"]  # fmt: skip
    assert mutate.under_test(["calc.py"], []) == ["lib/calc.py"]
    # mutmut's code is the package alone, never the folder whole; the tests' files are named
    assert mutate.source_paths(mutate.PROJECT) == ["calc.py"]
    assert mutate.test_paths(mutate.PROJECT) == ["conftest.py", "test_calc.py", "cases.json"]
    assert mutate.is_test_file("test_calc.py")
    assert not mutate.is_test_file("calc.py") and not mutate.is_test_file("deep/test_x.py")
    named = git(flat, "hash-object", "lib/calc.py").stdout.strip()
    assert mutate.head_blobs() == {"calc.py": named}
    assert mutate.current(["calc.py"]) == [named]
    assert mutate.area_of("calc.py") == "calc"
    assert mutate.measured_module("/ci/repo/lib/calc.py") == "calc.py"
    assert mutate.measured_module("/ci/repo/lib/test_calc.py") is None
    assert mutate.measured_module("/ci/repo/other/calc.py") is None
    # a module's reaching test files, from the test map's contexts
    files, _ = mutate.module_map({1: ["", "test_calc.py::test_double|call"], 2: ["notes.py"]})
    assert files == ["test_calc.py"]


def test_a_flat_layouts_package_may_be_a_folder_with_its_tests_in_a_folder_of_their_own(flat):
    text = FLAT_CONFIG.replace('package = "calc"', 'package = "deep"').replace('tests = "."\n', "")
    write(flat / "deep.toml", text)
    write(flat / "lib" / "deep" / "__init__.py", "")
    write(flat / "lib" / "deep" / "sums" / "add.py", "def add(a, b):\n    return a + b\n")
    write(flat / "lib" / "tests" / "test_add.py", "from deep.sums.add import add\n")
    commit(flat)
    mutate.setup(flat / "deep.toml")
    assert mutate.project_modules() == {"deep/sums/add.py": 2}
    assert mutate.source_paths(mutate.PROJECT) == ["deep"]
    assert mutate.test_paths(mutate.PROJECT) == ["tests", "cases.json"]
    assert mutate.tests_for(["deep/sums/"], []) == ["tests/test_add.py"]
    assert mutate.area_of("deep/sums/add.py") == "sums"
    assert sorted(mutate.head_blobs()) == ["deep/__init__.py", "deep/sums/add.py"]
    assert mutate.measured_module("/ci/repo/lib/deep/sums/add.py") == "deep/sums/add.py"
    assert mutate.is_test_file("tests/test_add.py") and not mutate.is_test_file("test_add.py")


@pytest.mark.parametrize(
    ("line", "said"),
    [
        ('layout = "lib"\n', r"config\.layout: \"lib\" does not match"),
        ('tests = "../tests"\n', r"config\.tests: a folder in the project folder"),
        ('also_copy = ["/etc/passwd"]\n', r"config\.also_copy\[0\]: a path in the project folder"),
        ('also_copy = ["data", "data"]\n', r"config\.also_copy: has the same item twice"),
    ],
)
def test_a_layout_or_a_path_outside_the_project_folder_is_refused(proj, line, said):
    write(proj / "bad.toml", line + CONFIG)
    with pytest.raises(mutate.Refused, match=said):
        mutate.setup(proj / "bad.toml")


def test_a_run_of_a_flat_project_goes_by_its_layout_from_the_tree_to_its_record(
    flat, stand_ins, tmp_path, monkeypatch, capsys
):
    """`run` on a flat project: mutmut's settings name the package, the test files and what they
    read; the tree's pyproject.toml is made, the project having none; the tests are collected and
    run with mutants/ itself ahead on the path; and the outcomes, the export, the record and
    `stale` all name the module by its path from the project folder."""
    tool(tmp_path / "stand-ins" / "flat-mutmut", FLAT_MUTMUT)
    monkeypatch.setenv("FAKE_MUTMUT", str(tmp_path / "stand-ins" / "flat-mutmut"))
    assert not (flat / "lib" / "pyproject.toml").exists()
    got = mutate.main(["run", "calc.py", "--workers", "2"])
    out = capsys.readouterr().out
    assert got == 0, out
    assert out.startswith("mutating calc.py\nwith 1 test files: test_calc.py\n")
    assert mutate.RUN_DIR == mutate.TREE / "lib"
    settings = tomllib.loads((mutate.RUN_DIR / "pyproject.toml").read_text())["tool"]["mutmut"]
    assert settings["source_paths"] == ["calc.py"] and settings["only_mutate"] == ["calc.py"]
    assert settings["pytest_add_cli_args_test_selection"] == ["test_calc.py"]
    assert settings["also_copy"] == ["conftest.py", "test_calc.py", "cases.json"]
    assert not (flat / "lib" / "pyproject.toml").exists(), "made in the run's tree alone"
    held = sorted(p.name for p in mutate.MUTANTS.iterdir() if p.name != "__pycache__")
    assert held == ["calc.py", "calc.py.meta", "cases.json", "conftest.py", "test_calc.py"]
    # collected before mutmut in mutants/, its code ahead on the path
    log = stand_ins.read_text()
    assert f"{os.pathsep}{mutate.MUTANTS} MUTANT_UNDER_TEST=stats\n" in log
    assert "--collect-only -q --rootdir=. --tb=native test_calc.py " in log
    by_file, _, survivors = mutate.outcomes(mutate.mutants_src())
    assert {f: dict(c) for f, c in by_file.items()} == {"calc.py": {"killed": 1, "survived": 1}}
    assert survivors == ["calc.x_double__mutmut_2"]
    assert "  calc.py " in out and "1 survivors" in out
    # one change by hand, the changed code ahead of the checkout's
    assert mutate.main(["check", survivors[0], "test_calc.py"]) == 0
    assert "not caught" in capsys.readouterr().out
    assert stand_ins.read_text().splitlines()[-1].endswith(
        f"PYTHONPATH={mutate.MUTANTS} MUTANT_UNDER_TEST={survivors[0]}")  # fmt: skip
    # kept, recorded, and current
    kept = mutate.SCRATCH / "kept"
    assert mutate.main(["export", str(kept), "--name", "calc-1", "--area", "calc",
                        "--modules", "calc.py"]) == 0  # fmt: skip
    assert (kept / "src" / "calc.py.meta").exists()
    assert sorted(mutate.outcomes_of([kept])[0]) == ["calc.py"]
    assert mutate.main(["record", "baseline-calc", "--first"]) == 0
    record = json.loads((flat / "records" / "baseline-calc.json").read_text())
    named = git(flat, "hash-object", "lib/calc.py").stdout.strip()
    assert record["modules"] == ["calc.py"] and record["first_content"] == {"calc.py": named}
    capsys.readouterr()
    assert mutate.main(["stale"]) == 0
    assert capsys.readouterr().out == "every module is as its run mutated it\n"
    write(flat / "lib" / "calc.py", CALC + "\n\ndef triple(n):\n    return n * 3\n")
    assert mutate.main(["stale"]) == 0
    assert capsys.readouterr().out == "baseline-calc: changed since its first run: calc.py\n"
    # a run tests what is committed: the module, its tests and what they read
    assert mutate.main(["run", "calc.py"]) == 2
    assert " M lib/calc.py" in capsys.readouterr().err
    git(flat, "checkout", "--", "lib/calc.py")
    write(flat / "lib" / "cases.json", "[[1, 2]]\n")
    assert mutate.main(["run", "calc.py"]) == 2
    assert " M lib/cases.json" in capsys.readouterr().err
