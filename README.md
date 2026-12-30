# AI Agent Configuration

Personal Claude configuration (`CLAUDE.md`, shared hooks, and the scripts), and the skills in `skills/`:

- `skills/relay`: a coordinating session hands fixed batches of a large, uniform job to one agent at a time.
- `skills/mutation`: mutation testing, from the baseline and its records to settling each surviving change.
- `skills/review`: a code review against the requirements, from Phase 0's proposal to filing its findings.
- `skills/review-triage`: what follows a review: its findings sorted, batched into work units and scheduled, and the schedule run.
- `skills/pr-review`: a review of one open pull request against its requirements, posted on it as COMMENT reviews.
- `skills/pr-respond`: the author's side of a pull request: answering its open comments by fixing, replying and pushing.
- `skills/pr-stack`: pull requests stacked so the owner's merges are mechanical, and the CI shortcut that passes a stacked PR's main merge at once.

And beside them:

- `messages/`: a message's words made from its code, in a subset of ICU MessageFormat, as one text or in parts (each value its own piece, each tag holding its pieces) for a screen that draws them its own way; text, never markup. Numbers are grouped and rounded on their decimal digits, the same by both, and a project's own types are written by its functions: `messages.py` and `messages.js`, both held to `cases.json`, which gives each refusal's words too.
- `mutation/`: the mutation records (`skills/mutation`, "The records") of the area `messages`, which is `messages/messages.py`: its first run (`baseline-messages.json`), that run's survivors (`survivors/messages.json`) and the settled run (`messages.json`), with the equivalents left and why. A record's `made` says how its run was made, to make it again when `messages.py` changes.
- `.github/workflows/tests.yml`: every test here, on each pull request and push to master, with what the tests reach measured.
- `pytest.ini`: pytest's settings for those tests. This folder is pytest's root wherever it is checked out, so a submodule or a worktree inside another project reads none of that project's settings, and `temp/` (scratch) isn't collected.
- `ci/`: that measure. `coverage_report.py` runs the tests measured (the Python by coverage.py, the JavaScript by node's own V8 coverage) and totals the lines and branches reached by area: each skill, `messages`, `ci`. `coverage_impact.py` makes, from two of those totals, the "Test coverage impact" table a pull request's description ends with: the areas the pull request set out to change, moved or not (`--area`), any other area that moved, a subtotal for each group of areas a project's `totals.json` names, and the total. It reads this repository's runs, or any project's (`--repo`, `--workflow`, `--artifact`), and for a head whose run passed by `skills/pr-stack`'s CI shortcut, which measures nothing, the run that tested its tree.

## License

MIT, in `LICENSE` (copyright EpiphanySoft): the terms a project cites for a file it copies from here, such as `messages/messages.py`.
