#!/usr/bin/env python3
"""Whether a pull request's CI run tests what a passing run of the same workflow tested already
(SKILL.md, *The CI shortcut*): the tree the run checks out (the pull request merged into its
base) is the tree a passing run of the head commit, or of one of its parents, kept as its
artifact. Main merged into a stacked pull request after the squash of the one below it brings
the same changes, so its tree is the one its tip passed on, and the run can pass at once.

    same_tree.py TREE HEAD OUT [--workflow PATH] [--artifact NAME]

TREE is `git rev-parse 'HEAD^{tree}'` of the run's checkout, HEAD the pull request's head commit
(`github.event.pull_request.head.sha`), OUT the step's `$GITHUB_OUTPUT`. It appends
`tested=true|false` and `tested_run=<id>`. The repository is `$GITHUB_REPOSITORY`; the workflow
is matched by its path (default `.github/workflows/check.yml`), the artifact by its name (default
`tested-tree`, holding one file, `tree`). It needs `git` (with the head's commit fetched) and `gh`
(`GH_TOKEN` with `actions: read`). It never fails the run: any doubt answers `tested=false`, and
every part runs. Standard library only."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

WORKFLOW = ".github/workflows/check.yml"
ARTIFACT = "tested-tree"


def _run(*cmd: str) -> str:
    return subprocess.run(  # noqa: S603
        [shutil.which(cmd[0]) or cmd[0], *cmd[1:]],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout


def parents(head: str) -> list[str]:
    """The head commit's parents: a merge of main into a pull request has the tip before it."""
    return _run("git", "rev-parse", f"{head}^@").split()


def passing_runs(repo: str, sha: str, workflow: str = WORKFLOW) -> list[str]:
    """The workflow's finished runs of a commit, newest first, whatever their conclusion: a run
    passed the required check if it kept its tree, which a failed check keeps none of, and a run's
    own conclusion can read as failed though its check passed (a matrix leg given no runner,
    cancelled, that the check allows). The API's own `status=success` filter has left passing runs
    out too."""
    out = _run(
        "gh", "api", f"repos/{repo}/actions/runs?head_sha={sha}&per_page=50",
        "--jq",
        f'.workflow_runs[] | select(.path == "{workflow}" and .status == "completed") | .id',
    )  # fmt: skip
    return out.split()


def tested_tree(repo: str, run: str, artifact: str = ARTIFACT) -> str | None:
    """The tree a run tested, from its artifact; none when it has none (older runs, expired)."""
    with tempfile.TemporaryDirectory() as tmp:
        try:
            _run("gh", "run", "download", run, "-R", repo, "-n", artifact, "-D", tmp)
        except subprocess.CalledProcessError:
            return None
        got = Path(tmp) / "tree"
        return got.read_text().strip() if got.exists() else None


def matched(
    tree: str,
    head: str,
    repo: str,
    *,
    parents_of: Callable[[str], list[str]] = parents,
    runs_of: Callable[[str, str], list[str]] = passing_runs,
    tree_of: Callable[[str, str], str | None] = tested_tree,
) -> str | None:
    """The passing run that tested `tree`, among the head's and its parents' runs; none."""
    for sha in [head, *parents_of(head)]:
        for run in runs_of(repo, sha):
            if tree_of(repo, run) == tree:
                return run
    return None


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("tree")
    p.add_argument("head")
    p.add_argument("out")
    p.add_argument("--workflow", default=WORKFLOW)
    p.add_argument("--artifact", default=ARTIFACT)
    args = p.parse_args(argv)
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    run = None
    try:
        if not repo:
            raise OSError("no GITHUB_REPOSITORY")
        run = matched(
            args.tree,
            args.head,
            repo,
            runs_of=lambda r, sha: passing_runs(r, sha, args.workflow),
            tree_of=lambda r, run_id: tested_tree(r, run_id, args.artifact),
        )
    except (subprocess.SubprocessError, OSError) as e:
        print(f"not looked up ({e}): every part runs")
    with open(args.out, "a", encoding="utf-8") as f:
        f.write(f"tested={'true' if run else 'false'}\ntested_run={run or ''}\n")
    said = f"passed in run {run}; the parts are skipped" if run else "not tested yet"
    print(f"tree {args.tree}: {said}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
