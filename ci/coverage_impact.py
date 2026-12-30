#!/usr/bin/env python3
"""A pull request's test coverage impact: each area's line and branch coverage before and after,
from the `totals.json` ci/coverage_report.py writes, as the table a pull request's description
ends with (under "Test coverage impact").

    coverage_impact.py --pr N              master's last passing run against the PR's
    coverage_impact.py BASE_RUN HEAD_RUN   two runs of tests.yml, by id
    coverage_impact.py --local [TOTALS]    master's last passing run against a local measure

Before is master's last run of tests.yml that passed, After the pull request's on its head commit,
each read from the `totals.json` in the run's `coverage` artifact (`gh run download`). `--local`
takes After from a `totals.json` made here instead (`ci/coverage_report.py run`, then `report`:
`temp/coverage/totals.json`, the default), for a pull request CI doesn't run on.

When master has no run that passed yet, the section says so ("Before: none yet") and shows the
After figures alone.

A row is an area that moved by MOVE points or more, in lines or in branches, or that is new or
gone; the total, `all`, is always there. Each After figure carries its band's mark (BANDS), and a
Legend line under the table says what they mean. The figures are worked out from the counts,
unrounded. Standard library only; it calls `gh`."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "EpiphanySoft/agents"
WORKFLOW = "tests.yml"
ARTIFACT = "coverage"
TOTALS = "totals.json"
LOCAL = ROOT / "temp" / "coverage" / TOTALS
MOVE = 0.5  # points, in lines or in branches, for an area's row
TOTAL = "all"
BANDS = ((95.0, "⭐"), (80.0, "🟢"), (60.0, "🟡"), (0.0, "🔴"))
LEGEND = "Legend: ⭐ 95% and up, 🟢 80–95%, 🟡 60–80%, 🔴 under 60%."
# what gh says of a workflow the default branch doesn't have (yet): no run of it, not a failure
NO_WORKFLOW = re.compile(r"workflow \S+ not found|could not find any workflows", re.IGNORECASE)


@dataclass(frozen=True)
class Area:
    """An area's reach: lines and branches reached, of how many."""

    lines: int
    of_lines: int
    branches: int
    of_branches: int

    @property
    def line_pct(self) -> float | None:
        return 100 * self.lines / self.of_lines if self.of_lines else None

    @property
    def branch_pct(self) -> float | None:
        return 100 * self.branches / self.of_branches if self.of_branches else None


def areas(totals: dict, where: str = TOTALS) -> dict[str, Area]:
    """Each area of a `totals.json`'s content, in its order, then `all`, their total."""
    try:
        out = {name: Area(int(t["reached"]), int(t["lines"]), int(t["taken"]), int(t["branches"]))
               for name, t in totals.items()}  # fmt: skip
    except (AttributeError, KeyError, TypeError, ValueError):
        raise SystemExit(f"coverage_impact: {where} isn't a {TOTALS} of coverage_report.py") from None
    out[TOTAL] = Area(*(sum(getattr(a, k) for a in out.values())
                        for k in ("lines", "of_lines", "branches", "of_branches")))  # fmt: skip
    return out


def mark(pct: float) -> str:
    """The band's mark of a coverage figure."""
    return next(sign for low, sign in BANDS if pct >= low)


def _pct(p: float | None, marked: bool = False) -> str:
    if p is None:
        return "—"
    return f"{mark(p)} {p:.1f}%" if marked else f"{p:.1f}%"


def _gain(a: float | None, b: float | None) -> str:
    return "—" if a is None or b is None else f"{b - a:+.1f}"


def _moved(a: float | None, b: float | None) -> bool:
    return (a is None) != (b is None) or (a is not None and b is not None and abs(b - a) >= MOVE)


def table(before: dict[str, Area], after: dict[str, Area]) -> str:
    """The impact table: an area that moved by MOVE points or more, a new or gone area, and the
    total always, total last; then the Legend line."""
    names = [n for n in after if n != TOTAL] + [n for n in before if n not in after]
    rows = [
        "| Area | Before (lines / branches) | After (lines / branches) | Gain (lines / branches) |",
        "|---|---|---|---|",
    ]
    for name in names + [TOTAL]:
        a, b = before.get(name), after.get(name)
        al, ab = (a.line_pct, a.branch_pct) if a else (None, None)
        bl, bb = (b.line_pct, b.branch_pct) if b else (None, None)
        if name != TOTAL and not (_moved(al, bl) or _moved(ab, bb)):
            continue
        label = f"**{name}**" if name == TOTAL else name
        rows.append(
            f"| {label} | {_pct(al)} / {_pct(ab)} | {_pct(bl, True)} / {_pct(bb, True)} "
            f"| {_gain(al, bl)} / {_gain(ab, bb)} |"
        )
    return "\n".join(rows) + "\n\n" + LEGEND + "\n"


class GhFailed(Exception):
    """`gh` exited with an error: what was asked, and what it said."""

    def __init__(self, args: list[str], stderr: str):
        super().__init__(f"gh {' '.join(args)}: {stderr.strip()}")
        self.stderr = stderr


Gh = Callable[[list[str]], str]


def gh(args: list[str]) -> str:
    """`gh` with `args`, its output."""
    done = subprocess.run(["gh", *args], capture_output=True, text=True)
    if done.returncode:
        raise GhFailed(args, done.stderr)
    return done.stdout


def head_commit() -> str | None:
    """The commit checked out here, None when git can't say."""
    done = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True)
    return done.stdout.strip() or None if done.returncode == 0 else None


def _passed(gh: Gh, repo: str, filters: list[str]) -> dict[str, str] | None:
    """The newest run of tests.yml under `filters` that passed, None when there is none."""
    try:
        found = json.loads(
            gh(
                [
                    "run",
                    "list",
                    "--repo",
                    repo,
                    "--workflow",
                    WORKFLOW,
                    "--status",
                    "success",
                    "--limit",
                    "1",
                    "--json",
                    "databaseId,headSha",
                    *filters,
                ]
            )  # fmt: skip
        )
    except GhFailed as e:
        if NO_WORKFLOW.search(e.stderr):
            return None
        raise
    return {"id": str(found[0]["databaseId"]), "sha": found[0]["headSha"]} if found else None


def master_run(gh: Gh, repo: str) -> dict[str, str] | None:
    """Master's last run that passed, None when it has none yet."""
    return _passed(gh, repo, ["--branch", "master", "--event", "push"])


def pr_run(gh: Gh, repo: str, pr: int) -> dict[str, str]:
    """The run that passed on the pull request's head commit."""
    sha = json.loads(gh(["pr", "view", str(pr), "--repo", repo, "--json", "headRefOid"]))["headRefOid"]
    run = _passed(gh, repo, ["--commit", sha])
    if run is None:
        raise SystemExit(f"coverage_impact: no {WORKFLOW} run that passed on #{pr}'s head, {sha[:8]}")
    return run


def run_areas(gh: Gh, repo: str, run: str) -> dict[str, Area]:
    """The areas the run measured, from the totals.json in its coverage artifact."""
    with tempfile.TemporaryDirectory() as tmp:
        try:
            gh(["run", "download", run, "--repo", repo, "--name", ARTIFACT, "--dir", tmp])
        except GhFailed as e:
            raise SystemExit(f"coverage_impact: run {run}'s {ARTIFACT} artifact can't be had: {e}") from None
        made = Path(tmp) / TOTALS
        if not made.exists():
            raise SystemExit(f"coverage_impact: run {run}'s {ARTIFACT} artifact has no {TOTALS}")
        return areas(json.loads(made.read_text()), f"run {run}'s {TOTALS}")


def local_areas(path: Path) -> dict[str, Area]:
    """The areas of a totals.json made here."""
    if not path.exists():
        raise SystemExit(f"coverage_impact: no {path}: make it with ci/coverage_report.py run, then report")
    return areas(json.loads(path.read_text()), str(path))


def _of_run(run: dict[str, str]) -> str:
    return f"at {run['sha'][:8]} (run {run['id']})" if run.get("sha") else f"at run {run['id']}"


def _of_local(sha: str | None) -> str:
    return f"at {sha[:8]} (measured locally)" if sha else "as measured locally"


def report(before: tuple[str, dict[str, Area]] | None, after: tuple[str, dict[str, Area]]) -> str:
    """The section a pull request's description ends with: where the figures come from (each a
    (words, areas) pair; `before` None when master has no run yet), the table, the legend."""
    was = f"master {before[0]}" if before else f"none yet (master has no {WORKFLOW} run that passed)"
    return f"Before: {was}. After: this branch {after[0]}.\n\n" + table(before[1] if before else {}, after[1])


def main(argv: list[str] | None = None, gh: Gh = gh, head_commit: Callable[[], str | None] = head_commit) -> int:
    p = argparse.ArgumentParser(prog="coverage_impact.py", description=__doc__.split("\n\n")[0])
    p.add_argument("runs", nargs="*", metavar="RUN", help="the base run and the head run, by id")
    p.add_argument("--pr", type=int, help="the pull request: master's last passing run against its")
    p.add_argument("--local", nargs="?", const=LOCAL, type=Path, metavar="TOTALS",
                   help=f"master's last passing run against a {TOTALS} made here (default: {LOCAL})")  # fmt: skip
    p.add_argument("--repo", default=REPO, help=f"the repository (default: {REPO})")
    a = p.parse_args(argv)
    if (a.pr is not None) + (a.local is not None) + (len(a.runs) == 2) != 1 or len(a.runs) not in (0, 2):
        p.error("give --pr N, or --local, or the base run and the head run")

    def of_run(run: dict[str, str]) -> tuple[str, dict[str, Area]]:
        return _of_run(run), run_areas(gh, a.repo, run["id"])

    try:
        if a.runs:
            before, after = of_run({"id": a.runs[0]}), of_run({"id": a.runs[1]})
        else:
            # After first: a head with no passing run, or no local measure, is said before gh is asked more
            if a.local is not None:
                after = _of_local(head_commit()), local_areas(a.local)
            else:
                after = of_run(pr_run(gh, a.repo, a.pr))
            base = master_run(gh, a.repo)
            before = of_run(base) if base else None
    except GhFailed as e:
        raise SystemExit(f"coverage_impact: {e}") from None
    sys.stdout.write(report(before, after))
    return 0


if __name__ == "__main__":
    sys.exit(main())
