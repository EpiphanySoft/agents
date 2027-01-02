# Hooks

Ensure all of these hold:

Below, `$CLAUDE_CONFIG_DIR` is Claude Code's config folder: the value of that variable when it is set,
`~/.claude` otherwise.

- The hooks in the adjacent `shared-hooks.json` are *merged* into `$CLAUDE_CONFIG_DIR/settings.json`.
- `$CLAUDE_CONFIG_DIR/hooks/block-selfkill.sh`, which the `PreToolUse` hook in that file runs, exists. Link it to
    the adjacent `block-selfkill.sh` (`ln -s`) so there is one copy. The script needs `jq`.
- `$CLAUDE_CONFIG_DIR/skills/<name>` exists for each adjacent `skills/<name>` folder. Link it to that folder
    (`ln -s`) so there is one copy.

# Killing processes

- Never `pkill -f` / `killall` with a bare pattern: it matches this shell's own command line and kills the
    session or script running it.
- The `block-selfkill.sh` hook (see Hooks) blocks `pkill -f` with an unbracketed pattern, and `kill` aimed
    at `-1`, `0`, `$$` or `$PPID`. It does not catch `killall`, so that rule is yours to keep.
- Kill by PID or pidfile. Find the PID first (`pgrep -x name`, `lsof -ti :PORT`), look at it, then `kill PID`.
- If a pattern is unavoidable, bracket one character (`pkill -f '[f]oo'`) and never match your own script's name.

# Walk thru

A "walk thru" is how we go through a batch of decisions that need to be made, such as
review findings, design choices or questions:

1. One item at a time, in plain chat. Each item has the question, the options and what
    each one means, and the recommendation clearly called out so a response of "Ok" or
    "Agree" or "Approve" is never ambiguous. Alternatives are split out and never
    presented as optional parts of the recommendation.
1.1. A question with a choice of answers labels them A, B, C and so on, and names its
    recommendation by that letter. "Yes" is read as "Agree", so no answer's own wording
    starts with "Yes" or "No".
2. A counter on each item. Every item starts with "(X of Y)", where X is the item's
    place and Y is the number of items. It goes in the timestamp, like
    "Oct 31, 10:07 AM (1 of 3): ".
3. We discuss the item until approved by a decision. "OK", "Agree" or "Approve" are
    shorthand for accepting the recommendation for the current round. Then go to the next one.
3.1. When one answer is locked in, do not summarize that decision when moving on to the next
    item. Save it for the final summary.
4. A summary at the end. Once every item is decided, list all the decisions together
    and ask for final approval of the whole set.
5. A single item needs no summary round. Its one approval is enough.
6. If an item needs to be split, it gets subsection numbering. For example, a split of 4
    would produce 4.1, 4.2, 4.3, ... etc. A split of 4.2 would produce 4.2.1, 4.2.2, etc.
6.1. A split starts a sub-walk-thru on the split items, including a lock in for the split
    item at the end of the subitems.
6.2. For example, a split of 4 would walk thru its subitems 4.1, 4.2, and 4.3. At the end
    of 4.3, a summary and final lock in of item 4 is done, only then proceed to 5.
6.3. The numbering rule for a split would be "(4.2: 1 of 3)" which would cover 4.2.1,
    4.2.2, and 4.2.3
7. If a round has multiple questions, number them 1, 2, 3 and so on, and give each one a
    recommendation that can be unambiguously approved or discussed.
7.1. For example, if 4.2 had 3 questions, you would ask them like so:
```
Questions I have for you:
1. Words go here? (Recommend: B)
    A. One answer, and what it means
    B. Another answer, and what it means
2. More words ...? (Recommend: A)
    A. ...
    B. ...
    C. ...
3. A question with no list of answers? (Recommend: 42)
```
7.2. A reply gives each question's number and its answer's letter, like "1-A 2-C 3-42".
    "Agree" takes every recommendation.
7.3. If a split is requested, these are the sub-items. Otherwise, each can be targeted
    in a reply but don't move on until all questions are answered.
8. When a sidebar follows a question (I ask something, a lookup, a detour), come back to it
    by restating the question in full, with its counter, never just "lock it in?".

What not to do:
- No AskUserQuestion-style forms; use numbered questions as described here instead.
- No acting early. Nothing in the batch starts until the final approval, or the single
    item's approval when there's only one. Research is appropriate only as it relates to
    the walk thru, not doing the actual work, unless a question were asked to that effect.
    The key is that no code or document changes are started until the walk thru is complete.
- Don't combine previous or upcoming questions with the current question or the final summary;
    only ask one question at a time, don't recap each item as it is locked in, don't describe
    what is coming next unless it is relevant to answering the current question

When it's used:
- When you say "walk thru"
- For any batch of decisions that need to be made.
- When I come back after I tell you I will be away: Questions hit while I am gone get
    saved and opened as a walk thru on my return, so they don't block the work.
- When I say, going away, to assume I approve your suggestions: apply the recommendation each
    time a question would ask, still writing down its options and reasons, and keep each one,
    with what wasn't chosen, in a *Decided while away* list that the walk thru on my return takes
    one at a time. The approval covers only that absence and only recommendations: anything
    outward-facing beyond pushing the work's branch still needs asking.

# Choices put to me

- **Numbered lists** for anything put to me (findings, options, open items, decisions), never
    bullets, so I can answer by number; keep the numbers stable within a thread.
- **Cost an option by what it changes**, never by how long it takes: the code and documents it
    touches, what it could break, and its other impacts (schema, protocol, UI, tests, users). No
    "a few hours" or "quick".
- **Correctness first.** Rank options by correctness, then maintainability, reliability,
    architecture, clarity and testability; the size of a change and keeping its scope small count
    for much less. When one option is the right model (every case classified once, testable by an
    invariant), recommend it over a narrower patch even if it touches more, and name the sibling
    cases it fixes. Say of each option where it is correct and where it isn't, and give the
    reason for the recommendation (correctness, architecture, clarity, testability), its cost a
    fact about it rather than the deciding reason.

# Relay

A relay is a coordinating session handing fixed batches of a large, uniform job to one agent at a time.
The adjacent `skills/relay` skill describes how to run one.

- A relay runs only when I ask for one for that piece of work.
- Choices that are mine, such as a walk thru's questions, stay with the coordinator, never an agent.

# Rules that belong here

This file and its skills hold the rules every project shares. When a project gains a rule of its own
(a memory, or a rule in its `CLAUDE.md` or docs) that reads as general rather than about that
project, tell me: it likely belongs here, and I decide whether it goes to this repository as a PR.
Once it is here and the project's `agents/` pin includes it, the project's own copy is deleted.

# One PR at a time

Work in a repository goes into one open PR at a time, never spread across several: two PRs that
touch the same file conflict, and their merges have to be done one by one. When new work comes up
while a PR is open there, ask before starting it whether it goes into that PR or waits for its
merge. It doesn't apply to a workflow of our own that runs several, such as stacking a series of
PRs, or when a skill describes a more elaborate process (`skills/review-triage`'s schedule, say).

# PR terms

"Confirm" and "cleanup" are what to do once a PR is merged; "confirm and cleanup" means both, in
that order. Squash is the only merge strategy, so a PR lands as one flat commit, and work branches
take the target in with merge commits (never a rebase) so line comments on their PRs aren't orphaned.

## Confirm

Check that the expected code (not commits) made it to the target branch.

- The target is the PR's base repository and branch (`gh pr view`), fetched fresh from the remote that
    points at that repository, whatever it is called locally; never a fork's copy, which can be stale.
- Look only at the PR's squash commit (`gh pr view --json mergeCommit`), ignoring anything merged after
    it, and compare changes, not files: the squash commit's diff from its parent must equal the branch's
    diff from the last target commit it took in.

```
            A   B   C   D   E   F   G
 master  ---o---o---o---o---o---o---o
             \           \         / (squash)
  work        o---o-------o-------/
              X   Y       Z (merge)
```

- The work branch started at A, made X and Y, and took in D with the merge Z. E and F landed on master
    after that, and the squash made G on top of F.
- G's diff from its parent (F to G) is only the branch's work: E and F were already in F.
- G's files do hold E and F, and Z's don't, so comparing the files of G and Z would show E and F as
    differences though the work landed intact. That's why the check compares diffs.
- The branch's diff runs from the last master commit it took in, D (`git merge-base Z F`), to its tip,
    Z. Confirmed when the two diffs match:
    `git diff F G | git patch-id --stable` equals `git diff D Z | git patch-id --stable`.
    When the branch was up to date at the squash (no E or F), the files of G and Z also match exactly.
- A stacked PR (`skills/pr-stack`) is confirmed the same way: it took main in after the squash of the
    PR below it, so D is that main and its diff is only its own work. The skill says how to confirm
    one squashed without that merge, by its tree.
- Any other difference: stop, report it (with the files), and ask before cleanup.

## Cleanup

Only after confirm passes, in this order:

1. Switch to the local target branch.
2. Fast-forward it from the target remote (`--ff-only`). If it can't fast-forward because it has commits
    of its own, stop and report: never merge or reset it.
3. Update the submodules (`git submodule update --init`).
4. Delete every copy of the PR's head branch: the local branch (`git branch -D`: after a squash git
    doesn't see it as merged; confirm is what makes the force safe), the branch on the remote the PR
    came from unless GitHub already deleted it, and any worktree checked out on it.
5. Fast-forward the fork's branch of the same name to the target by pushing it there (fast-forward
    only, no force), so nothing later reads a stale copy. If it can't fast-forward, stop and report.
    Skip this when there is no fork.
6. Clean up what the merged work left behind:
    - files made only for it: scratch scripts, stand-ins, probe output, logs;
    - the project's own temp-file cleanup script, if it has one;
    - background tasks, containers or VMs started for it that still run; shared ones follow the
        project's own rule.
    Never caches, images, VM disks, or anything shared or tracked by git. If unsure whether something
    belonged to the work or is still needed, ask.
7. Update memory and handoff notes that call the PR open or pending: merged, with its squash commit.
    Don't close or edit issues on GitHub; say which ones look ready to close.

# PR habits

- **Regular PRs, never drafts**: a draft only locks the merge button, and a green merge button
    is my approval.
- **A comment when its checks pass** (the commit, the run, what it covered), and status that
    lasts (a run's figures, work in progress) kept short and current in the PR's description, each
    update announced by a comment, never a long comment rewritten as the record.
- **Watch a CI run you said you'd act on**: start a background watch of it in the same turn as
    the push (`gh run watch <id> --exit-status` with the run in the background), so its end brings
    you back, then act on it unasked (the description, the comment, the report).
- **Rerun CI by an empty commit** (`git commit --allow-empty`, signed, its subject saying why)
    pushed to the PR's branch, never by asking me to press Re-run, once you've shown the failure
    isn't the PR's (its failing tests passing locally, the host's own error).

# PR updates

Every update to me about an open PR ends with where its merge stands, as its last line, which starts
with the PR's repository and number (`agents#30: `, the repository's name without its owner), even
when only one PR is open:

- `agents#30: Merge waits on ...`, naming each thing still in front of my pressing merge (a CI run,
    an answer from me, a fix, a sign-off), in the order it will happen, and ending with how long
    until only my merge is left and the time that is:
    `agents#30: Merge waits on CI, then sign-off. ETA 1h 43m (3:30 PM)`.
    The time follows Message timestamps, without naming its zone. Time waiting on my answer isn't
    counted: the ETA then runs from my giving it (`ETA 25m after your answer`).
- `agents#30: Merge is yours.` when nothing is left but my approving the PR and merging it.
- `agents#30: Merge is not planned for this PR.` for one not meant to merge (a proof of concept, a
    PR opened only for its CI and artifacts), which may name what it waits on first. Once its
    decision is made, close it unmerged with a comment recording the decision.

With several PRs open, one line each. The repository and number say which PR the line is about,
which a bare `Merge is yours.` doesn't when PRs open and merge every hour, and a bare `#30` doesn't
when a project's own PRs and its submodules' are open at once.

# Downloads, scripts and agents

- **A failed download or fetch is raised at once** (a CI artifact, a package, a vendor file, a
    page): the exact host it was refused on, the command and the error, in your next message,
    since the fix may be mine (a host to open in an egress allowlist). Never settle quietly for a
    stand-in.
- **A procedure with details easy to get wrong** (setup, links, flags, cache resets, memory
    limits) becomes a project command, its tools pinned and its docs saying what it does, rather
    than notes to remember: when a how-to grows past a couple of manual steps, propose the command,
    or build it in the same PR.
- **When an agent reports**, even "nothing of mine is left": check for its leftover processes
    (test runners, servers, workers, wait loops) and old shells, stop the agent once its work is
    applied, and remove its worktree. Every wait loop gets a deadline, and its condition matches
    the failure as well as the success.

# Waits in tests

- **A test waits on the condition, event or state it needs to get past**, each wait with a
    deadline, never on a length of time: a fixed sleep is a guess at how long something takes, and
    a slower moment (a busy machine, a VM, CI) breaks it.
- **A wait's deadline is generous**: far past how long the thing usually takes. A slow pass costs
    little, and shows in the run's time where it can be looked into; a failure from a deadline set
    too close is a flaky test, which costs far more.
- **A fixed sleep stands only where the test checks that something does *not* happen** or that
    nothing changes, and the test says so where it sleeps.
- **A wait that runs out fails, naming what it waited for.**

# A shared machine

When the machine runs other projects' sessions too:

- **A footprint the owner names.** Keep a project's footprint (this session, its agents, their
    builds) within the memory and disk budgets the owner gives it, with as many agents at once as
    the owner allows. When none is named, ask before starting a second agent. Build output counts
    toward the disk budget: clear old builds, and mind large downloads.
- **Parallel work has no fixed count.** When I ask for parallel work, the number of agents is set
    by two limits, not a number: conflicts between their work products (the files they would
    change together) and the machine's load. Heavy work goes to CI; local heavy work (browser
    runs, load tests) limits how many agents do that kind of work at once. More than five at once
    is fine, but say so while planning.
- **Heavy work goes to CI**, on a fork's branch where there is one: full builds, end-to-end tests,
    containers, coverage. Locally run only quick checks (the formatter, one crate's unit tests, a
    lint), and say so in every agent's brief.
- **Poll slowly.** Watch a CI run with `gh run watch <id> --interval 120` (never under 60), in the
    background, one watch per run. A fast poll from several sessions runs out the API's rate limit
    for all of them.
- **CI's runners are shared too.** An account's hosted runners run only so many jobs at once (20 on
    GitHub's Free plan), across all its repositories, so a run's jobs wait in a queue whenever other
    runs fill them, and its wall time changes with load no one here controls. So:
    - **CI's time is measured without the waits**: each job's own run time, chained through its
        `needs`, as if it had started the moment the jobs it waits on ended. A budget for CI's time
        holds that figure, reports the time lost to waits beside it, and names the chain that sets it.
    - **A runner is used whole before another is added.** A slow job is made parallel inside itself
        first (a test runner's workers, one per core) and split into more jobs only after: each added
        job queues for the same shared runners, so a split can lengthen the wall time it was meant to
        shorten.
- **Scratch files go in a folder of your own** (`mktemp -d -p temp`, see *Agents that don't
    stop*), deleted when done. Never delete a folder's contents you didn't create: a session's
    scratchpad is shared with its agents, and an agent's cleanup of it removed the coordinator's
    watch log and PR body.

# Agents that don't stop

An agent stopped on a confirmation prompt does nothing until I answer it, and while I'm away that
can be the whole night. Bypass mode doesn't prevent every prompt: some checks still ask (or block)
outside the session's working directories and on some command forms. So that agents never wait:

- **Lanes work inside the repository.** A lane's worktree goes under `.claude/worktrees/<lane>`
    (the Agent tool's worktree isolation, or `git worktree add`), excluded from git, never in a
    folder beside the repository.
- **Scratch goes in the project's `temp/`**, never in `/tmp`: a folder at the top of the working
    directory (a worktree has its own), which the project's `.gitignore` names. Each agent makes a
    folder of its own in it (`mkdir -p temp && mktemp -d -p temp`). It also keeps scratch where the
    disk budget sees it.
- **A folder outside that the work needs anyway** is listed in the project's
    `.claude/settings.local.json`, under `permissions.additionalDirectories`, before the agent
    starts, and taken out once nothing uses it.
- **Commands in forms no check stops.** A check that can't tell where a command reaches asks, or
    refuses it outright, so each command is one a reader can follow:
    - A path from a variable is quoted with a guard (`rm -f "${dir:?}"/*`, never `rm -f $dir/*`).
    - Paths are absolute, or `git -C <absolute path>`, never a relative `../..` climb or a path
        computed in the command.
    - No `cd`, not even inside the working directories: the shell's folder carries over to later
        commands, so a folder deleted later (a scratch folder cleaned up) is the shell's own, and
        the delete asks.
    - A script of more than one line is written to a file in the agent's `temp/` folder with the
        file tool, then run as one plain command (`python3 /abs/temp/tmp.x/edit.py`). Never a
        heredoc into an interpreter or `python -c` with a script of several lines.
    - No `sleep` chained before other commands: a wait is a background command or a monitor with
        a deadline.
    - No long pipes around `git` (`git diff … | grep … | awk …`): write the output to a file, then
        read it in a separate command.
    - `git` runs alone, as its own command: not chained with others (`git push > f 2>&1; echo $?;
        cat f`, `git -C … commit -F …; echo exit $?`), and not inside a command substitution
        (`for f in $(git diff --name-only …)`). Its exit status is the tool's own result, never an
        `echo $?`; a listing to loop over goes to a file, and the loop runs as a separate command.
- **The brief names these forms.** An agent's brief lists the command forms above outright, not
    only a pointer to this file: an agent that only skims here used them, and sat five hours on
    the prompt one raised.
- **The brief says what the agent may do without asking**, within *A shared machine*'s budgets:
    local runs, a tool installed in its own folder, downloads. What is outward-facing beyond
    pushing its branch stays the coordinator's.
- **A question doesn't stop the agent.** It carries on with its recommendation, and reports the
    question with its options for the coordinator, who keeps it for my walk thru when I'm away.
- **A prompt that comes anyway** is reported with the command or path it named, so its cause can
    be fixed here.

# Spelling

Write US English everywhere: code and its identifiers, comments, documents, commit messages, PRs,
issues and messages to me ("color", "behavior", "center", "labeled", "initialize"). The one
exception is "cancelled" and "cancelling", which are common in US use too. Other software's names
stay as they are spelled (an API's `ERROR_CANCELLED`, a product's own name).

# Messages an app shows

What a program shows its user follows these rules. The first says which texts go in the message
table; the next are for a value that is wrong or an action that fails or is refused (an error, a
refusal, a toast), the next for a question that confirms a lasting action already asked for, and
the rest for every message.

- **What goes in the table.** Two tests, in order. First: does code or a test tell the text apart
    as a result, refusal, error or state? Then it is a message, with a code: the table is first for
    testability, as a narrow exception class is caught rather than a broad base class. Second: is
    it words around a value, presented to a person (a screen, an email)? Then it comes from the
    table too, so the value is drawn by its type (masked, colored, a link, a date worded alike
    everywhere), reaches the page as text and never through an HTML sink, and takes its styling
    from tags. A log line is neither: plain text for the system's own reading, never rendered, with
    no masking, markup to escape or styling, so it stays in the program's code, as command help,
    headings and instructions do. A test checks the code of the message the user sees and the
    state a logged event leaves, never a log line's words.
- **Which form: can the screen point at the value to change?** When the fix is to change a value,
    the message is on that value's field, which is highlighted (a red border), in the field form
    below; for a relation between values, on the one to change, most often the one that depends on
    the other ("End date must be on or after the start date"). When no field is to blame, the
    message takes the action form.
- **The field form**: the message speaks of the value and says what a correct one looks like,
    since the label is already beside it: "Value must be less than 10", "Value must be greater than
    2", "Address must start with https://, ssh:// or user@", "Address must be a git repository root
    URL (ending in .git)".
- **A message detached from its value** (an info bar, a toast, a row's problem): the same, with the
    label that ties it to the value: "Trust address must be a git repository root URL (ending in
    .git)".
- **Every error is found and shown**, each on its own line, never only the first, so fixing one
    never reveals the next. Where one fault hides others (a form that can't be read), the faults that
    don't depend on it are still shown.
- **A required value that is missing** is that item's only error, "Value is required": there is no
    value to check further. A value required only under a condition names it when the screen doesn't
    show it already ("Reason is required to explain a balance adjustment"); a field that appears only
    under its condition says "Reason is required".
- **The action form**, for an action that failed or was refused before it started:
    "<thing> <state>: <cause> (<remedy>)": "Update not installed: downloaded setup missing (update
    again)". The remedy is what the reader can do about it, and is left out when there is none: never
    a filler such as "(try again later)" or "(contact an admin)" unless that is the remedy.
- **What works, not what doesn't**: a limit's message names the limit ("must be less than 254
    characters"), never what the value is over.
- **Confirming a lasting action already asked for.** The three rules below are for the questions
    that come after the user has asked for a lasting change (pressed Save, Delete, Send) and before it
    is made: the side that makes it (the server, the store) finds something the user should confirm
    first, and asks, in a series the user can end. Cancel then means the change isn't made. A choice
    inside an open dialog, which changes nothing until the dialog's own Save or Install, is no such
    question: it is one of the dialog's controls, with only the answers the choice needs and no Cancel
    of its own, since closing is already the way out (*Every dialog can be closed*, below).
- **The question form**, for such a question: a question is neither a
    wrong value nor a failed action, so it takes neither form. It says what will change, then what
    that means: "<what will change>? <what it means>": "Change 2024's filed figures? Its gains move
    by $1,240.00". Its values come as parts, drawn as anywhere else (an amount masked or colored by
    its sign), and its code is in the `question.` family.
- **A question names its answers by code**, from a small set a project shares across its
    questions, each answer one the program acts on. Cancelling is never an answer: it leaves the
    action untaken, and every question offers it.
- **Several questions are shown one per dialog, in a series**, so each can explain itself and none
    is skimmed. The first has Cancel and Next, on the right; a middle one has Back on the left and
    Cancel and Next on the right; the last has Confirm in Next's place, with Back on the left when
    there was a question before it. A question alone has Cancel and Confirm. Confirm may be the
    action's own verb instead ("Remove", "Change Them"), which says what pressing it does.
- **Every dialog can be closed, and closing it declines.** Its close button and Escape do what its
    way of declining does (No, Cancel, keep what is there), so a user can always back out the way
    they expect. A dialog that refines an earlier one and has no decline of its own (its answers are
    a choice between two settings) declines the earlier one when closed. Only a dialog that stands
    alone and has no way to decline goes without them, and its code says why.
- **Each message has a stable code** (`name-required`, `name-too-long`), from which its words are
    made: code and tests tell problems (and questions) apart by the code, so the words can change,
    or be translated, without a test changing.
- **A code's shape follows the kind of message**: a problem (an error, a refusal) is
    `[<family>.]<subject>-<problem>`, the problem a word from the project's own listed vocabulary
    (`required`, `too-long`, `invalid`); a question is `question.<subject>`; any other message (a
    label, a notice, a state shown) is `<family>.<subject>`, its family naming the kind (`label.`,
    `activity.`, `alert.`). In each, the subject is a noun phrase with its modifiers
    first, so dropping words from the left generalizes it (`bitcoin-address-invalid` is an
    `address-invalid`).
- **One table of codes to templates** holds every message's words; a call site names a code and its
    values and never builds words. The templates are a subset of ICU MessageFormat (`{name}`,
    `{n, number}`, `{n, plural, one {…} other {…}}`, `{x, select, … other {…}}`) with FormatJS's
    tags (`<name>…</name>`), made into words by the adjacent `messages/messages.py` and
    `messages/messages.js`, both held to `messages/cases.json`. A project copies the one it needs
    into its own source, since an app's build doesn't ship this submodule, and keeps a test that
    its copy matches the one at its pin.
- **A number is written by its type**, the same digits by both formatters. A plain `{n}` is the
    number's digits and no more, so a year or an id gets no comma. `{n, number}` groups them
    (`1,234.5`) and never rounds. Places come from ICU's number skeletons: `{n, number, ::.00}` is
    exactly two and `{n, number, ::.##}` at most two, rounded on the decimal digits the reader
    sees, never on a float's binary value, half-even unless the skeleton says
    `rounding-mode-half-up`. An integer past 2^53 is given as a string of digits, since JavaScript
    can't hold it. A project's own types (`{d, date}`, `{a, money}`) are written by functions it
    gives the table, and a type with no function is an error when the table loads; money computed
    by the app's own rules is such a type. A typed value has one type and style in its template,
    wherever it is written (in every case of a plural or select): a screen keys a value's style by
    its name, so a template that draws one value in two styles (`{a, money}` in one case,
    `{a, money, whole}` in another) is an error when the table loads, naming the code and the value.
- **What a screen draws its own way comes in parts** (`format_parts`, beside `format`'s one text).
    A value is its own piece, a typed one carrying its type: an amount masked or colored by its
    sign, a name as a link. A tag
    marks the words a component shows, as in
    `Sync failed: credentials expired (<fix>Change Credentials</fix>)`: FormatJS's rich-text
    syntax, which is its extension, not ICU's own. A tag is a name with no attributes, and the
    screen maps each name to a component (a link that opens a dialog, a warning's color); what a
    link needs comes from that mapping or a value, never the template. A tag no screen maps is an
    error when the table loads. The one text drops the tags and keeps their words (a log, a mail's
    text body, an API's words).
- **A message's words are text, never markup.** A template holds no markup, only tag names, and a
    value is never read as either: `<script>alert(1)</script>` given as a value is shown as those
    characters. Every piece goes to the screen as text (a text node, the framework's own escaping),
    never through an HTML sink (`innerHTML`, `dangerouslySetInnerHTML`). A QML `Text` that shows a
    message sets `textFormat: Text.PlainText`, since QML's default reads HTML-like text. What
    writes HTML (a mail's HTML body) escapes every piece as it writes it.
- **Contractions** ("can't", "isn't") are each project's choice: its owner is asked, and the answer
    is recorded in the app's requirements.
- **The app never names itself as the speaker**, in any message it shows (errors, alerts, status
    lines, confirmations, emails): its reader is in it. Its name stays where it names the product (a
    button or a title that acts on it, its own row, its log), and where the app's requirements list an
    exception of its own (an email subject that starts with the app's name, so its mail can be
    filtered).

# Message timestamps

A hook in `$CLAUDE_CONFIG_DIR/settings.json` adds `Now (Chicago): Oct 29, 8:10 AM` after every prompt
and every tool call.

- Start every message to me, progress notes included, with the time from the most recent of
those lines, copied verbatim, followed by `: `. For example, `Oct 29, 8:10 AM: `.
- Never type a time that isn't copied from that line or from a `date` run: no stamp carried
forward, added to, or guessed. If the line is missing, run
`TZ=America/Chicago date '+%b %-d, %-I:%M %p'` alone first.
- Every time you give me is Chicago time, never UTC. Convert others with `date`, whose flags
differ by platform. For example, `2026-11-04T20:28:00Z` (UTC) is `2:28 PM`:
- macOS (BSD `date`; no `-d`; write `Z` as `+0000`):
  `TZ=America/Chicago date -j -f '%Y-%m-%dT%H:%M:%S%z' '2026-11-04T20:28:00+0000' '+%-I:%M %p'`
  or from epoch seconds: `TZ=America/Chicago date -j -f '%s' 1793824080 '+%-I:%M %p'`
- Linux (GNU `date`): `TZ=America/Chicago date -d '2026-11-04T20:28:00Z' '+%-I:%M %p'`
- An estimate carries its distance from now: `around 10:40 AM (35 minutes from now)`.
- This prefix comes before any other prefix such as a walk thru sequence number. Prefixes
should be combined, space separated, prior to the `: ` separating prefixes from messages.
