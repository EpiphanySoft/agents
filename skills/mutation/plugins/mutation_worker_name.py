"""Loaded into mutmut's pytest sessions (`-p mutation_worker_name`): a change's worker takes the
name `mutmut: <change>`, as mutmut's fork mode names it and its forkserver mode does not, so the
run's memory watch finds each change's worker by its name."""

import os


def pytest_configure(config) -> None:
    name = os.environ.get("MUTANT_UNDER_TEST", "")
    if "__mutmut_" in name:  # not the stats ("stats"), the forced failure ("fail") or the clean run
        title(f"mutmut: {name}")


def title(text: str) -> None:
    """The process's name, by mutmut's own means (the copy's environment installs mutmut)."""
    from mutmut.utils.safe_setproctitle import safe_setproctitle

    safe_setproctitle(text)
