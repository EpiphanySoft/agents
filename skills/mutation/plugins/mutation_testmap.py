"""The test map (`mutate.py testrun`): a pytest plugin that, under `coverage run`, measures each
test's setup, call and teardown in a context of its own, `<test id>|setup` (`|call`,
`|teardown`), and a fixture shared between tests (of any scope but a function's) as
`<test id>|shared`, the test it was made for. So `mutate.py testmap` can name the test files
that reach each module (a module reached only through a server's API is not imported by the
tests that reach it, so the files that import it are not enough), and the tests that run each
line, for a change's tests by its lines: a shared fixture's lines serve later tests too, so they
are told apart. A test whose path varies from run to run (Hypothesis's) is named in
`$MUTATION_VARIES`, one a line.

    coverage run -m pytest -p mutation_testmap ...
"""

import os

import coverage
import pytest

SHARED = "shared"  # mutate.py's SHARED
_now = [""]  # the context in force, to go back to after a shared fixture


def _switch(context: str) -> None:
    cov = coverage.Coverage.current()
    if cov is not None:
        cov.switch_context(context)
    _now[0] = context


def _varies(item: pytest.Item) -> bool:
    return bool(getattr(getattr(item, "obj", None), "is_hypothesis_test", False))


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    out = os.environ.get("MUTATION_VARIES")
    if out and _varies(item):
        fd = os.open(out, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, (item.nodeid + "\n").encode())  # one write, whole beside other workers'
        finally:
            os.close(fd)
    _switch(f"{item.nodeid}|setup")


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_call(item: pytest.Item) -> None:
    _switch(f"{item.nodeid}|call")


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_teardown(item: pytest.Item) -> None:
    _switch(f"{item.nodeid}|teardown")


@pytest.hookimpl(hookwrapper=True)
def pytest_fixture_setup(fixturedef, request):
    if fixturedef.scope == "function":
        yield
        return
    before = _now[0]  # the test's own context: a fixture is set up within a test
    _switch(f"{before.rpartition('|')[0]}|{SHARED}")
    try:
        yield
    finally:
        _switch(before)
