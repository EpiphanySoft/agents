#!/usr/bin/env python3
"""A pull request's test coverage impact: each area's line and branch coverage before and after,
from the `totals.json` ci/coverage_report.py writes, as the table a pull request's description
ends with (under "Test coverage impact").

    coverage_impact.py --pr N              master's last passing run against the PR's
    coverage_impact.py BASE_RUN HEAD_RUN   two runs of the workflow, by id
    coverage_impact.py --local [TOTALS]    master's last passing run against a local measure

Before is master's last run of the workflow that passed, After the pull request's on its head
commit, each read from the `totals.json` in the run's coverage artifact (`gh run download`).
`--local` takes After from a `totals.json` made here instead (`ci/coverage_report.py run`, then
`report`: `temp/coverage/totals.json`, the default), for a pull request CI doesn't run on.

When master has no run that passed yet, the section says so ("Before: none yet") and shows the
After figures alone.

A head whose run passed by the CI shortcut (skills/pr-stack) measured nothing, and keeps no
coverage artifact: `--pr N` then reads the run that tested its tree, which that run's
`tested-tree` artifact names (`run`), through a chain of up to FOLLOWED such runs, and the section
says which run it read. A push to master always runs in full, so nothing is followed there, and
two runs given by id are compared as given.

Any project's: `--repo OWNER/NAME`, `--workflow FILE` and `--artifact NAME` say whose runs are
read, which workflow's, and what the artifact that holds `totals.json` is called there. Without
them they are this repository's, `tests.yml` and `coverage`. The project's own job writes
`totals.json`: for each area its `lines`, `reached`, `branches` and `taken` counts, as
coverage_report.py does.

The table shows the areas the pull request set out to change, moved or not, and what else moved:
- `--area NAME`, once for each, names an area the pull request set out to change. Its row is
  always there, so "unchanged" is said of it and not left to be guessed.
- Any other area has a row when it moved by MOVE points or more, in lines or in branches, or is
  new or gone.
- The total, `all`, is always there, last.
- Groups: an area whose entry in `totals.json` names its `"group"` (a project's server, browser,
  kit) is listed with its group, and each group has a subtotal row under its areas, always there,
  worked out from the counts of all the group's areas. Areas with no group follow, then the one
  total. With no groups there is only the total.

Each After figure carries its band's mark (BANDS), and a Legend line under the table says what
they mean. The figures are worked out from the counts, unrounded. Standard library only; it calls
`gh`."""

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
TREE = "tested-tree"  # skills/pr-stack's artifact: the tree a pull request's run passed on, and a shortcut's `run`
FOLLOWED = 10  # shortcut runs followed, each to the run it matched, before giving up
# what gh says of a run that keeps no artifact of the name asked, or none at all
NO_ARTIFACT = re.compile(r"no artifact matches|no valid artifacts found", re.IGNORECASE)
# what gh says of a workflow the default branch doesn't have (yet): no run of it, not a failure
NO_WORKFLOW = re.compile(r"workflow \S+ not found|could not find any workflows", re.IGNORECASE)


@dataclass(frozen=True)
class Area:
    """An area's reach: lines and branches reached, of how many; and its group, if it names one."""

    lines: int
    of_lines: int
    branches: int
    of_branches: int
    group: str | None = None

    @property
    def line_pct(self) -> float | None:
        return 100 * self.lines / self.of_lines if self.of_lines else None

    @property
    def branch_pct(self) -> float | None:
        return 100 * self.branches / self.of_branches if self.of_branches else None


def _sum(found: list[Area]) -> Area:
    return Area(*(sum(getattr(a, k) for a in found) for k in ("lines", "of_lines", "branches", "of_branches")))


def _group(entry: dict) -> str | None:
    group = entry.get("group")
    if group is not None and (not isinstance(group, str) or not group):
        raise ValueError(group)
    return group


def areas(totals: dict, where: str = TOTALS) -> dict[str, Area]:
    """Each area of a `totals.json`'s content, in its order, then `all`, their total."""
    try:
        out = {name: Area(int(t["reached"]), int(t["lines"]), int(t["taken"]), int(t["branches"]), _group(t))
               for name, t in totals.items()}  # fmt: skip
    except (AttributeError, KeyError, TypeError, ValueError):
        raise SystemExit(f"coverage_impact: {where} isn't a {TOTALS} of coverage_report.py") from None
    # a row's name is its own: an area, a group and the total can't share one
    taken = [name for name in [TOTAL, *subtotals(out)] if name in out] + [g for g in subtotals(out) if g == TOTAL]
    if taken:
        raise SystemExit(f"coverage_impact: {where} names two rows {taken[0]!r} (an area, a group or the total)")
    out[TOTAL] = _sum(list(out.values()))
    return out


def subtotals(found: dict[str, Area]) -> dict[str, Area]:
    """Each group's total, from the counts of its areas, in the order the groups come."""
    by: dict[str, list[Area]] = {}
    for area in found.values():
        if area.group:
            by.setdefault(area.group, []).append(area)
    return {group: _sum(of) for group, of in by.items()}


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


def _row(label: str, a: Area | None, b: Area | None) -> str:
    al, ab = (a.line_pct, a.branch_pct) if a else (None, None)
    bl, bb = (b.line_pct, b.branch_pct) if b else (None, None)
    return f"| {label} | {_pct(al)} / {_pct(ab)} | {_pct(bl, True)} / {_pct(bb, True)} | {_gain(al, bl)} / {_gain(ab, bb)} |"


def table(before: dict[str, Area], after: dict[str, Area], shown: tuple[str, ...] | list[str] = ()) -> str:
    """The impact table: the areas in `shown` (what the pull request set out to change), an area
    that moved by MOVE points or more, and a new or gone area; a group's areas together, with its
    subtotal under them; the total always, last; then the Legend line."""
    names = [n for n in after if n != TOTAL] + [n for n in before if n not in after]
    unknown = [n for n in shown if n not in names]
    if unknown:
        raise SystemExit(f"coverage_impact: no area {unknown[0]!r} in either measure (the areas: {', '.join(names)})")
    group_of = {n: (after[n] if n in after else before[n]).group for n in names}
    was, now = subtotals(before), subtotals(after)

    def listed(n: str) -> bool:
        a, b = before.get(n), after.get(n)
        return (n in shown or _moved(a.line_pct if a else None, b.line_pct if b else None)
                or _moved(a.branch_pct if a else None, b.branch_pct if b else None))  # fmt: skip

    rows = [
        "| Area | Before (lines / branches) | After (lines / branches) | Gain (lines / branches) |",
        "|---|---|---|---|",
    ]
    for group in dict.fromkeys([*now, *was]):
        rows += [_row(n, before.get(n), after.get(n)) for n in names if group_of[n] == group and listed(n)]
        rows.append(_row(f"**{group}**", was.get(group), now.get(group)))
    rows += [_row(n, before.get(n), after.get(n)) for n in names if group_of[n] is None and listed(n)]
    rows.append(_row(f"**{TOTAL}**", before.get(TOTAL), after.get(TOTAL)))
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


@dataclass(frozen=True)
class Project:
    """Whose runs are read: the repository, its workflow, and the artifact that holds totals.json."""

    repo: str = REPO
    workflow: str = WORKFLOW
    artifact: str = ARTIFACT


def _passed(gh: Gh, of: Project, filters: list[str]) -> dict[str, str] | None:
    """The newest run of the workflow under `filters` that passed, None when there is none."""
    try:
        found = json.loads(
            gh(
                [
                    "run",
                    "list",
                    "--repo",
                    of.repo,
                    "--workflow",
                    of.workflow,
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


def master_run(gh: Gh, of: Project) -> dict[str, str] | None:
    """Master's last run that passed, None when it has none yet."""
    return _passed(gh, of, ["--branch", "master", "--event", "push"])


def pr_run(gh: Gh, of: Project, pr: int) -> dict[str, str]:
    """The run that passed on the pull request's head commit."""
    sha = json.loads(gh(["pr", "view", str(pr), "--repo", of.repo, "--json", "headRefOid"]))["headRefOid"]
    run = _passed(gh, of, ["--commit", sha])
    if run is None:
        raise SystemExit(f"coverage_impact: no {of.workflow} run that passed on #{pr}'s head, {sha[:8]}")
    return run


def _matched(gh: Gh, of: Project, run: str) -> str | None:
    """The run whose tree a shortcut run matched: the `run` its tested-tree artifact holds
    (skills/pr-stack, "The CI shortcut"). None where the run kept no such artifact (it failed, or
    its 30 days are over), where the artifact names no run (a full run's), and where what it names
    is no run's id."""
    with tempfile.TemporaryDirectory() as tmp:
        try:
            gh(["run", "download", run, "--repo", of.repo, "--name", TREE, "--dir", tmp])
        except GhFailed as e:
            if NO_ARTIFACT.search(e.stderr):
                return None
            raise
        named = Path(tmp) / "run"
        if not named.is_file():
            return None
        text = named.read_text(encoding="utf-8", errors="replace")[:64].strip()
    return text if text.isascii() and text.isdigit() else None


def run_areas(gh: Gh, of: Project, run: str, follow: bool = False) -> tuple[str, dict[str, Area]]:
    """The run that measured `run`'s tree, and the areas it measured, from the totals.json in its
    coverage artifact: `run` itself, or with `follow`, where it keeps no such artifact (it passed
    by the CI shortcut and measured nothing), the run it matched, through a chain of shortcuts
    FOLLOWED long at most."""
    seen: list[str] = []
    first: GhFailed | None = None  # what gh said of `run` itself
    at = run
    while True:
        with tempfile.TemporaryDirectory() as tmp:
            try:
                gh(["run", "download", at, "--repo", of.repo, "--name", of.artifact, "--dir", tmp])
            except GhFailed as e:
                absent = NO_ARTIFACT.search(e.stderr) is not None
                if first is not None and not absent:
                    raise  # along the chain, anything but "no such artifact" is gh's own failure
                first = first or e
            else:
                made = Path(tmp) / TOTALS
                if not made.exists():
                    raise SystemExit(f"coverage_impact: run {at}'s {of.artifact} artifact has no {TOTALS}")
                return at, areas(json.loads(made.read_text()), f"run {at}'s {TOTALS}")
        seen.append(at)
        matched = _matched(gh, of, at) if follow and absent and len(seen) <= FOLLOWED else None
        if matched is None or matched in seen:
            nor = (f" (and no run it matched by the CI shortcut has one: looked at {', '.join(seen)}, "
                   f"each by its {TREE} artifact's `run`)" if follow and absent else "")  # fmt: skip
            raise SystemExit(f"coverage_impact: run {run}'s {of.artifact} artifact can't be had: {first}{nor}")
        at = matched


def local_areas(path: Path) -> dict[str, Area]:
    """The areas of a totals.json made here."""
    if not path.exists():
        raise SystemExit(f"coverage_impact: no {path}: make it with ci/coverage_report.py run, then report")
    return areas(json.loads(path.read_text()), str(path))


def _of_run(run: dict[str, str], read: str) -> str:
    """Where a run's figures come from: its commit and the run read, which is another run when
    `run` passed by the CI shortcut."""
    if read != run["id"]:
        return (f"at {run['sha'][:8]} (run {read}, which tested the tree that run {run['id']} "
                "passed on by the CI shortcut)")  # fmt: skip
    return f"at {run['sha'][:8]} (run {read})" if run.get("sha") else f"at run {read}"


def _of_local(sha: str | None) -> str:
    return f"at {sha[:8]} (measured locally)" if sha else "as measured locally"


def report(before: tuple[str, dict[str, Area]] | None, after: tuple[str, dict[str, Area]],
           shown: tuple[str, ...] | list[str] = (), workflow: str = WORKFLOW) -> str:  # fmt: skip
    """The section a pull request's description ends with: where the figures come from (each a
    (words, areas) pair; `before` None when master has no run yet), the table with the areas
    `shown` always in it, the legend."""
    was = f"master {before[0]}" if before else f"none yet (master has no {workflow} run that passed)"
    return f"Before: {was}. After: this branch {after[0]}.\n\n" + table(before[1] if before else {}, after[1], shown)


def main(argv: list[str] | None = None, gh: Gh = gh, head_commit: Callable[[], str | None] = head_commit) -> int:
    p = argparse.ArgumentParser(prog="coverage_impact.py", description=__doc__.split("\n\n")[0])
    p.add_argument("runs", nargs="*", metavar="RUN", help="the base run and the head run, by id")
    p.add_argument("--pr", type=int, help="the pull request: master's last passing run against its")
    p.add_argument("--local", nargs="?", const=LOCAL, type=Path, metavar="TOTALS",
                   help=f"master's last passing run against a {TOTALS} made here (default: {LOCAL})")  # fmt: skip
    p.add_argument("--repo", default=REPO, help=f"the repository (default: {REPO})")
    p.add_argument("--workflow", default=WORKFLOW, help=f"the workflow whose runs are read (default: {WORKFLOW})")
    p.add_argument("--artifact", default=ARTIFACT, help=f"the artifact that holds {TOTALS} (default: {ARTIFACT})")
    p.add_argument("--area", action="append", default=[], metavar="NAME",
                   help="an area the pull request set out to change: always in the table (once for each)")  # fmt: skip
    a = p.parse_args(argv)
    if (a.pr is not None) + (a.local is not None) + (len(a.runs) == 2) != 1 or len(a.runs) not in (0, 2):
        p.error("give --pr N, or --local, or the base run and the head run")
    of = Project(a.repo, a.workflow, a.artifact)

    def of_run(run: dict[str, str], follow: bool = False) -> tuple[str, dict[str, Area]]:
        read, found = run_areas(gh, of, run["id"], follow)
        return _of_run(run, read), found

    try:
        if a.runs:
            before, after = of_run({"id": a.runs[0]}), of_run({"id": a.runs[1]})
        else:
            # After first: a head with no passing run, or no local measure, is said before gh is asked more
            if a.local is not None:
                after = _of_local(head_commit()), local_areas(a.local)
            else:
                after = of_run(pr_run(gh, of, a.pr), follow=True)
            base = master_run(gh, of)
            before = of_run(base) if base else None
    except GhFailed as e:
        raise SystemExit(f"coverage_impact: {e}") from None
    sys.stdout.write(report(before, after, a.area, a.workflow))
    return 0


if __name__ == "__main__":
    sys.exit(main())
