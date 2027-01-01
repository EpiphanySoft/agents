---
name: pr-stack
description: Stack pull requests so the owner's merges are mechanical. Use when several PRs are ready or being built at once (parallel agents, the owner away and merging in a batch on return), when a PR is to post on top of another open one, when the owner squashes the bottom PR of a stack and the next takes main in, or when setting up CI to pass a stacked PR's main merge at once. Covers when to stack (every PR after the bottom, whatever files it touches, so a merge below it needs no full CI run), what a stacked PR may not do, its body and merge line, questions answered by recommendation and kept for the owner's review without holding a PR, the merge loop and its tree check, confirm for a stacked PR, and the CI shortcut with its script.
---

# PR stack

A **stack** is a series of open pull requests, each holding the one below it, so the owner can
merge them one after another with no thought between: squash the bottom PR, the next takes main
in mechanically, squash it, and so on. Its use is when PRs are ready faster than the owner merges
them: agents building lanes side by side, or the owner away and merging in a batch on return.

Squash is the only merge strategy, and branches take the target in with merge commits, never a
rebase (`CLAUDE.md`, *PR terms*).

## Stacking

1. **The first PR to post is the bottom, and only it branches from main.** Every later PR stacks
    on the tip (item 2), whatever files it touches: files that don't overlap are no reason to post
    beside the stack. A PR posted beside it takes in, at each merge below it, work it never held,
    so its tree changes and CI runs it in full each time; a stacked PR's main merge changes
    nothing, and the CI shortcut passes it in about a minute. Sparing those runs is why a stack is
    built this way.
2. **A PR is stacked on only once it is green.** The next PR to post merges the stack's current
    tip (a merge commit) before it pushes for its PR: the tip is a green PR's head, never a branch
    still being fixed. Any conflict is resolved then, by whoever coordinates the stack, while the
    code is fresh. That is the one moment a stack's merges take thought.
3. **No fixes to a PR once another stacks on it.** Its head is what the PRs above it hold. A
    finding on it later (the owner's review, a bug) is fixed in a new PR at the stack's top.
4. **Work built side by side** (parallel agents, each in its own worktree from main) joins the
    stack only when it posts, in the order it becomes green. Which lane posts first decides the
    merge order, not which started first. "Green first" is the lane's own work, green on its own
    base. A lane may merge a tip still in CI to get ready (and merges again if that tip gets a
    fix); it opens its PR only once that tip is green.

## A stacked PR

- **Its title ends with its place in merge order**, ` (X of Y)`: the bottom is 1, and each PR
    that stacks takes one more than the PR below it, when it posts; Y is the stack's planned total.
    A plan's own order (the lanes as written) means nothing to someone reading the PR list, so a
    plan names its lanes by their work, never by number. If Y changes (a coverage PR at the top),
    the open PRs are retitled.
- **A PR in another repository isn't counted** in X or Y. A submodule's PR (the shared rules', a
    tool's) merges on its own, in its own repository; the stacked PR that bumps the submodule's
    pin to it is the one counted, and its merge line may name the other PR it waits on.
- **Its body says what it stacks on** (`Stacked on #41`) and links a compare view of its own
    changes, the tip below it to its head
    (`https://github.com/<fork>/<repo>/compare/<below-branch>...<branch>`): until the PRs below it
    land, its own page shows their changes too.
- **Its merge line** (`CLAUDE.md`, *PR updates*) waits on the merges below it, in order:
    `app#42: Merge waits on app#41's merge, then main merged in. ETA …`. The bottom PR alone is
    `Merge is yours.`, unless it bumps a submodule's pin to a PR not yet merged there, which its
    line may name: `app#41: Merge waits on lib#7's merge. ETA …`.
- **Its CI tests what will land**: its tree is the stack up to it, merged with main.
- **Its coverage gaps go to the top.** Changed lines a stacked PR's CI finds unreached don't
    hold the stack for a coverage round of their own: they're listed, and a coverage PR at the
    top of the stack tests them all, confirming each reached before it posts. Anything that turns
    CI red is fixed on the PR it's on, which is always the top: nothing is stacked on a PR until
    it's green, and nothing lands on main while the stack is built and merged.

## Questions don't wait

A stack usually runs unattended, so a question that comes up never stops or delays a PR, attended
or not. The coordinator answers it with its recommendation (every question carries one) and, when
it is a call the list keeps (below), adds it to the stack's **decisions to review**: a file in the
project's `temp/` that outlives the session, each entry with the question, its options, the answer
applied, and the commit or PR that applied it. Each entry's options mark the one built, `(as built)`: the one that needs no further change.
Every status message about the stack's PRs says how many wait, on its own line just before the
merge lines: `12 decisions pending review`. A merge line never waits on them: a PR that is built
and green is `Merge is yours.`

The same messages say how much of the stack the merge lines don't show, on the line after the
decisions: `7 PRs to go (5 in progress, 2 in the queue)`. It counts this repository's PRs not yet
open: *in progress*, a lane building its branch (or a branch prepared and waiting, such as a release's);
*in the queue*, one planned and not started; the first number is their sum. The count is the PRs of
the work this stack is running now, the lanes it was started with or added to; the repository's
other open work (a sweep's schedule, open issues) is never counted. An open PR isn't counted,
since its merge line follows, and neither is another repository's.

- **What the list keeps:** only the calls that decide what the product is or does, or that leave
    a follow-up open, since walking a record of work already done decides nothing. How or when
    merged work was done (the order of lanes, which PR took a change, a flaky test found at its
    cause and fixed, a test's set-up, where code sits, a fact since settled) is recorded in the
    PR's description, not the list.
- **Left out of the list** too: questions about the PR process's own mechanics (which PR a change
    goes into), and decisions with no bearing on what lands (a change made and reverted within the
    stack).
- **The review.** The owner may walk thru the list at any time (`CLAUDE.md`, *Walk thru*). A
    different answer is a change at the top of the stack its PR is in (the PR itself, if nothing
    stacks on it). While that top is still being built, the change goes into it; once its CI is
    green, the coordinator asks whether the change goes into that PR or a new one on top.
- **Not a question of this kind:** an outward-facing action beyond pushing the work's branch (a
    release, an install on the machine, a message to someone) is still asked, and waits.

## The merge loop

The owner squashes the bottom PR. Then, for the next one:

1. **Confirm and cleanup** of the squashed PR, as for any PR (`CLAUDE.md`, *PR terms*).
2. **Main merged into the next PR at once**, even while the PR's own CI run is still going: after
    the squash it usually conflicts with main, and GitHub starts no `pull_request` workflow on a
    conflicting PR, so a fix pushed to it would sit with no CI at all. (A run still going then has
    no kept tree for the shortcut to match, and the merge's run is a full one: still sooner than
    a run that never starts.) The merge is a merge commit, not yet committed:
    `git merge --no-commit --no-ff <target remote>/main`. Git can get this merge wrong with or
    without a conflict. After a squash, the merge base is the target as it was before the stack,
    so the squash looks like a change of main's own, and a change the next PR made on top of the
    squashed PR's work looks like a second one. Where they touch the same lines, the merge
    conflicts; where they don't, git applies both, silently: a function the next PR rewrote can
    come back defined twice, the old one last, or code the next PR removed can come back.
3. **What main gained:** every commit on main since the next PR last took it in must be the
    squash of a PR below it in the stack (each PR's merge commit, `gh pr view <n> --json
    mergeCommit`). Anything else (another PR, a hotfix) makes this a real merge: stop and report
    it, with the files that differ; its CI runs in full, and the owner hears why.
4. **The tree check:** when main gained only those squashes, the next PR already holds all of
    their work and its own on top, so the merge's tree is the next PR's tip's tree, whole, not
    only in the hunks that conflicted. Take it (`git read-tree --reset -u <tip>`), check
    `git write-tree` equals `git rev-parse <tip>^{tree}`, and commit. Say in the PR which files
    git merged differently from the tip, with or without a conflict.
5. **Push it.** Every workflow a stacked PR runs takes the CI shortcut (below), its image
    builds and smoke tests among them: the same tree builds the same thing, and a workflow
    without it runs in full at each step of the loop, where it is the one thing that could still
    turn a stacked PR red. With it, the merge passes in about a minute. The PR is ready once its
    merge state is clean (`gh pr view <n> --json mergeStateStatus` reads `CLEAN`), not once one
    workflow passes.
6. **The next PR is the bottom.** Its merge line is now `Merge is yours.`, and the loop repeats
    with the owner's next squash.

## Confirm for a stacked PR

Confirm works as for any PR: step 2 of the loop took main in after the squash below, so the last
target commit the branch took in is that main, and the branch's diff from it is only its own work.
Compare as `CLAUDE.md` says. A stacked PR squashed *without* main merged in first (never part of
the loop) would hold the lower PR's changes in its diff from its merge-base; confirm it instead by
its tree: `git merge-tree --write-tree <squash>^ <branch tip>` must name the squash's tree
(`git rev-parse <squash>^{tree}`).

## The CI shortcut

A rule that requires a status check on a PR's head commit makes every main merge in the loop wait
a full CI run, though the tree is one CI has passed. The shortcut passes such a run at once:

- **Each PR run whose required check passes keeps the tree it tested**, `git rev-parse 'HEAD^{tree}'`
    of its checkout (the PR merged into its base), as an artifact named `tested-tree` holding one
    file, `tree`. A failed check keeps none, so a rerun after a failure (an empty commit, say) runs
    everything. A shortcut run's artifact also holds `run`, the run whose tree it matched
    (`same_tree.py`'s `tested_run`): a shortcut builds nothing, so a tool after what a full run
    built (its pages, its reports) follows `run`, through a chain of shortcuts if need be, and
    never reads a log's words.
- **The run's first job looks for its own tree** among the trees kept by the finished runs of the
    PR's head commit and the head's parents, whatever each run's own conclusion: [`same_tree.py`](same_tree.py), standard library only, never failing
    the run (any doubt answers `false`).
- **Every other job is skipped when it answers `true`**, and the required check passes. A job that
    others wait on can stay (a first job that only reads, say) where a test holds it first.
- **Pushes to main always run in full**: what is built from them (a coverage site, a release)
    needs the run.

In a GitHub Actions workflow (the step's `fetch-depth` must reach the head's parents: the merge
commit, its parents, and the head's):

```yaml
jobs:
  changes:
    permissions: { contents: read, actions: read }
    outputs:
      tree: ${{ steps.tested.outputs.tree }}
      tested: ${{ steps.tested.outputs.tested }}
      tested_run: ${{ steps.tested.outputs.tested_run }}
    steps:
      - uses: actions/checkout@<pinned>
        with: { persist-credentials: false, fetch-depth: 3, submodules: true }
      - id: tested
        env:
          GH_TOKEN: ${{ github.token }}
          HEAD_SHA: ${{ github.event.pull_request.head.sha }}
        run: |
          tree=$(git rev-parse 'HEAD^{tree}')
          echo "tree=$tree" >> "$GITHUB_OUTPUT"
          if [ "$GITHUB_EVENT_NAME" != pull_request ]; then echo "tested=false" >> "$GITHUB_OUTPUT"; exit 0; fi
          python3 agents/skills/pr-stack/same_tree.py "$tree" "$HEAD_SHA" "$GITHUB_OUTPUT"

  tests:                      # and every other job that does the work
    needs: changes
    if: needs.changes.outputs.tested != 'true'

  check:                      # the status the ruleset requires
    needs: [changes, tests]
    if: always()
    steps:
      - run: |
          if [ "${{ needs.changes.result }}" = success ] && [ "${{ needs.changes.outputs.tested }}" = true ]; then exit 0; fi
          # … the usual: every job passed …
      - if: github.event_name == 'pull_request'
        run: |
          mkdir -p "$RUNNER_TEMP/tested" && echo "${{ needs.changes.outputs.tree }}" > "$RUNNER_TEMP/tested/tree"
          if [ "${{ needs.changes.outputs.tested }}" = true ]; then echo "${{ needs.changes.outputs.tested_run }}" > "$RUNNER_TEMP/tested/run"; fi
      - if: github.event_name == 'pull_request'
        uses: actions/upload-artifact@<pinned>
        with: { name: tested-tree, path: "${{ runner.temp }}/tested/", retention-days: 30 }
```

Found setting it up:

- **A run's conclusion isn't whether its check passed.** A run whose required check passed can
    still read as failed: a job the check allows to be missing, such as a matrix leg given no runner
    and cancelled, fails the run's own conclusion. So the script takes a commit's finished runs
    whatever their conclusion, and lets the kept tree decide: only a run whose check passed keeps
    one. (The runs API's `status=success` filter had left passing runs out as well.)
- **A fork's PR runs with a read-only token**, which can read the repository's runs and artifacts
    (`actions: read`): the shortcut works for fork PRs.
- **Prove it once set up:** after a green run, push an empty commit to the PR (same tree, new
    head). Its run should pass in about a minute, its log naming the run it matched.

The script's tests: `python -m pytest skills/pr-stack/test_same_tree.py`.
