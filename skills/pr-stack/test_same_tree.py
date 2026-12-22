"""Tests for same_tree.py: the run found among the head's and its parents' passing runs by the
tree each kept, the gh and git calls it makes, and that a doubt never fails the run. Nothing
reaches GitHub. Needs pytest.

    python -m pytest skills/pr-stack/test_same_tree.py
"""

import subprocess
from pathlib import Path

import same_tree

RUNS = {"head": ["r3"], "tip": ["r2", "r1"], "main": []}
TREES = {"r1": "t-old", "r2": "t-same", "r3": None}


def found(tree: str, trees=TREES) -> str | None:
    return same_tree.matched(
        tree,
        "head",
        "o/r",
        parents_of=lambda sha: ["tip", "main"] if sha == "head" else [],
        runs_of=lambda repo, sha: RUNS.get(sha, []),
        tree_of=lambda repo, run: trees.get(run),
    )


def test_a_parents_passing_run_that_tested_the_same_tree_is_found():
    """Main merged into a stacked pull request: the tip before it passed on the same tree."""
    assert found("t-same") == "r2"


def test_a_tree_no_passing_run_tested_is_not_found():
    assert found("t-new") is None
    assert found("t-same", trees={}) is None


def test_the_answer_is_written_and_a_doubt_runs_everything(tmp_path, monkeypatch):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setattr(same_tree, "matched", lambda *a, **k: "r9")
    assert same_tree.main(["t", "h", str(out)]) == 0
    assert out.read_text() == "tested=true\ntested_run=r9\n"

    def refused(*a, **k):
        raise subprocess.CalledProcessError(1, ["gh"])

    monkeypatch.setattr(same_tree, "matched", refused)
    out.unlink()
    assert same_tree.main(["t", "h", str(out)]) == 0
    assert out.read_text() == "tested=false\ntested_run=\n"
    # No repository named: not looked up, every part runs.
    monkeypatch.delenv("GITHUB_REPOSITORY")
    monkeypatch.setattr(same_tree, "matched", lambda *a, **k: "r9")
    out.unlink()
    assert same_tree.main(["t", "h", str(out)]) == 0
    assert out.read_text() == "tested=false\ntested_run=\n"


def test_the_workflow_and_artifact_named_are_the_ones_asked_for(tmp_path, monkeypatch):
    asked = []

    def answer(*cmd):
        asked.append(cmd)
        if cmd[:3] == ("gh", "run", "download"):
            (Path(cmd[-1]) / "tree").write_text("t\n")
        return "a b\n" if cmd[0] == "git" else "11\n"

    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setattr(same_tree, "_run", answer)
    out = tmp_path / "out"
    named = ["--workflow", ".github/workflows/ci.yml", "--artifact", "x"]
    same_tree.main(["t", "h", str(out), *named])
    assert out.read_text() == "tested=true\ntested_run=11\n"
    assert asked[0] == ("git", "rev-parse", "h^@")  # the parents, listed first
    assert asked[1] == ("gh", "api", "repos/o/r/actions/runs?head_sha=h&per_page=50", "--jq",
                        '.workflow_runs[] | select(.path == ".github/workflows/ci.yml" and '
                        '.conclusion == "success") | .id')  # fmt: skip
    assert asked[2][:6] == ("gh", "run", "download", "11", "-R", "o/r")
    assert asked[2][6:8] == ("-n", "x")


def test_the_parents_come_from_git_and_a_missing_artifact_is_none(monkeypatch):
    def answer(*cmd):
        if cmd[:3] == ("gh", "run", "download"):
            raise subprocess.CalledProcessError(1, list(cmd))
        return "p1 p2\n"

    monkeypatch.setattr(same_tree, "_run", answer)
    assert same_tree.parents("h") == ["p1", "p2"]
    assert same_tree.tested_tree("o/r", "gone") is None
