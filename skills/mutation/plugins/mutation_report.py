"""Loaded into the pytest sessions of a mutation run (`-p mutation_report`, from mutate.py's
plugins folder on PYTHONPATH): what failed, written as JSON where the environment says.

- `$MUTATION_COLLECT_FAILED`: each test file that fails to collect, with its error. pytest goes on
    past a collection error unless stopped at the first (`-x`, as mutmut's stats run), so one
    session names every such file.
- `$MUTATION_FAILED`: each test that fails (its setup, call or teardown), with its error, as
    {"mode": ..., "failed": {...}}. Only a session that runs the code unchanged writes it: mutmut's
    stats ("stats"), its clean run ("") or a session outside mutmut (no mode); never a change's
    session, which fails by design when a test catches it, nor mutmut's forced failure ("fail").
"""

import json
import os
from pathlib import Path

_collect: dict[str, str] = {}
_failed: dict[str, str] = {}


def pytest_collectreport(report) -> None:
    if report.failed:
        _collect.setdefault(report.nodeid.split("::")[0], report.longreprtext)


def pytest_runtest_logreport(report) -> None:
    if report.failed:
        _failed.setdefault(report.nodeid, report.longreprtext)


def pytest_sessionfinish(session, exitstatus) -> None:
    out = os.environ.get("MUTATION_COLLECT_FAILED")
    if out:
        Path(out).write_text(json.dumps(_collect))
    out = os.environ.get("MUTATION_FAILED")
    mode = os.environ.get("MUTANT_UNDER_TEST", "")
    if out and mode in ("stats", ""):
        Path(out).write_text(json.dumps({"mode": mode, "failed": _failed}))
