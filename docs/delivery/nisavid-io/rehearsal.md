# Delivery records for nisavid.io production: rehearsal

This is the record of the rehearsal that nisavid/pipelines#94 asks for. It produces each state in [the plan](plan.md) and shows the record line and the recovery that the plan's rules give for it.

It used a stand-in, with no provider project or account and no contact with production. The stand-in has three pieces:

- **Site:** a small static server on the loopback address, or the Firebase Hosting emulator from firebase-tools 15.34.0. Both use a copy of the site's `firebase.json`. The emulator runs with a `demo-` project where only the loopback network device exists, with an empty home folder and only `PATH` and `HOME` in its environment.
- **Deploy tool:** a stub that prints a prepared log and exits with a prepared code.
- **Rules:** a classifier that applies the plan's rules to each scenario's run data, log, and site reads.

The rehearsal shows what the plan's rules yield for given inputs. It does not show that production works.

## Commands

Run these from the repository root, on Linux, with Python 3 and Node.js.

Set up a scratch folder outside the repository. `NODE` must be the real Node.js program, not a version manager's shim:

```sh
DIR=$(mktemp -d); NODE=$(node -p process.execPath)
```

Run the unit tests:

```sh
python3 -I -B -m unittest discover -s docs/delivery/nisavid-io/rehearsal/tests
```

Run all scenarios with the static server. This one command produces every state and needs no installation:

```sh
python3 -I -B docs/delivery/nisavid-io/rehearsal/run.py --out "$DIR/static.json"
```

To run all scenarios with the emulator, first install the tool from the npm registry, with install scripts off:

```sh
mkdir -p "$DIR/tool" "$DIR/home" && echo '{"private":true}' > "$DIR/tool/package.json"
(cd "$DIR/tool" && env -i PATH="$PATH" HOME="$DIR/home" npm install --ignore-scripts --no-audit --no-fund --cache "$DIR/npm-cache" firebase-tools@15.34.0)
```

Then run it. The script refuses to start the emulator where a network can be reached, so `unshare` gives it a network with only the loopback device:

```sh
unshare --map-root-user --net sh -c 'ip link set lo up && exec python3 -I -B docs/delivery/nisavid-io/rehearsal/run.py "$@"' sh --out "$DIR/actual.json" --firebase "$DIR/tool/node_modules/firebase-tools/lib/bin/firebase.js" --node "$NODE" > "$DIR/actual.md"
```

Run one scenario by giving `run.py` a folder that holds only its fixture, here S10. This form was checked against the script and has not been run:

```sh
mkdir "$DIR/one" && cp docs/delivery/nisavid-io/rehearsal/scenarios/S10.json "$DIR/one/" && python3 -I -B docs/delivery/nisavid-io/rehearsal/run.py --scenarios "$DIR/one" --out "$DIR/one.json"
```

Compare an output with [the frozen table of expected outcomes](rehearsal/expected.md):

```sh
python3 -I -B docs/delivery/nisavid-io/rehearsal/compare.py docs/delivery/nisavid-io/rehearsal/expected.md "$DIR/actual.json"
```

`compare.py` compares wording, so it reports `MISMATCH` wherever the wording differs, also where two texts mean the same, and it then exits with 1. `UNDECIDED` marks a scenario that the expected table leaves open, and `EXTRA` marks one of S41 to S57, which that table does not have. The comparison by meaning, under "Expected against actual" below, is the one that decides.

## Recorded runs

- **Unit tests:** `Ran 68 tests in 1.275s`, `OK`. One of them, `test_the_copy_in_the_agent_docs_text_equals_the_plans_list`, reads the plan and checks that its start conditions and their copy in the agent docs text are the same list.
- **Static server:** `57 scenarios, 147 cases. Scenarios by server: no read in the scenario 22, no reply 20, static server 34`. A scenario that uses two servers counts twice.
- **Emulator:** the same 57 scenarios and 147 cases, with the emulator in place of the static server in those 34 scenarios. It predates the change that settled point 9. Every case, the two of S25 included, equals its case in the static run made at that time in every field, apart from the name of the server. The static run recorded above is later, and only it has the settled S25 outcome. The scenario table below holds for both runs, except the S25 row, which holds for the static run.
- **What the emulator served:** where the revision file is absent, and for an unknown path, it served the home page. It served the revision file where there is one, and `robots.txt` with its own content. It also served a dot-named file, which the static server does not.
- **What the emulator tried to reach:** it tried to fetch its message of the day and its remote config, and failed because it had no network. It used no credentials and asked for no sign-in.
- **Comparison by wording:** `compare.py`, run as shown above on the output of the emulator run, printed `MATCH 17, MISMATCH 68, UNDECIDED 25, EXTRA 37` and exited with 1. The 37 are the cases of S41 to S57.

## Scenarios

There are 57 scenarios with 147 cases. A, B, and C are commits on main, in that order, and each contains the earlier ones. X is an older commit that does not contain A. Unless a row says otherwise, the lines are those of A. "Starts" means that the rules let the delivery agent start the deploy at that point.

The third column says how the state was produced:

- **Site read:** the revision file was read over HTTP, from the emulator in one run and from the static server in the other.
- **No-reply port:** the read went to a local port that is closed or stays silent.
- **Stub log:** the deploy step's log came from the stub, for a deploy that finished. The order of the lines in these logs is assumed too.
- **Stopped-deploy log, assumed shape:** the log came from the stub, for a deploy that stopped. No real stopped deploy was seen.
- **Classifier only:** the scenario has no read and no deploy log. The classifier worked from the run data in the fixture.

| Scenario | State shown | How it was produced | What it showed |
| --- | --- | --- | --- |
| S01 | Delivered, same commit; the function (a) went out or (b) had nothing to send | Site read; stub log | "Delivered: the site serves A", with a lag. Recovery: none. |
| S02 | Delivered, a later commit is served | Site read; stub log | "Delivered: the site serves B", with a lag. Recovery: none. |
| S03 | Failed: the change's own checks fail | Classifier only | "Not delivered: failed at Test Elm" and "production unchanged by this run". Recovery: redeploy, which does not start until a fix is in. |
| S04 | Failed: the run (a) failed, (b) timed out, or (c) was cancelled before the deploy step | Classifier only | "Not delivered: failed at Install dependencies" and "production unchanged by this run". Recovery: redeploy, starts. |
| S05 | Failed: checks cancelled, then B is delivered | Site read; stub log | "Not delivered: failed at Test Elm" and "production unchanged by this run", with a carried lag. Recovery: none, because B, the latest main, was deployed since and is recorded as delivered. |
| S06 | Failed: the deploy step errored, timed out, or was cancelled, and (a) neither part went out, (b) one did not and the other had nothing to send, or (c) both had nothing to send | Stopped-deploy log, assumed shape | "Not delivered: failed at Deploy Hosting and Functions" and "production unchanged by this run". Recovery: redeploy, starts. |
| S07 | Failed, but no redeploy is needed: B was (a) deployed and is uncertain, or (b) delivered | (a) No-reply port, (b) site read; stub log | "Not delivered: failed at Install dependencies" and "production unchanged by this run"; in (b) also a carried lag. Recovery: none, because the latest main was deployed since. |
| S08 | Failed, then deploys are switched off and on again | Classifier only | "Not delivered: failed at Install dependencies" and "production unchanged by this run". Recovery: redeploy, which waits while deploys are off and starts once they are on. |
| S09 | The redeploy of a failed commit is skipped because B is on main | Classifier only | "Not delivered: failed at Install dependencies" and "production unchanged by this run" stay on A. "Not delivered by this run: a newer commit carries it" is in the skipped run's summary only. Recovery: none; it is not started again. |
| S10 | Partial | Stopped-deploy log, assumed shape | (a) "Partial: function released, pages not, for this commit"; (b) "Partial: pages released, function not, for this commit". Recovery: redeploy, starts. |
| S11 | Uncertain: the log does not account for one part | Stopped-deploy log, assumed shape | "Uncertain: not claimed as delivered", with what the log shows for each part. Recovery: none. |
| S12 | Uncertain: the log ends early or is missing | Stopped-deploy log, assumed shape | "Uncertain: not claimed as delivered", with both parts not named. Recovery: none. |
| S13 | A commit that was not delivered or partial is delivered later, by (a) B or (b) a later run of A | Site read; stub log; after S06 and S10, a stopped-deploy log, assumed shape | (a) A keeps its earlier line and gets a carried lag, and B shows "Delivered: the site serves B". (b) A's newest line is "Delivered: the site serves A". Recovery: none. |
| S14 | Uncertain: the deploy stopped after the release | Stopped-deploy log, assumed shape | "Uncertain: not claimed as delivered", with what the log shows for each part. Recovery: none. |
| S15 | Uncertain: the run's own check (a) got no reply or (b) could not run | (a) No-reply port, (b) no read; stub log | "Uncertain: not claimed as delivered", with the reason. Recovery: none. |
| S16 | Uncertain: the home page is served in place of the revision file | Site read; stub log | "Uncertain: not claimed as delivered". The home page did not count as a read. Recovery: none. |
| S17 | Uncertain: the run's own check read X | Site read; stub log | "Uncertain: not claimed as delivered", naming X. Recovery: none. |
| S18 | Uncertain, settled as delivered by a later deploy | Site read; no-reply port after S15; stub log; after S11, S12, and S14, a stopped-deploy log, assumed shape | A and B both show "Delivered: the site serves B". Recovery: none. |
| S19 | Uncertain and not settled: B's deploy (a) finished unconfirmed, (b) stopped, or (c) was skipped while deploys were off | Site read or no-reply port where there is a read; stub log; after S12 and in (b), a stopped-deploy log, assumed shape | A stays "Uncertain: not claimed as delivered", and B has its own line. Recovery for A: none. |
| S20 | A later run of A stops, when A is (a) delivered or (b) uncertain | (a) Site read, (b) no-reply port; stub log; for the later run, a stopped-deploy log, assumed shape | A's line does not change, and the later run's own line is in its summary only. Recovery: (a) none; (b) redeploy, starts, if the later run failed or was partial, and none if it is uncertain. |
| S21 | Uncertain, settled as delivered by a later read that names (a) A or (b) B | Site read; no-reply port after S15; stub log | (a) "Delivered: the site serves A"; (b) "Delivered: the site serves B". The lag ends at the later read. In (b), the read after B's deploy also settles B as delivered. Recovery: none. |
| S22 | Uncertain, settled as not delivered by a later read that names X | Site read; no-reply port after S15; stub log | "Not delivered", followed by the commit the site serves. Recovery: redeploy, starts. |
| S23 | Uncertain, and a later read (a) fails or (b) gets the home page | No-reply port; in (b) also a site read; stub log | A stays "Uncertain: not claimed as delivered". Whoever asked is told (a) "Site not read: error" or (b) "no revision file". Recovery: none. |
| S24 | Uncertain after a stopped deploy, and a later read names (a) A or (b) X | Site read; stopped-deploy log, assumed shape | A stays "Uncertain: not claimed as delivered", with no lag. Recovery: none. |
| S25 | B reverts A and is delivered, when A is uncertain or superseded | Site read; no-reply port where A is uncertain; stub log | A counts as delivered by git history (point 9 of the plan, settled by Ivan): an uncertain A is settled as "Delivered: the site serves B", and a superseded A keeps its line and shows that B delivered it. Recovery: none. |
| S26 | Deployed before the revision file existed | Site read; stub log | No line and no lag. Whoever asked is told "no revision file". Recovery: none. |
| S27 | Superseded: the deploy was skipped and the run was (a) green or (b) failed, or (c) the deploy was cancelled while waiting | Classifier only | "Not delivered by this run: a newer commit carries it". Recovery: none. |
| S28 | Superseded, B is not delivered by its own run, and C is delivered | Site read; no-reply port where B is uncertain; stub log; where B is partial, a stopped-deploy log, assumed shape | "Not delivered by this run: a newer commit carries it" stays, with a carried lag that ends at C's delivery. Recovery: none. |
| S29 | Skipped with deploys off and a newer commit on main | Classifier only | "Not delivered: its deploy was skipped while deploys were switched off". Recovery: none while deploys are off; a catch-up is due. |
| S30 | The newest change is cancelled while waiting | Classifier only | "Not delivered: cancelled while waiting". Recovery: redeploy, starts. |
| S31 | Switched off; the run was (a) green or (b) failed | Classifier only | "Not delivered: its deploy was skipped while deploys were switched off". Recovery: none while deploys are off; a catch-up is due. |
| S32 | Switched back on, and the catch-up delivers B | Site read; stub log | A keeps "Not delivered: its deploy was skipped while deploys were switched off". B's newest line is "Delivered: the site serves B", and the switch line stays in its skipped run's summary. Recovery: one catch-up deploy started when deploys were back on, and then none. |
| S33 | Switched back on, with no catch-up: the latest main was (a) deployed since or (b) already delivered, or (c) no run was skipped | (a) No-reply port, (b) and (c) site read; stub log | (a) A keeps the switch line. (b) A stays "Delivered: the site serves A", and the switch line is in the skipped run's summary only. (c) No switch line. Recovery: none. |
| S34 | A deploy is asked for while deploys are off | Classifier only | "Not delivered: its deploy was skipped while deploys were switched off". Recovery: none while deploys are off; a catch-up is due. |
| S35 | An older commit is served after a delivery | Site read; stub log | "Differs: the site serves X, last recorded delivery was A". A's Delivered line stays. Recovery: none. |
| S36 | The site has no revision file after a delivery | Site read; stub log | "no revision file". A's Delivered line stays. Recovery: none. |
| S37 | A later commit is served after a delivery | Site read; stub log | No difference is shown, and A stays "Delivered: the site serves A". Recovery: none. |
| S38 | A later read fails after a delivery | Site read, then no-reply port; stub log | "Site not read: error" or "Site not read: timeout". A's Delivered line stays. Recovery: none. |
| S39 | The lag ends at the run's own check or at a later read | Site read; no-reply port before the later read; stub log | "Delivered: the site serves A", with a lag that names the read that ended it. Recovery: none. |
| S40 | Lag of a change that B carried | Site read; stub log | "Not delivered by this run: a newer commit carries it" stays, and A gets its own lag, marked "carried". Recovery: none. |
| S41 | A's deploy stopped, B's finished unconfirmed, and a read names A, (a) when asked for status or (b) after B's deploy | Site read; no-reply port; stub log; for A, a stopped-deploy log, assumed shape | A stays "Uncertain: not claimed as delivered". In (a), B becomes "Not delivered" and its redeploy starts. In (b), B stays uncertain and nothing starts. |
| S42 | The commit id in the revision file is followed by (a) one line break, (b) two, or (c) other text | Site read; stub log | (a) "Delivered: the site serves A". (b) and (c) "Uncertain: not claimed as delivered". Recovery: none. |
| S43 | Hold: A failed, then B's deploy stopped as uncertain | Stopped-deploy log, assumed shape | A keeps its "failed at" line, and B is "Uncertain: not claimed as delivered". A's redeploy is due, but nothing starts. |
| S44 | Hold: A's redeploy was skipped because of B, then B's deploy stopped as uncertain | Stopped-deploy log, assumed shape | A keeps its "failed at" line, and B is "Uncertain: not claimed as delivered". Nothing starts. |
| S45 | Hold: a run of A that someone asked for was skipped because of B, then B's deploy stopped as uncertain | Stopped-deploy log, assumed shape | A keeps its "failed at" line, and B is "Uncertain: not claimed as delivered". A's redeploy is due, but nothing starts. |
| S46 | Hold: the redeploy that A and B share was skipped because of C, then C's deploy stopped as uncertain | Stopped-deploy log, assumed shape | A and B keep their "failed at" lines, and C is "Uncertain: not claimed as delivered". Nothing starts. |
| S47 | Hold: the redeploy that A and B share, on B, stopped as uncertain | Stopped-deploy log, assumed shape | A keeps its "failed at" line, and B is "Uncertain: not claimed as delivered". No second redeploy starts. |
| S48 | Hold: the catch-up of A stopped as uncertain | Stopped-deploy log, assumed shape | A is "Uncertain: not claimed as delivered", and the switch line is in the skipped run's summary. No second catch-up starts. |
| S49 | Hold: the catch-up of A and B, on B, stopped as uncertain | Stopped-deploy log, assumed shape | A keeps the switch line, and B is "Uncertain: not claimed as delivered". No second catch-up starts. |
| S50 | The hold ends: a later run of the uncertain latest main failed, was partial, or was cancelled while waiting; that commit is (a) A, or (b) B after A failed | Stopped-deploy log, assumed shape | The uncertain commit keeps "Uncertain: not claimed as delivered", and the later run's own line is in its summary only. Recovery: redeploy, starts. In (b), it is due for both A and B. |
| S51 | The hold ends: a later deploy is confirmed, by (a) a run of B, (b) C's own check, or (c) a later read after C's deploy | Site read; in (c) also a no-reply port; stub log; for B's first run, a stopped-deploy log, assumed shape | A keeps its "failed at" line and gets a carried lag. B, and in (b) and (c) also C, is Delivered. Recovery: none. |
| S52 | A is delivered, and a later run of A finishes its deploy; that run's own check (a) gets no reply, before a later read names X, (b) names X, (c) gets the home page, or (d) names A | Site read; in (a) also a no-reply port; stub log | A stays "Delivered: the site serves A", and the later run's own line is in its summary only. The site status is (a) and (b) "Differs: the site serves X, last recorded delivery was A", (c) "no revision file", or (d) no difference. Recovery: none. |
| S53 | The deploys of A and then B finish unconfirmed, and X is read (a) after B's deploy and (b) again when asked for status | Site read; no-reply port; stub log | A becomes "Not delivered", and its redeploy does not start, because B was deployed since A's run. In (a), B stays "Uncertain: not claimed as delivered" and nothing starts. In (b), B also becomes "Not delivered", and its redeploy starts. |
| S54 | A failed for an outside cause; then (a) B's checks fail because of B, or (b) B is delivered and C's checks fail because of C | (a) Classifier only, (b) site read; stub log | A keeps its "failed at" line. (a) The redeploys of A and B both wait for a fix. (b) A has a carried lag and no recovery, and C's redeploy waits for a fix. |
| S55 | The revision file holds a whole commit id that git does not know; it is read (a) later, when A is delivered, (b) later, after A's unconfirmed deploy, or (c) by the own check of A's run | Site read; in (b) also a no-reply port; stub log | The site status is a "Differs" line with the unknown id. (a) A stays "Delivered: the site serves A"; recovery: none. (b) A becomes "Not delivered"; recovery: redeploy, starts. (c) A is "Uncertain: not claimed as delivered"; recovery: none. |
| S56 | Switched back on, after a later run of A, which is delivered, was skipped while deploys were off; before that, B's deploy (a) finished unconfirmed or (b) stopped as uncertain | Site read; in (a) also a no-reply port; stub log; in (b), for B, a stopped-deploy log, assumed shape | A stays "Delivered: the site serves A", and the switch line is in the skipped run's summary only. B is "Uncertain: not claimed as delivered". Recovery: (a) catch-up, starts; (b) a catch-up is due, but nothing starts. |
| S57 | Switched back on, after a later run of A was skipped while deploys were off; A had failed, B had delivered it, and C's deploy had finished unconfirmed | Site read; no-reply port; stub log | A keeps its "failed at" line and its carried lag, and the switch line is in the skipped run's summary only. B is "Delivered: the site serves B", and C is "Uncertain: not claimed as delivered". Recovery: catch-up, starts. |

**S31:** The run's color is not an input to the rules, so both variants give the classifier the same data.

## Expected against actual

The [expected outcomes](rehearsal/expected.md) for S01 to S40 were written from [Ivan's answers](https://github.com/nisavid/pipelines/issues/30#issuecomment-8076789978) and nisavid/pipelines#94 before the rehearsal scripts existed, and were then frozen. An independent comparison judged them by meaning against the output for S01 to S42, 117 cases. It was made on an earlier revision of the rehearsal scripts and of the plan, and the counts below are its counts. In the emulator run recorded above, the outcome of each of those 117 cases is the same as in the output that was compared. In the static run, which came after point 9 was settled, it is the same except for the two S25 cases: an uncertain A is now delivered, and a superseded A is delivered by a later commit (B), each with a lag.

The freeze, that comparison, and the equality with earlier output are reported here. The repository alone does not show them, because it does not hold the earlier output or the reasons for each judgment.

| Result | Cases | Scenarios |
| --- | --- | --- |
| Same | 84 | S01 to S08, S10 to S12, S14 to S19, S21 to S24, S27, S28, S30, S31, S33, S35 to S37, S39 |
| The expected table leaves the outcome undecided, and the plan's rule is consistent with the answers as tested | 25 | S09, S13, S20, S25, S26, S29, S34, S38, S40 |
| Differs | 1 | S32 |
| Extra: the expected table has no such scenario | 7 | S41, S42 |

- **S32:** the expected row keeps the switch line on both A and B. The plan gives B its Delivered line, because the catch-up is a later run of B itself. The comparison found that the expected row reads the answers too widely for B, so the plan's reading stands.
- **S41 and S42:** five of the seven extra cases are consistent with the answers. In the other two, S41(a), B's outcome is consistent, but the answers read literally would make A "Not delivered", and the plan keeps A uncertain. Ivan chose that reading: A stays uncertain.
- **S43 to S57:** these 30 cases were added after that comparison, which did not judge them. The frozen table has no rows for them.

The scenario table shows what S41 to S57 cover. S56 and S57 show the plan's "Switched off" row for a skipped commit that is already delivered, by itself (S56) or through a later one (S57). Unit tests also cover the rules that S52 to S57 show:

- **S52:** `test_a_later_run_never_undoes_a_recorded_delivery`.
- **S53:** `test_deployed_since_counts_from_the_run_and_not_from_the_read_that_settled_the_line`.
- **S54:** `test_an_older_redeploy_waits_while_the_latest_main_needs_a_fix` and `test_no_recovery_for_a_commit_that_a_later_one_delivered`.
- **S55:** `test_an_id_that_git_does_not_know_is_a_read_of_a_commit_that_contains_nothing`.
- **S56:** `test_a_skip_while_off_makes_a_catch_up_due_for_a_delivered_commit_too`.
- **S57:** `test_a_catch_up_stays_due_when_a_later_delivery_cancels_the_redeploy_of_the_same_commit`.

## What the rehearsal does not show

The stand-in cannot show these:

- What a real stopped deploy logs. The shape of every stopped-deploy log here is assumed.
- That a dot-named file stays out of a release. The emulator served such a file, because it does not apply the ignore list. The static server leaves it out only because it applies that list itself.
- Whether one commit contains another in real git history. The commit ids are made up, and the fixtures say which commit contains which. The rehearsal has no fetch of main that can fail: it treats every id that git does not know as unknown after a fetch that succeeded, so the plan's rule for a failed fetch is not shown.
- Two record jobs that write to one commit at the same time. The rehearsal takes one event at a time, and a run's read and the writes that follow from it are one event. So it does not show a line written over a Delivered line, the plan's rule that then writes the Delivered line again, or the outdated site status that an overlap can leave. It does show that a later run which ends after the delivery leaves the commit delivered (S20(a) and S52).
- Every run that someone asked for, for as long as it is going. The rehearsal learns of such a run only when its deploy finishes or, without that event, when the run ends. Until then, start condition 2 does not wait for it. The rehearsal also does not tell apart two such runs of one commit that overlap.
- The five-minute retry of the run's own check. Here it is two immediate attempts.
- The built site. Its home page is a stand-in.
- Caching.
- How soon a new release can be read.
- Whether the CDN in front of the site lets the check through.
- How GitHub reports a timeout or a deploy cancelled while waiting.
- A real rollback at the provider.

Some inputs cannot arise with the pinned deploy tool, so they test the rule only: S06(c), because the tool has no "nothing to send" line for the pages, and S10(b), because the tool releases the function before the pages.

Only a unit test covers these cases:

- **A stopped deploy settled as "Not delivered" through a later deploy:** `test_a_stopped_deploy_is_settled_only_through_a_later_deploy`. Every S22 case settles a commit whose own deploy finished.
- **An unconfirmed and a stopped deploy of the latest main, in both orders, with another commit's redeploy due:** `test_the_newest_of_an_unconfirmed_and_a_stopped_deploy_decides_the_hold`.
- **A skipped run of the held commit itself while deploys are off:** `test_nothing_starts_while_the_latest_main_is_uncertain_after_a_stopped_deploy`. S56(b) has a skipped run of an older commit.
- **A redeploy that is itself partial:** `test_a_partial_redeploy_is_followed_by_another`.
- **A newer commit's deploy that finishes, unconfirmed, before an older commit's run fails:** `test_an_unconfirmed_deploy_of_the_latest_main_is_not_a_hold`.
- **A catch-up that was carried out, followed by a merge whose run fails:** `test_a_catch_up_that_was_served_is_not_due_again_after_the_next_merge_fails`.
- **A commit that merges while a deploy is running, when a catch-up is due:** `test_a_deploy_counts_for_a_catch_up_if_its_commit_was_the_latest_main_as_it_ended`.
- **The same, when it merges after the deploy has finished and before that deploy's run ends:** `test_a_merge_after_the_deploy_ended_and_before_its_run_ends_leaves_no_catch_up_due`. In every scenario, a deploy that finishes and its run end together.
- **A newer commit's deploy that finishes before an older commit's run fails, when the newer run ends after that:** `test_deployed_since_counts_from_the_end_of_the_deploy_and_not_of_its_run`.
- **A run that someone asked for and that ends while a recovery run of the same commit is still going:** `test_a_recovery_waits_for_the_one_under_way_when_another_run_of_the_commit_ends`.
- **A run of the latest main that someone asked for, still going after its deploy has finished, when an older commit's redeploy is due:** `test_a_recovery_waits_for_a_requested_run_whose_deploy_has_finished`.
- **An older commit's later run that ends unconfirmed after a later commit's run has settled that commit as delivered:** `test_a_rerun_that_ends_after_a_later_delivery_leaves_the_commit_delivered`.
- **An older commit whose uncertain line is written after a later commit's line, when that later commit is already delivered or a read then settles it as delivered:** `test_an_uncertain_line_written_after_a_later_delivery_is_settled_as_delivered`.
- **An uncertain commit that a later commit contains, when that later commit's Delivered line names a newer commit that reverts the uncertain one (point 9):** `test_a_later_delivery_settles_a_change_that_the_commit_it_names_reverts`, in three orders of the runs. Git history alone settles the commit.
- **A read that settles a commit whose redeploy already waits for a fix:** `test_a_read_that_settles_a_commit_keeps_the_cause_of_its_redeploy`.
- **A commit whose first run ends, without a read, after a later commit has delivered it:** `test_a_run_without_a_read_writes_the_lag_of_a_commit_already_carried`.
- **A read that names an older, uncertain commit after a later one was delivered:** `test_the_last_recorded_delivery_never_moves_to_an_older_commit`. One read can settle the older commit as delivered and also report "Differs", because the later commit is the last recorded delivery.
- **A read after a commit's deploy finished unconfirmed and a later run of it stopped as uncertain:** `test_a_read_settles_a_commit_by_the_deploy_that_gave_it_its_line`.
- **The same, when the redeploy that such a read brings also stops as uncertain, and another read follows:** `test_a_read_settles_nothing_once_a_stopped_redeploy_gave_the_commit_its_line`.
- **An older commit whose last run fails after a later commit has delivered it, while the latest main is unconfirmed:** `test_no_recovery_for_a_commit_that_a_later_one_delivered`, which also covers the rule that S54 shows.
- **A catch-up that is due while the latest main needs a fix:** `test_a_catch_up_waits_while_the_latest_main_needs_a_fix`.

Neither a scenario nor a test covers these cases, which follow from the rules as the classifier applies them:

- **A commit pushed without a pull request:** its lag starts with the run that its push created.
- **An uncertain commit whose later run fails after the latest main was deployed:** nothing starts if that deploy came after the run that gave the uncertain commit its line.
- **An older commit's cause after a newer commit has fixed it:** if the newer commit's run then fails for an outside cause, the older redeploy waits for a fix while the newer one starts. It is the same deploy, so nothing is lost.
- **The same, for a commit that a read has settled as "Not delivered":** the cause that it keeps can also make its redeploy wait while the newer commit's starts, and it is again the same deploy.
- **A commit whose redeploy, which needed a fix first, is cancelled while its catch-up is still due.**
