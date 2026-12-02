"""mutmut's own `mutmut run`, started by mutate.py in its tree with the tree's Python (where mutmut
is installed), changed in one of two ways, each pinned to mutmut `PINNED`'s `_run`:

    python mutation_launch.py stats [--max-children N]
    python mutation_launch.py run [--max-children N] [<change>...]

- `stats`: mutmut's generation of its changes and its stats, saved as mutants/mutmut-stats.json,
    then it ends (0), before any clean run or change: one part of a run's stats, made once for
    every job (mutate.py `stats`).
- `run`: mutmut's run over stats laid into mutants/ from a stats stage of the same commit, its
    clean run skipped: the stats session ran the same tests on the same code and stops at the
    first failure, so the clean run would only repeat it.

mutmut's `_run` makes its changes, loads or makes its stats (`collect_or_load_stats`), lists the
changes (`collect_source_file_mutation_data`), runs the clean tests (`runner.run_clean_tests`)
and then the changes. `stats` stops it at the listing; `run` makes the clean run's runner method
answer 0. A mutmut whose version or `_run` differs refuses either (exit 2), since the patch
would no longer mean what it says.
"""

import importlib.metadata
import inspect
import sys

PINNED = "3.8.0"
# What `_run` must hold, in this order, for the patches to stop or skip what they say.
STEPS = ("collect_or_load_stats(", "collect_source_file_mutation_data(",
         "runner.run_clean_tests(")  # fmt: skip
REFUSED = 2


class StatsMade(Exception):
    """Raised where mutmut would list its changes: the stats are saved by then."""


def as_pinned(main) -> str | None:
    """Why the installed mutmut isn't the one the patches are pinned to, or None."""
    version = importlib.metadata.version("mutmut")
    if version != PINNED:
        return f"mutmut {version} is installed; this launcher is pinned to mutmut {PINNED}'s run"
    source = inspect.getsource(main._run)
    at = [source.find(step) for step in STEPS]
    if -1 in at or at != sorted(at):
        return f"mutmut {PINNED}'s _run no longer calls {', '.join(STEPS)} in that order"
    return None


def stats_only(main) -> None:
    """mutmut's run stopped once its stats are made and saved."""

    def stop(**_kw):
        raise StatsMade

    main.collect_source_file_mutation_data = stop


def without_clean_run() -> None:
    """mutmut's clean run answered as passed, without a test run."""
    from mutmut.workers.isolation import ForkServerRunner

    def skipped(self, tests) -> int:
        return 0

    ForkServerRunner.run_clean_tests = skipped


def main(argv: list[str]) -> int:
    if argv[:1] not in (["stats"], ["run"]):
        print("usage: mutation_launch.py stats|run [--max-children N] [<change>...]",
              file=sys.stderr)  # fmt: skip
        return REFUSED
    import mutmut.__main__ as mutmut_main  # the tree's mutmut, as `mutmut run` imports it

    why = as_pinned(mutmut_main)
    if why:
        print(f"refused: {why}; check plugins/mutation_launch.py against it", file=sys.stderr)
        return REFUSED
    if argv[0] == "stats":
        stats_only(mutmut_main)
    else:
        without_clean_run()
        print("mutation_launch: mutmut's clean run skipped, its stats from a stats stage of this "
              "commit", flush=True)  # fmt: skip
    try:
        mutmut_main.cli(["run", *argv[1:]], standalone_mode=False)
    except StatsMade:
        print("    stats made: mutants/mutmut-stats.json")
    except SystemExit as e:  # mutmut's own exit(1) on a failure
        return e.code if isinstance(e.code, int) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
