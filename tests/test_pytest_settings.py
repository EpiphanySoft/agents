"""pytest stays inside this repository: pytest.ini makes this folder pytest's root wherever it is
checked out, and keeps scratch (temp/) out of what a run collects.

    python -m pytest tests/test_pytest_settings.py

Needs pytest, which it runs in small trees that hold a copy of pytest.ini, and once here.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRATCH = "def test_scratch():\n    raise AssertionError('scratch is not the repository\\'s')\n"


def tree(folder):
    """A small checkout: pytest.ini, two test files, and a test file in scratch that fails."""
    for rel, text in (("tests/test_ok.py", "def test_ok():\n    pass\n"),
                      ("skills/a/test_a.py", "def test_a():\n    pass\n"),
                      ("temp/tmp.x/tree/tests/test_scratch.py", SCRATCH),
                      ("skills/a/temp/test_scratch_too.py", SCRATCH)):
        (folder / rel).parent.mkdir(parents=True, exist_ok=True)
        (folder / rel).write_text(text)
    shutil.copy(ROOT / "pytest.ini", folder)
    return folder


def pytest_in(folder, *args):
    env = {k: v for k, v in os.environ.items() if k not in ("PYTEST_ADDOPTS", "PYTEST_CURRENT_TEST")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"  # collecting here imports the skills' scripts: no __pycache__ beside them
    return subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *args],
                          cwd=folder, env=env, capture_output=True, text=True, timeout=300)


def collected(done):
    return sorted(line for line in done.stdout.splitlines() if "::" in line)


def test_a_test_file_under_temp_is_not_collected(tmp_path):
    here = tree(tmp_path / "agents")
    done = pytest_in(here, "--collect-only", "-q")
    assert done.returncode == 0, done.stdout + done.stderr
    assert collected(done) == ["skills/a/test_a.py::test_a", "tests/test_ok.py::test_ok"]
    done = pytest_in(here)
    assert done.returncode == 0 and "2 passed" in done.stdout, done.stdout + done.stderr
    # the setting is what keeps it out: without the file, scratch is collected, and fails
    (here / "pytest.ini").unlink()
    done = pytest_in(here, "--collect-only", "-q")
    assert "temp/tmp.x/tree/tests/test_scratch.py::test_scratch" in collected(done)
    assert "skills/a/temp/test_scratch_too.py::test_scratch" in collected(done)


def test_a_checkout_inside_another_project_reads_none_of_that_projects_settings(tmp_path):
    project = tmp_path / "project"
    here = tree(project / ".claude" / "worktrees" / "agents")
    (project / "pyproject.toml").write_text(
        '[tool.pytest.ini_options]\naddopts = "--an-option-of-the-project-alone"\ntestpaths = ["nowhere"]\n')
    done = pytest_in(here)
    assert done.returncode == 0 and "2 passed" in done.stdout, done.stdout + done.stderr
    assert f"rootdir: {here.resolve()}\nconfigfile: pytest.ini\n" in done.stdout
    # without the file the project's settings are read, here an option pytest refuses
    (here / "pytest.ini").unlink()
    done = pytest_in(here)
    assert done.returncode == 4 and "--an-option-of-the-project-alone" in done.stderr, done.stdout + done.stderr


def test_a_run_here_has_this_folder_as_its_root_and_collects_nothing_in_temp():
    done = pytest_in(ROOT, "--collect-only")
    assert done.returncode == 0, done.stdout + done.stderr
    assert f"rootdir: {ROOT}\nconfigfile: pytest.ini\n" in done.stdout
    assert "<Module test_pytest_settings.py>" in done.stdout and "<Dir temp>" not in done.stdout
