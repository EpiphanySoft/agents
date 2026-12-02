"""Loaded into mutmut's pytest sessions (`-p mutation_change`); it acts in a change's session
alone (`MUTANT_UNDER_TEST` names a change), where mutmut passes the tests that reach the changed
function as an unordered set and stops at the first failure (`-x`).

- **Order**: first the tests that caught another change of the same function (`$MUTATION_CATCHERS`,
    JSON {function: [test, ...]}, the one that caught most first), then the rest fastest first, by
    mutmut's own per-test times (its stats). Only the order changes, never the set or `-x`, so no
    outcome does; a killed change reaches its failing test sooner.
- **Catchers**: a caught change's first failing test, one JSON line {"function", "change", "test"}
    appended to `$MUTATION_CAUGHT`, for the next runs' order.
- **Cap**: a session still running after `$MUTATION_CAP` seconds, or 3 times its tests' measured
    time if that is longer, ends at once with `CAPPED`, which mutate.py counts "not run": a later
    round runs it alone, uncapped. Never a timeout, which counts as caught and would hide a slow
    survivor.
"""

import json
import os
import threading
import time
from pathlib import Path

CAPPED = 38  # no pytest or mutmut code, nor a signal's; mutate.py's CAPPED
FACTOR = 3  # a change's cap is at least this many times its tests' measured time

_started = 0.0
_timer: threading.Timer | None = None
_caught = False


def change() -> str:
    """The change under test, or "" outside a change's session (stats, clean run, forced fail)."""
    name = os.environ.get("MUTANT_UNDER_TEST", "")
    return name if "__mutmut_" in name else ""


def function_of(name: str) -> str:
    """A change's function as mutmut names it (`pkg.money.x_total__mutmut_3`: pkg.money.x_total)."""
    return name.partition("__mutmut_")[0]


def durations() -> dict[str, float]:
    """mutmut's per-test call times: from its state, which a change's session inherits from the
    fork server, or its stats file in mutants/, the session's folder."""
    try:
        from mutmut.state import state

        known = state().duration_by_test
        if known:
            return dict(known)
    except (ImportError, AttributeError):
        pass
    try:
        return json.loads(Path("mutmut-stats.json").read_text())["duration_by_test"]
    except (OSError, ValueError, KeyError):
        return {}


def catchers(function: str) -> list[str]:
    """The tests that caught the function's changes before, the one that caught most first."""
    path = os.environ.get("MUTATION_CATCHERS")
    try:
        return list(json.loads(Path(path).read_text()).get(function, [])) if path else []
    except (OSError, ValueError, AttributeError):
        return []


def order(first: list[str], took: dict[str, float]):
    """The sort key of a test's id: those in `first` first, in its order, then the rest fastest
    first (an unknown time last); a stable sort keeps ties in their own order."""
    rank = {t: i for i, t in enumerate(first)}
    return lambda t: (0, rank[t]) if t in rank else (1, took.get(t, float("inf")))


def cap_for(cap: float, measured: float) -> float:
    """A change's cap: the config's, or `FACTOR` times its tests' measured time if longer."""
    return max(cap, FACTOR * measured)


def stop() -> None:
    """The session ended at once, with the code counted not run; a forked worker's own process."""
    os._exit(CAPPED)


def _arm(seconds: float) -> None:
    global _timer
    if _timer is not None:
        _timer.cancel()
    _timer = threading.Timer(max(0.0, seconds - (time.monotonic() - _started)), stop)
    _timer.daemon = True
    _timer.start()


def _cap() -> float:
    try:
        return float(os.environ.get("MUTATION_CAP") or 0)
    except ValueError:
        return 0.0


def pytest_configure(config) -> None:
    global _started
    _started = time.monotonic()
    if change() and _cap() > 0:
        _arm(_cap())  # from the session's start, collection included


def pytest_collection_modifyitems(session, config, items) -> None:
    name = change()
    if not name:
        return
    took = durations()
    key = order(catchers(function_of(name)), took)
    items.sort(key=lambda item: key(item.nodeid))
    cap = _cap()
    measured = sum(took.get(item.nodeid, 0.0) for item in items)
    if cap > 0 and cap_for(cap, measured) > cap:
        _arm(cap_for(cap, measured))


def pytest_runtest_logreport(report) -> None:
    global _caught
    name = change()
    out = os.environ.get("MUTATION_CAUGHT")
    if not (report.failed and name and out) or _caught:
        return
    _caught = True
    line = json.dumps({"function": function_of(name), "change": name, "test": report.nodeid})
    fd = os.open(out, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, (line + "\n").encode())  # one write, appended whole beside other workers'
    finally:
        os.close(fd)
