# Default-branch watch

A daily, read-only read of the required checks on every repository the `gh` login owns. It finds a required check that is red on a default branch, whether or not a pull request is open, and prints it until its delivery is acknowledged, the check turns green, or the repository leaves coverage. Design and rationale: nisavid/pipelines#83.

## What it reads

- The login's own repositories that are not archived and whose default branch has required checks in force, from classic branch protection and from the branch's rules, minus an exclusion file of repositories to leave out: one `owner/name` or `name` per line, any case, `#` starts a comment. An entry that matches nothing is ignored; `--dry-run` lists such entries. A repository whose rules read answers 404 contributes no checks from branch rules, though checks from classic protection still count, and its open items stay offered. Any other failed read is reported as an error for that repository, and the run goes on. A failed inventory page keeps the repositories already read.
- For each covered repository, the check runs on the default branch's head commit from the REST check-runs list, across all check suites up to GitHub's limit of the newest 1,000. One more request per covered repository counts the head's suites, and a head over the limit is an error (see [What it does not see](#what-it-does-not-see)). A required check that has no completed red or green check run is read from the commit's statuses. A check run from another branch at the same commit, such as a pull request cut at the branch's tip, counts like any other. The latest completed result of each required check wins, with the check-run id breaking a tie in time. Checks are matched by name only, not by the app that reports them.
- Never the commit's status rollup, which leaves out scheduled runs.

Red is `failure`, `timed_out`, or `startup_failure` (for a commit status, `failure` or `error`). Green is `success`, `neutral`, or `skipped`, which is how GitHub counts them for a required check. Anything else, including cancelled, in progress, and no result at that head, is no observation and leaves the recorded state alone.

It uses GraphQL queries and REST GET requests only, one at a time, each with a two-minute timeout. It reads the rate limit first and stops below 1,000 core requests remaining. It names no repository and no host path: the owner is the `gh` login, and the state folder and exclusion file are arguments. `scan` makes the state folder owner-only, and the ledger, lock, and log are owner-only files.

## Commands

```sh
python3 -I tools/default-branch-watch/watch.py scan --state-dir DIR [--exclude-file FILE]
python3 -I tools/default-branch-watch/watch.py scan --dry-run [--state-dir DIR] [--exclude-file FILE]
python3 -I tools/default-branch-watch/watch.py mark-sent --state-dir DIR ID...
python3 -I tools/default-branch-watch/watch.py ack --state-dir DIR [--ref TEXT] ID
```

`scan` prints nothing on a quiet day. Otherwise it prints one block per item: repository and its visibility, check, branch, the red run's link and time, the commit when the item was found, the event that started that run (as GitHub names it, or `unknown` when the link is not to an Actions run or that read fails, neither of which is an error), the delivery state, and the item id. If a run could not read a repository's visibility, the last one read is printed. For a check that is a commit status, the link is printed only if it is a plain `https` URL on one line. The ledger and the log line are written before anything is printed. `scan` makes the state folder if it is absent; `mark-sent` and `ack` do not. It exits non-zero if it reported any error, with the errors on standard error; items from the reads that worked are still printed and kept. If the ledger or the exclusion file cannot be read, it reads nothing from GitHub and offers nothing; it prints the error (after an all-zero summary under `--dry-run`).

`--dry-run` prints what would be offered, plus a summary on standard error that lists the required checks with no result on the default branch, and writes nothing.

## Once only

The ledger in the state folder holds one open entry per repository and check for as long as the check stays red, across new commits. Each entry is one of:

- `pending`: found, not yet delivered.
- `sent`: `mark-sent` recorded a delivery; run it when the message goes out. It is offered again if 20 hours pass with no `ack`, so a daily run repeats an unconfirmed item.
- `acknowledged`: `ack` recorded that the recipient confirmed it (run it only then, since it stops the resend), and may add the repository's own record with `--ref`. It is not offered again.
- closed: a green head, or a green after the entry's red at the head, moves it to a history list with its `closed_at`. A red after that green is a new entry with a new id, even when both fall between two runs on the same head. `ack` finds closed entries too.

An entry keeps the time it was found, its first and last send (also when `mark-sent` runs after `ack`), the time it was acknowledged, and any `--ref`, so the time from failure to delivery survives the repair. The first send and the acknowledgement are written once; the last send restarts the resend clock. An entry whose repository or check has left coverage is kept and not offered, unless the inventory was incomplete or the repository could not be read in that run; an excluded repository is never offered. `run.log` gets one line per run whose state folder can be written, quota stops included, counting the repositories and checks that were read. `scan`, `mark-sent`, and `ack` take a lock on the state folder, so an `ack` during a scan waits for it.

## What it does not see

- A check that goes red and green again between two runs.
- A red that follows a green on a commit that is no longer the head. The head is the only commit read, so the later red stays under the old entry until the head itself shows a green.
- A required check that runs only on pull requests: it has no result on the default branch, and `--dry-run` lists it.
- A repository whose rules read fails with anything but a 404: it is reported as an error and read again on the next run. A 404 is not reported: the repository then has only the checks from classic protection, and the only sign is a lower `checks=` count in `run.log` (and a lower `repos=` count if it has no classic checks).
- The checks of a head with more than 1,000 check suites: GitHub lists check runs from only the newest 1,000 and gives no sign of the rest, so the repository is reported as an error on every run until the head moves. None of its entries is opened or closed, and its open items stay offered.
- An entry kept while its repository or check is out of coverage, for example under an exclusion, keeps its state. If an acknowledged failure is repaired and fails again during the pause, the new failure is not offered on return unless a green is read at the head.
- When the red started: the time shown is the first red at the commit read, so a failure that began on an earlier commit started sooner.
- A red on a commit that is replaced before the next read, when the check has no result yet on the new head.
- A renamed repository: the ledger keys on the name, so an open failure is sent again under the new name.

## Tests

```sh
python3 -I -B -m unittest discover -s tools/default-branch-watch/tests
```

The tests make no GitHub call. They replay trimmed responses recorded from commit `0abe2158` of nisavid/computer-use-linux and its `main` rules and scheduled run: a push run of `cargo audit` passed there and a later scheduled run failed, while the commit's status rollup read success. The fake GitHub client fails on a REST read it was not set up for, including a wrong commit, a query string without `filter=all`, or a run that does not exist. A separate test covers the real client's command lines and its error mapping.
