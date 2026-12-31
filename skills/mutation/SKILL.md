---
name: mutation
description: Mutation testing and settling what it finds. Use when making, reading or checking a mutation baseline, when settling an area's surviving changes (alone or in a relay), when a pull request changes code a baseline ran, or when adopting this process in a project. Covers the outcomes, the runs, the baseline and its records, tests a run can't use, staleness, how each survivor is settled and who decides, "no tests", the bulk round, its report and when an area is done.
---

# Mutation testing

Coverage says a line ran. A mutation run says whether any test would notice if the line were
wrong: the tool makes one small change to the code at a time (a `<` for a `<=`, a constant
changed, a call dropped) and runs the tests that reach it. A change no test notices is a
**survivor**, a gap in what the tests state.

This skill is the process. Each project's own docs name its commands, where its records live, how
its code is split into **areas** (the units a hardening sweep works through), and the cases it
always settles one way. The examples here use mutmut, a Python tool; its words (a change's
*name*, *no tests*, `# pragma: no mutate`) stand for whatever the project's tool calls them.

## The outcomes

| Outcome | Meaning | What follows |
|---|---|---|
| killed | a test failed: the change is noticed | nothing |
| timeout | far slower than the unchanged tests, usually a loop the change made endless: the tool's own limit stopped its tests | counts as caught |
| survived | every test passed with the change | settled (below) |
| no tests | no test calls the function in the tests' own process, or, where a change runs the tests of its lines, none runs the lines it changes | work for the sweep (below) |
| not run | the job ended first (out of time, stopped), or the change's tests ran past its cap, or its worker passed its memory limit, or its test run couldn't start | run in a later round: a capped change alone, uncapped; a memory-stopped one with fewer workers beside it, each allowed more (left not run once stopped with a worker alone); an unstarted one once its cause is fixed, its run having failed; a baseline has none |
| other | ended any other way: **crashed** (the tool's process that runs the changes died while it ran, so it and the changes running beside it have no outcome), a tool error | looked into, each one; a crashed change is named in the records and not run again by its run |

**The cap.** A change's tests run at most a set time (the project's, 20 minutes by default), or
3 times their measured time when that is longer; past it the change is stopped and counted **not
run**, never timeout: a slow survivor would otherwise be scored caught. A later round runs it
alone, with no cap.

**A test run that couldn't start.** A change whose tests never gave a result, because the test
runner refused what it was given or failed before any test ended (a test id it can't find again,
say), is **not run**, never timeout and never killed: no test ran, so nothing caught the change.
mutmut ends such a change with exit 255, which its own table calls a timeout; its timeouts have
codes of their own (36, and 24, -24 or 152 for the signal that ends a change run too long). A run
with any such change **fails**, at its end, with every other outcome kept, and names each by its
function with why: one or a thousand, a change with no outcome is never passed over as tried. A
test that can't be started hides every change of every function it reaches, so a run could
otherwise read as nearly all caught having run almost no test. The cause is fixed (the test,
most often), and the changes run again.

**The memory limit.** A change's worker may use a set memory of its own beside the run's whole
limit: its share of that limit, less a headroom of 2 GB (mutmut's own process, the pages its
workers share, and a worker's growth between two looks), or the project's `worker_gb` (3 GB by
default) when that is more. So a job of all its workers keeps `worker_gb`, one of fewer allows each
more, and a change run alone may use the whole limit less the headroom (10 GB of 12). Past it the
worker is stopped and the change counted **not run**, never killed: its worker's growth stopped
it, not a test, and a change whose tests all pass can grow one past the limit in a long session.
A later round runs it with fewer workers beside it, each allowed more than its worker used (below);
stopped with a worker alone, which allows the most, it is left not run.

**A later round's jobs.** Each job records its workers and the memory they used (`job.json`'s
`memory`), and a module's changes left unrun, with those stopped for their memory, are dealt out
among jobs of as many workers as allow each more than the most a worker of its jobs was seen to
use (`worker_gb` for a job run before the record), at the CI jobs' limit (`ci.limit_gb`), down to
one: a module whose tests grow a worker large runs fewer at once, with more changes each, rather
than one change a job. A job's changes are what its workers can run in its time by mutmut's
estimates, and no more than half what a worker finished in a job of the latest round that ran out
of time; a job that finished what it was given, was stopped at the run's limit, or kept no record
says nothing of that pace.

**Text nothing reads.** A change whose only difference is in text nothing reads is not generated:
the project names it in its config (`unread_text`): keyword arguments whose string value nothing
reads (a database read's reason, say) and calls whose arguments nothing reads (its logging calls,
diagnostics: a change anywhere in their arguments, the message, its values or a keyword such as
`exc_info=`, counts). No test is meant to tell such a change from the code, so it is never run,
never a survivor, and in no total.

**The order.** A change's tests run first those that caught another change of the same function,
then the rest fastest first. Only the order changes, never which tests run or where they stop, so
no outcome does; a caught change reaches its failing test sooner.

**Tests by line.** Where the run has a map of the lines each test runs, a change runs only the
tests that run the statements it changes: a test that never runs a changed line can't tell the
change apart, so leaving it out changes no outcome. Never fewer than the lines need: a test the map
didn't measure, or whose path varies from run to run (a property-based test's), always runs; a
change on lines a fixture shared between tests ran, or code run as it is imported, in its
function's signature or decorators, or in a function whose results are cached or that keeps state
between calls (a later test reads what an earlier one ran) runs every test of its function. A change no test's lines reach is "no
tests".

**Unsteady outcomes.** A change whose outcome differs between two runs of the same code (killed in
one, survived in the other) shows a test that isn't reliable, often one that depends on timing: it
catches the change only sometimes. It is a finding, filed like a bug (below), and looked into before
its area's survivors are settled.

## Runs

- **Never in the checkout.** The tool rewrites the code it tests, so a run works in a tree of its
    own: a git worktree of the commit it tests, where every path a test takes reads as in the
    checkout. On CI the runner's checkout is that tree, a clean throwaway one. A local run tests
    what is committed, and refuses changes not committed to what it would test.
- **Fresh each time.** A run builds a new map of which tests reach which function. A map reused from
    an earlier run never tries the tests added since.
- **Stats once per run.** The tool's own measure of the tests (each one's time, the functions it
    reaches) is the same for every job of a run's commit, so a run on CI makes it once, in parts
    side by side, and hands it to every job, which then skips the tool's clean run of the tests:
    the stats ran the same tests on the same code and stop at the first failure.
- **Fast tests only.** Every test that reaches a function runs once per change to it, so slow suites
    stay out; a rule is pinned by a fast test.
- **One change by hand.** The project has a way to run one test file against one change, with the
    changed code imported ahead of the installed one (without that every change seems to survive).
    Use it to try a test just written before a whole run.
- **When.** The baseline is made once, before the sweep. After it, mutation work is done in **bulk
    rounds** (below), never one pull request at a time: runs that take hours at the end of each pull
    request don't scale. An area's sweep may still fix its findings and coverage in a step of its
    own; its mutation work joins the next round. A **settled run** is a full run of every module in
    an area, never a rerun of chosen changes, which records only those.
- **The tools' own trial.** A pull request that changes the mutation tooling or its workflow runs a
    trial on one small module, so the whole chain is checked before it merges.

## The baseline

Every area's first run, made on CI before the sweep, so each area starts with its survivors in hand.

**What it must be:**

- every module of every area, run on one source state: runs gathered together must have seen the
    same content for each module, and gathering refuses an area where two runs saw it differently;
- nothing left unrun: jobs that ran out of time are followed by rounds that run only what they left,
    until nothing is;
- named: the records give the runs, the commit and the tool's version.

**The first one.** A workflow started by hand can be started only once its file is on the default
branch, which the pull request adding it isn't yet. Two ways round that:

1. **Merge first.** Merge the tooling, then make the baseline in a second pull request.
2. **A fork's run.** On a throwaway branch of a fork, one extra commit, in no pull request, adds a
    temporary trigger. The records name the fork's run and a commit of the pull request with the same
    code under test, checked file by file. Where the project's public-text rules forbid the fork's
    name, the records say "a fork". The throwaway branch lives until the baseline's pull request
    merges and goes with its cleanup. Where the workflow's concurrency group is its ref, two runs at
    once need two branches.

**Again.** The whole baseline after a new major version of the tool, a changed test map or
runners, or most of the code stale. Part of it: always whole areas, since a record is written per
area from the runs given, and a run over part of an area would record that part alone.

## The records

Committed, one set per area, in a folder the project names:

- **`baseline-<area>.json`**: the outcomes in total and by file; each file's content (its git blob id)
    as the runs mutated it; the runs, commit and tool version; the dropped tests, each with its
    kind and the job and run that dropped it (empty once committed, see below; a record that
    has no such list names none); the crashed changes, by name.
- **`survivors/<area>.json`**: one survivor a line, in the module's order: its name, file, function,
    line, and the lines it removed and added. A job stopped before it wrote its diffs leaves names
    alone; gathering makes those diffs again from the tool's own changes to the module's code as the
    run mutated it (the blob its record names, whatever the checkout holds now), with no tests run:
    the same code and the same tool version make the same changes under the same names. A survivor
    with no line (its lines appear more than once in its function, or not at all) is found by its
    name.
- **`<area>.json`**, the settled record, written after the settled run: its outcomes and content, the
    pull request that settled the area (the round's closing one), the issues it found, the
    equivalents it left, the tests its run dropped (empty once committed) and the changes it
    crashed on.

The run's artifacts expire (90 days on GitHub); the committed records don't.

**Checks that read tracked text.** Survivor records quote code exactly, case-changed copies
included. A check that wants something written in one place only (an address, a constant) skips
the survivors folder, and only that folder. A check for private names or secrets never skips it.

## Tests a run can't use

Some tests fail only under the tool: they read a module's source (the tool runs its rewrite), read
a file the run's tree lacks (one git ignores, made outside the tests), or start processes that
inherit the tool's environment.

1. A run drops a test that fails under the tool automatically, as it collects or as it runs, so
    it never stops partway.
2. It proves each drop: the test runs once on the real tree. Failing there too, it is a real
    failure, and the run stops.
3. It keeps a short traceback for each drop and suggests an entry for the project's list of tests
    unfit for a mutation run, with a guess at the kind.
4. The agent that ran the tests resolves each suggestion; for a run on CI, the agent that commits
    its records. It either adds the test to the unfit list with its real reason, or changes the test
    so it no longer depends on the tool (reading the source from the real tree, say). It never
    deletes the test or weakens what it checks.
5. Its summary of the run lists every unfit-list addition and every test change, each with its
    reason, for the user to review.
6. A test keeps every committed record's dropped tests empty.

## Staleness

A record holds each module's content as it was mutated. A module whose content has changed since
its latest record (the baseline's, then the settled one's) is **stale**: its survivors' lines and
diffs no longer match it.

- The project has a command that names the stale modules. Wherever it shows its hardening (a
    page, a table), they are marked "baseline, changed since".
- Every step's pull request lists the modules it makes stale, or says none.
- A stale module runs again before anyone works from its survivors.
- A change to tests alone leaves the outcomes standing, unless it removes or weakens a test.
- **A deleted module** leaves the records in the change that deletes it: its name, content and
    counts in each of its area's records (the area's totals less its own), its survivors and its
    catchers. No run can mutate it again, and a record names the modules as they are. Its tests'
    cases move with the code they tested, and the area's other outcomes stand.
- **A module that loses functions but stays** is stale like any changed module: its records keep
    the removed functions' outcomes until its next run rewrites them, which is the round's closing
    run unless someone works from its survivors first. Pruning them by hand would mean guessing
    which changes were theirs.

## Settling a survivor

Read every survivor, by function and line, and settle it one of three ways.

1. **A test.** Most survivors are a rule no test states, or test data that hides the change by
    giving the same answer either way. Write a fast test, with plain values where the code allows,
    named for the rule it pins, and data that tells the change apart: a value exactly on a bound, two
    parts of different sizes, a rounding remainder. One good test often kills several survivors that
    share a line or a cause.
2. **A change to the code.** A survivor on code that can't matter (a line never reached, a parameter
    never read, a guard that restates another) is a reason to remove the code, not to mark it. A
    survivor in a data shape nothing makes is a reason to make the shape impossible.
3. **A mark**, only where no output can differ, with the reason on the line above:

    ```python
    # Ids are unique, so the first four fields decide: no sort key changes the order.
    events.sort(key=lambda e: e[:4])  # pragma: no mutate
    ```

    mutmut honors a mark only at the end of a statement's first line, never inside brackets; a
    statement spread over lines takes `# pragma: no mutate start` and `# pragma: no mutate end`
    around it. A mark silences every change on its statement, the caught ones too: where its other
    changes are caught, leave it unmarked and list the survivor as an **equivalent** in the area's
    report. Code that runs only at import (a module constant, a class body's field built by a call)
    can't be changed in force, since the tool's workers start after the import: its result gets a
    test, and the code a mark saying so, the one mark for code whose output can differ.

A survivor that shows a wrong answer is a **bug**. It is filed the way the project's review process
files findings, gets a test that fails on the code as it was, and the settled record names its
issue. It follows a sweep only when the run is part of a pull request for a sweep's issues: that pull
request's sweep label, the review skill's parent search and its title rule. Otherwise it has no
sweep label, no parent and a plain title.

## No tests

"No tests" is work for the sweep, and checked first: it may be the map missing a test that reaches
the code another way (through a server's API, or a process the test starts) rather than a real
gap. Each such function either gets a test that calls it in the tests' own process, after which its
changes run and are settled like any survivor, or is listed as reached only through a started
process, naming the test that reaches it.

## Who decides

- **Without asking:** a test that kills survivors and changes nothing the code does. Its batch's
    mutation run proves it.
- **The user's:** removing code, making a data shape impossible, a mark, a bug, an equivalent left
    unmarked, a test that would be slow, a function reached only through a started process. The
    agent queues each, with its area, kind and reason, changes nothing, and goes on. The questions
    wait for the round's walk thru; nothing stops to ask them.

## The bulk round

Mutation work is done in bulk, every area whose record isn't current at once, in five parts.

1. **One full run.** Every module of those areas runs on CI in one go, overnight where it is long,
    with as many jobs at once as the runners allow (a fork's runner allowance may be used). Its
    `rest` rounds follow until nothing is unrun, then the runs are gathered: the round's starting
    records, made again for those areas as in *The baseline*. They land in a pull request of
    their own, records and survivors only, merged before any lane starts, so every lane works
    from the same survivors on the default branch.
2. **Settling without stops.** Agents write the tests that need no asking, in a relay (the `relay`
    skill) batch by batch; when the user asks for parallel work, several relays run side by side,
    each a lane on areas of its own. The brief carries this skill's rules. Each batch's check is the
    mutation run on just the batch's names, which must show every survivor it counts as killed as
    killed, and each batch adds its queued questions to the progress file. No lane waits on the
    user.
3. **One walk thru at the end.** The coordinator asks the queued questions of every area together,
    grouped by kind across the areas. The routine kinds (equivalents, marks, removing code never
    reached) are offered for approval in bulk, a group at a time; a bug, and anything unusual, is an
    item of its own.
4. **A short final round** applies the answers and carries the lanes' tests, in as few pull
    requests as make sense: groups of areas, a large area alone. Each merges after its CI and
    review, and the default branch is merged into the others as each one lands; none waits on
    another.
5. **One closing run.** Once all of them merge, one full run of the round's areas on the default
    branch, so every record comes from one source state. Its settled records, and any survivors it
    still finds settled, land in one closing pull request. A survivor it settles with a test needs
    nothing more. One that needs the code changed (a removal, a mark, a bug's fix) is the user's,
    asked in a short walk thru, and changed there without running again: the record names each
    module the pull request changes as stale, with why, and those modules join the next round.

## The round's report, and done

Each pull request of the final round carries, for its areas:

- the survivors by function, with what was done about each;
- the bugs, by issue;
- the modules it made stale, or none;
- every unfit-list addition and test change, from *Tests a run can't use*.

The closing pull request carries, for every area of the round:

- the outcomes by file, the round's full run's and the closing run's;
- the survivors the closing run left, with what was done about each;
- a table of what is done and what is left, nothing at the end;
- the equivalents left unmarked, each with why;
- the modules it changed after the closing run, each stale on purpose, with why;
- every unfit-list addition and test change its own run made.

An area is **done** when the closing pull request merges with its settled record, the closing run
(a full run of all its modules on the default branch) having left every survivor with a test, a
change to the code, a mark or a listed equivalent. A module the closing pull request changed is
done in the next round.

## Scripts

`mutate.py`, in this folder, runs all of the above for a Python project tested with pytest and
mutmut, laid out as `src/<package>/` and `tests/` beside its `pyproject.toml`, or flat (below). A
project calls it
with its config, from where the skill sits (a submodule, say), under the Python of the project's
own environment (so `coverage` and the project's own code import):

```sh
python <skill>/mutate.py --config <project>/mutation.toml <command> ...
```

Its commands: `run <module>...` (with `--tests`, `--workers`, `--only`, `--only-file`, `--map`,
`--catchers`, `--stats`, `--limit`, `--worker-limit`), `preflight [<module>...]`, `summary`,
`check <change> <test file>`, `record <name> --first | --pr N`, and the CI baseline's `testrun`,
`testmap`, `stats --part k/n`, `stats-merge`, `plan`, `export`, `gather`, `baseline` and `stale`. `mutate.py --help` and the script's docstring say what
each does.
Exit status: 0 done; 1 a run stopped or a check failed; 2 a bad config or arguments, or changes
not committed to what a run would test; 4 a run with changes whose test runs couldn't start.

**The layout.** By default the package is under `src/` and the tests in `tests/`, in the project
folder. The config's `layout = "flat"` puts the package in the project folder itself, as
`<package>/` or as one module, `<package>.py`; `tests` names the tests' folder there, `"."` for
tests that sit beside the code; and `also_copy` lists what else the tests read (a data file, a
folder), copied into `mutants/` with them. A project with no `pyproject.toml` gets one in the
run's tree, for mutmut's settings. A module is named by its path from `src/`, or from the project
folder in a flat layout (`pkg/money.py`, `money.py`), in commands, records and the test map
alike; a job's export keeps its outcomes under `src/` either way. No third place works: mutmut
names a change by its module's path from the folder it runs in, less a leading `src/`, and a
change takes effect only where that is the name the tests import the module by. In a flat layout
mutmut is given the package alone as its code, never the project folder, which holds `mutants/`
and the tree's environment too.

**Its tree.** A local run makes a git worktree of HEAD in the scratch folder, afresh each run, each
submodule a worktree of the checkout's own at the commit HEAD pins (no fetch), and runs the
config's install commands in its project folder (its environment, with mutmut, from the lock).
mutmut makes its `mutants/` there. A run refuses changes not committed to the modules it tests and
the test files it selects; `check` alone copies its test file in from the checkout, so a test just
written can be tried first. On CI (the config's `in_place_env`, `CI` by default, set) there is no
worktree: the runner's checkout is the tree.

**Tests a run can't use**, as the script does it: before mutmut, every test file is collected in
`mutants/` as mutmut's stats collect them, going on past an error; and when mutmut's stats or its
clean run fail because a test fails (they stop at the first), every test is run in `mutants/` in
that mode, going on past a failure. Each test that failed there runs once on the checkout's tree:
failing there too, the run stops; passing, it is dropped for the run (a file, or a test
deselected by its id), with its error in brief and an unfit-list entry suggested with a guessed
kind, and mutmut runs again without it. The drops are printed and kept in the run's `dropped.txt`
(each one's whole error in `dropped-errors.txt`),
both of which `export` puts in a CI job's artifact; `gather` and `record` copy each job's into its
area's record as `dropped` (the test, its kind, the job and the run; a local run's as run
`local`), and `records_with_drops()` names the records that still list any, for the project's
test that every committed record lists none. A run never changes or deletes a test.

**A crash**, as the script does it: mutmut's fork server runs the changes, and when it dies the
changes in flight are lost; mutmut keeps each outcome as it comes, so those it finished stand. The
run reads the crash from mutmut's exit and its log: its `Fork server crashed` line after mutmut
started running changes, and the changes its `Lost N in-flight mutant(s)` list names (ten at
most; any more are run again). It gives each named change the outcome crashed where mutmut keeps
outcomes (its `.meta` files), and resumes mutmut in the same `mutants/` without them: without
`--only` or `--only-file`, mutmut passes over every change with an outcome; with them, the resume
names the chosen changes still without one, since mutmut runs every change named again. A crashed
change is never run again by its run, so one that crashes mutmut every time can't stop it; the
changes in flight beside it are set aside with it. mutmut resumes at most ten times; after that
the run stops with what it finished, and what is left is not run, for a later round. A crash
before any change ran (mutmut's stats or its clean run) stops the run. The summary names the
crashed changes, `export` lists them in its `job.json`, and `gather` and `record` count them as
crashed and copy their names into the area's record as `crashed`.

**A test run that couldn't start**, as the script does it: mutmut's fork server gives a change
exit -1, read as 255, when its pytest session raised: mutmut raises on pytest's exit 4 (arguments
it refuses, such as a test id not found), and anything else raised before the session ended
lands there too. The script counts 255 not run (`UNSTARTED`). `run` ends with status 4 when any
change has it, after its summary: how many, each function with which of its changes (`every
change`, or mutmut's numbers for them, `<function>__mutmut_<number>` being a change's name), and
what pytest says when given the first function's tests afresh in `mutants/`, by the ids mutmut's
stats noted: the ids it can't find, or that it finds them all, the cause then being in the run's
own sessions (its log). A later round runs such a change again like any left unrun (`plan
--rest`), an outcome always standing over it; `baseline` records nothing while one is left, and
where its loop stops names each by job and function; `gather` records them not run, names each
by area and function, and fails; `record` says so too.

**A change's session**, as the script does it: mutmut runs each change's tests in a pytest
session of its own, given as a set and stopped at the first failure (`-x`). The plugin
`plugins/mutation_change.py`, loaded in every session, acts in a change's: it orders the tests,
first those that caught other changes of the function (most first), then the rest fastest first
by mutmut's own per-test times (its stats); it appends the change's first failing test to
`mutants/catchers.jsonl` (function, change, test); and it stops a session past its cap with a
dedicated exit code, counted not run. The cap is the config's `change_minutes` (20 by default),
or 3 times the tests' measured time in mutmut's stats if that is longer. With `$MUTATION_LINES`,
a folder `run --map` lays in from the map's lines, a change with a file there,
`<change>.json` {"keep": [test]}, first leaves out its tests that the map measured (its
`_known.json`) and the file doesn't keep; none left, the session runs no test, pytest's 5, "no
tests". `export` puts
`catchers.jsonl` in a CI job's artifact; `gather` merges the jobs' into the records' folder as
`catchers/<area>.json` (function, then change, then the test that caught it; a later job's over an
earlier one's), whether or not it records; and `run` lays the catchers of its modules' areas, with
any `--catchers` files, into its tree before mutmut starts. `plan --rest` gives each capped change
a job of its own, where a run of one change by name has no cap and one worker; a change whose
worker the run stopped past its memory (exit code `-SIGUSR1`) joins its module's changes left
unrun, in jobs of the workers its memory allows (each job's `workers`); an outcome always stands
over either.

**Text nothing reads**, as the script does it: with the config's `unread_text`, every run starts
mutmut through `plugins/mutation_launch.py` (`full`, or `run` on stats laid in), which, once mutmut
has made its changes and before it lists them, compares each change's function with the unchanged
one (`plugins/mutation_unread.py`, Python's `ast`): a change whose every difference is a string
literal (a plain string, or an f-string's text) given to a named keyword (`unscoped="..."`) or
anything in the arguments of a named call (fnmatch patterns of the called name, or its tail after
a dot: `log.info`), the call itself unchanged, is taken out of mutmut's `.meta` files and named in
`mutants/unread.txt`. mutmut then
neither runs nor counts it; a run whose named changes are all such runs nothing. `plan` makes its
changes the same way, so it never names one; `export` keeps `unread.txt`; `gather` and `plan
--rest` leave every change it names out, and a job made before the rule is given one from mutmut's
changes made again at HEAD, where HEAD's code is what the job ran. mutmut's own `do_not_mutate`
and pragmas can't do this: they work by file or by line, not by argument.

**Stats once per run**, as the script does it: `stats --part k/n` makes one part of a run's stats,
mutmut's own, through `plugins/mutation_launch.py`, a launcher of mutmut's run pinned to mutmut
3.8.0's `_run`, which stops it once its stats are saved: every module mutated (so every function
is traced) and every fast test file, the config's `ci.part_env` set to `k/n` for the project's
tests to keep their part (as its CI splits them), or without it every n-th file; a test that fails
in mutants/ alone is dropped as a run drops it. It keeps `part-<k>.json` and its commit, place
and drops. `stats-merge` joins the parts (the tests of each function by union, each test's time),
only in the fields mutmut's `load_stats` reads, none of those that would have it start its stats
afresh in a job whose tests are a few of the stage's, and refuses a part missing or parts of two
commits. `run --stats <folder>` lays the merged file into the fresh mutants/, where mutmut loads
it and only lists the tests (any test it lacks gets its stats then), drops the stage's drops among
its tests as its own, and runs mutmut through the launcher, which skips its clean run; stats of
another commit are passed over, and mutmut makes its own. The launcher refuses (exit 2) a mutmut
whose version or `_run` differs from what it is pinned to; a new mutmut is checked against it and
the pin moved.

**Tests by line**, as the script does it: `testrun`'s plugin (`plugins/mutation_testmap.py`)
measures each test's setup, call and teardown in a context of its own (`<test>|call`), a fixture of
a scope wider than a function's as `<test>|shared`, and names the Hypothesis tests in
`varies-*.txt`. `testmap` writes, beside map.json, `lines/<module>.json` ({"tests": [id], "lines":
{line: [index]}, "shared": [line]}, a line run outside any test or by a shared fixture among the
shared) and `lines/_known.json` (every test measured, and those that vary). `run --map` with the
map's lines makes its modules' changes and their diffs as mutmut does, finds each change's lines
in its function (as `line_of` does), takes each statement whole (a compound statement's header,
a handler's types), and writes each change's tests, those that vary added, for its session; a
change in its function's signature or decorators, in a function whose decorator caches or that
keeps state between calls (a `global`, a `nonlocal` of a name it doesn't own, or an item or
attribute stored on a name that is neither a parameter nor its own local; a nested function
sharing the call's own locals keeps nothing past it), on a shared line, or whose lines aren't found gets no file and runs every test of its function.

**The config** is TOML, checked against `mutation-config.schema.json` (each field's meaning is
there), and holds only what is the project's own:

- where things are: the root, the project folder, its layout, the package, the tests' folder and
    what else they read, the scratch folder (git ignores it), the records' folder;
- which tests a run never uses: the slow ones (a pattern on file names) and the unfit list (test
    files or single tests by id, each with its reason), and the modules never mutated;
- how its tree is made ready (`install`), and when a run works in place;
- the variable its tests read to keep one part of themselves, for the stats' parts (`ci.part_env`);
- the cap on a change's tests (`change_minutes`), and the memory a change's worker may use
    (`worker_gb`);
- the text nothing reads, never mutated (`unread_text`);
- how modules map to areas: a function of the project's (`module:name`) or the package's first
    folder, the default area, and the prefix left off records' names;
- the CI side: the repository and workflow the baseline starts, and its jobs' shape (minutes,
    workers, the run's memory limit, the most jobs a run takes), as the project's workflow runs
    them;
- the command the project calls it by, for its help and the commands its messages suggest.

**The workflow** is the project's own. It runs `testrun` in parts and uploads each part's
`<scratch>/testmap/`, and beside them `stats --part k/n` in parts, uploading each part's file;
then a plan job runs `preflight`, `testmap`, `stats-merge` and `plan` (with the inputs `areas`,
`jobs`, `parallel`, `rest` and `changed`, as `baseline` dispatches them) and uploads `map.json`
with the map's `lines/`, the merged stats and `<scratch>/rest/`; then a job per planned job runs
`run <modules> --map ... --stats ...` (`--only-file` for a job that runs some changes, `--workers`
its `workers` when the plan names them, `--limit` the config's `ci.limit_gb`) under a time limit, and `export`, uploading the result as `mutation-<job name>`, which `gather`
downloads.

**Its tests**, `test_mutate.py` beside it, run with pytest alone, against a tiny project in a
throwaway repository (and a flat one beside it) and stand-ins for mutmut, gh and the tree's
install; where mutmut itself is
installed at the launcher's pinned version, one runs it, with and without the launcher, on a
small project and compares every change's outcome.

## Adopting this skill

- A project's own docs keep only what is its own: its commands, where its records live, its areas,
    and the cases it always settles one way. They link here for the rest rather than restating it.
- A project that already has a mutation process compares it with this skill first. Each place they
    disagree is a walk thru question for the user, and nothing changes until it is answered.
- A rule the project keeps on purpose is written in its docs as an **override**, with its reason.
