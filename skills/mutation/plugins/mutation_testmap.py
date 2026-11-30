"""The test map (`mutate.py testrun`): a pytest plugin that, under `coverage run`, measures each
test's setup, call and teardown in a context named by its test file, so `mutate.py testmap` can
name the test files that reach each module. A module reached only through a server's API is not
imported by the tests that reach it, so the files that import it are not enough.

    coverage run -m pytest -p mutation_testmap ...
"""

import coverage
import pytest


def _switch(item: pytest.Item) -> None:
    cov = coverage.Coverage.current()
    if cov is not None:
        cov.switch_context(item.nodeid.split("::")[0])


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> None:
    _switch(item)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_call(item: pytest.Item) -> None:
    _switch(item)


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_teardown(item: pytest.Item) -> None:
    _switch(item)
