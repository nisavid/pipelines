# Delivery records for nisavid.io production: rehearsal

This is the record of the rehearsal that nisavid/pipelines#94 asks for. It produces each state in [the plan](plan.md) and shows the record line and the recovery that the plan's rules give for it.

It used a stand-in, with no provider project or account and no contact with production. The stand-in has four pieces:

- **Site:** the Firebase Hosting emulator from firebase-tools 15.34.0, with a copy of the site's `firebase.json` and a `demo-` project. It ran where only the loopback network device exists, with an empty home folder and only `PATH` and `HOME` in its environment.
- **Deploy tool:** a stub that prints a prepared log and exits with a prepared code.
- **Rules:** a classifier that applies the plan's rules to each scenario's run data, log, and site reads.
- **Fallback:** a small static server in place of the emulator. It gave the same 133 scenario rows, apart from the server's name.

The rehearsal shows what the plan's rules yield for given inputs. It does not show that production works.

## Commands

Run these from the repository root, on Linux, with Python 3 and Node.js. The emulator run recorded here used Node.js 26.11.1.

Set up a scratch folder outside the repository. `NODE` must be the real Node.js program, not a version manager's shim:

```sh
DIR=$(mktemp -d); NODE=$(node -p process.execPath)
```

Run the unit tests. The last run printed `Ran 41 tests in 1.497s` and `OK`:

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

The recorded emulator run ended with `51 scenarios, 133 cases. Scenarios by server: emulator 28, no read in the scenario 22, no reply 15`. A scenario that uses two servers counts twice.

Run one scenario by giving `run.py` a folder that holds only its fixture, here S10. This form was checked against the script and has not been run:

```sh
mkdir "$DIR/one" && cp docs/delivery/nisavid-io/rehearsal/scenarios/S10.json "$DIR/one/" && python3 -I -B docs/delivery/nisavid-io/rehearsal/run.py --scenarios "$DIR/one" --out "$DIR/one.json"
```

Compare an output with [the frozen table of expected outcomes](rehearsal/expected.md):

```sh
python3 -I -B docs/delivery/nisavid-io/rehearsal/compare.py docs/delivery/nisavid-io/rehearsal/expected.md "$DIR/actual.json"
```

`compare.py` compares wording, so it reports `MISMATCH` wherever the wording differs, also where two texts mean the same, and it then exits with 1. On the final output it exits with 1 and prints `MATCH 16, MISMATCH 69, UNDECIDED 25, EXTRA 23`, one verdict for each of the 133 cases. `EXTRA` marks the cases of S41 to S51, which the expected table does not have. The comparison by meaning, under "Expected against actual" below, is the one that decides.

## Scenarios

A, B, and C are commits on main, in that order, and each contains the earlier ones. X is an older commit that does not contain A. Unless a row says otherwise, the lines are those of A. "Starts" means that the rules let the delivery agent start the deploy at that point.

The third column says how the state was produced:

- **Emulator read:** the revision file was read over HTTP from the emulator.
- **No-reply port:** the read went to a local port that is closed or stays silent.
- **Stub log:** the deploy step's log came from the stub, for a deploy that finished. The order of the lines in these logs is assumed too.
- **Stopped-deploy log, assumed shape:** the log came from the stub, for a deploy that stopped. No real stopped deploy was seen.
- **Classifier only:** the scenario has no read and no deploy log. The classifier worked from the run data in the fixture.

| Scenario | State shown | How it was produced | What it showed |
| --- | --- | --- | --- |
| S01 | Delivered, same commit; the function (a) went out or (b) had nothing to send | Emulator read; stub log | "Delivered: the site serves A", with a lag. Recovery: none. |
| S02 | Delivered, a later commit is served | Emulator read; stub log | "Delivered: the site serves B", with a lag. Recovery: none. |
| S03 | Failed: the change's own checks fail | Classifier only | "Not delivered: failed at Test Elm" and "production unchanged by this run". Recovery: redeploy, which does not start until a fix is in. |
| S04 | Failed: the run (a) failed, (b) timed out, or (c) was cancelled before the deploy step | Classifier only | "Not delivered: failed at Install dependencies" and "production unchanged by this run". Recovery: redeploy, starts. |
| S05 | Failed: checks cancelled, then B is delivered | Emulator read; stub log | "Not delivered: failed at Test Elm" and "production unchanged by this run", with a carried lag. Recovery: none, because B, the latest main, was deployed since and is recorded as delivered. |
| S06 | Failed: the deploy step errored, timed out, or was cancelled, and (a) neither part went out, (b) one did not and the other had nothing to send, or (c) both had nothing to send | Stopped-deploy log, assumed shape | "Not delivered: failed at Deploy Hosting and Functions" and "production unchanged by this run". Recovery: redeploy, starts. |
| S07 | Failed, but no redeploy is needed: B was (a) deployed and is uncertain, or (b) delivered | (a) No-reply port, (b) emulator read; stub log | "Not delivered: failed at Install dependencies" and "production unchanged by this run"; in (b) also a carried lag. Recovery: none, because the latest main was deployed since. |
| S08 | Failed, then deploys are switched off and on again | Classifier only | "Not delivered: failed at Install dependencies" and "production unchanged by this run". Recovery: redeploy, which waits while deploys are off and starts once they are on. |
| S09 | The redeploy of a failed commit is skipped because B is on main | Classifier only | "Not delivered: failed at Install dependencies" and "production unchanged by this run" stay on A. "Not delivered by this run: a newer commit carries it" is in the skipped run's summary only. Recovery: none; it is not started again. |
| S10 | Partial | Stopped-deploy log, assumed shape | (a) "Partial: function released, pages not, for this commit"; (b) "Partial: pages released, function not, for this commit". Recovery: redeploy, starts. |
| S11 | Uncertain: the log does not account for one part | Stopped-deploy log, assumed shape | "Uncertain: not claimed as delivered", with what the log shows for each part. Recovery: none. |
| S12 | Uncertain: the log ends early or is missing | Stopped-deploy log, assumed shape | "Uncertain: not claimed as delivered", with both parts not named. Recovery: none. |
| S13 | A commit that was not delivered or partial is delivered later, by (a) B or (b) a later run of A | Emulator read; stub log; after S06 and S10, a stopped-deploy log, assumed shape | (a) A keeps its earlier line and gets a carried lag, and B shows "Delivered: the site serves B". (b) A's newest line is "Delivered: the site serves A". Recovery: none. |
| S14 | Uncertain: the deploy stopped after the release | Stopped-deploy log, assumed shape | "Uncertain: not claimed as delivered", with what the log shows for each part. Recovery: none. |
| S15 | Uncertain: the run's own check (a) got no reply or (b) could not run | (a) No-reply port, (b) no read; stub log | "Uncertain: not claimed as delivered", with the reason. Recovery: none. |
| S16 | Uncertain: the home page is served in place of the revision file | Emulator read; stub log | "Uncertain: not claimed as delivered". The home page did not count as a read. Recovery: none. |
| S17 | Uncertain: the run's own check read X | Emulator read; stub log | "Uncertain: not claimed as delivered", naming X. Recovery: none. |
| S18 | Uncertain, settled as delivered by a later deploy | Emulator read; no-reply port after S15; stub log; after S11, S12, and S14, a stopped-deploy log, assumed shape | A and B both show "Delivered: the site serves B". Recovery: none. |
| S19 | Uncertain and not settled: B's deploy (a) finished unconfirmed, (b) stopped, or (c) was skipped while deploys were off | Emulator read or no-reply port where there is a read; stub log; after S12 and in (b), a stopped-deploy log, assumed shape | A stays "Uncertain: not claimed as delivered", and B has its own line. Recovery for A: none. |
| S20 | A later run of A stops, when A is (a) delivered or (b) uncertain | (a) Emulator read, (b) no-reply port; stub log; for the later run, a stopped-deploy log, assumed shape | A's line does not change, and the later run's own line is in its summary only. Recovery: (a) none; (b) redeploy, starts, if the later run failed or was partial, and none if it is uncertain. |
| S21 | Uncertain, settled as delivered by a later read that names (a) A or (b) B | Emulator read; no-reply port after S15; stub log | (a) "Delivered: the site serves A"; (b) "Delivered: the site serves B". The lag ends at the later read. In (b), the read after B's deploy also settles B as delivered. Recovery: none. |
| S22 | Uncertain, settled as not delivered by a later read that names X | Emulator read; no-reply port after S15; stub log | "Not delivered", followed by the commit the site serves. Recovery: redeploy, starts. |
| S23 | Uncertain, and a later read (a) fails or (b) gets the home page | No-reply port; in (b) also an emulator read; stub log | A stays "Uncertain: not claimed as delivered". Whoever asked is told (a) "Site not read: error" or (b) "no revision file". Recovery: none. |
| S24 | Uncertain after a stopped deploy, and a later read names (a) A or (b) X | Emulator read; stopped-deploy log, assumed shape | A stays "Uncertain: not claimed as delivered", with no lag. Recovery: none. |
| S25 | B reverts A and is delivered, when A is uncertain or superseded | Emulator read; no-reply port where A is uncertain; stub log | A keeps its earlier line. Whether A counts as delivered is undecided (point 9 of the plan). Recovery: none. |
| S26 | Deployed before the revision file existed | Emulator read; stub log | No line and no lag. Whoever asked is told "no revision file". Recovery: none. |
| S27 | Superseded: the deploy was skipped and the run was (a) green or (b) failed, or (c) the deploy was cancelled while waiting | Classifier only | "Not delivered by this run: a newer commit carries it". Recovery: none. |
| S28 | Superseded, B is not delivered by its own run, and C is delivered | Emulator read; no-reply port where B is uncertain; stub log; where B is partial, a stopped-deploy log, assumed shape | "Not delivered by this run: a newer commit carries it" stays, with a carried lag that ends at C's delivery. Recovery: none. |
| S29 | Skipped with deploys off and a newer commit on main | Classifier only | "Not delivered: its deploy was skipped while deploys were switched off". Recovery: none while deploys are off; a catch-up is due. |
| S30 | The newest change is cancelled while waiting | Classifier only | "Not delivered: cancelled while waiting". Recovery: redeploy, starts. |
| S31 | Switched off; the run was (a) green or (b) failed | Classifier only | "Not delivered: its deploy was skipped while deploys were switched off". Recovery: none while deploys are off; a catch-up is due. |
| S32 | Switched back on, and the catch-up delivers B | Emulator read; stub log | A keeps "Not delivered: its deploy was skipped while deploys were switched off". B's newest line is "Delivered: the site serves B", and the switch line stays in its skipped run's summary. Recovery: one catch-up deploy started when deploys were back on, and then none. |
| S33 | Switched back on, with no catch-up: the latest main was (a) deployed since or (b) already delivered, or (c) no run was skipped | (a) No-reply port, (b) and (c) emulator read; stub log | (a) A keeps the switch line. (b) A stays "Delivered: the site serves A", and the switch line is in the skipped run's summary only. (c) No switch line. Recovery: none. |
| S34 | A deploy is asked for while deploys are off | Classifier only | "Not delivered: its deploy was skipped while deploys were switched off". Recovery: none while deploys are off; a catch-up is due. |
| S35 | An older commit is served after a delivery | Emulator read; stub log | "Differs: the site serves X, last recorded delivery was A". A's Delivered line stays. Recovery: none. |
| S36 | The site has no revision file after a delivery | Emulator read; stub log | "no revision file". A's Delivered line stays. Recovery: none. |
| S37 | A later commit is served after a delivery | Emulator read; stub log | No difference is shown, and A stays "Delivered: the site serves A". Recovery: none. |
| S38 | A later read fails after a delivery | Emulator read, then no-reply port; stub log | "Site not read: error" or "Site not read: timeout". A's Delivered line stays. Recovery: none. |
| S39 | The lag ends at the run's own check or at a later read | Emulator read; no-reply port before the later read; stub log | "Delivered: the site serves A", with a lag that names the read that ended it. Recovery: none. |
| S40 | Lag of a change that B carried | Emulator read; stub log | "Not delivered by this run: a newer commit carries it" stays, and A gets its own lag, marked "carried". Recovery: none. |
| S41 | A's deploy stopped, B's finished unconfirmed, and a read names A, (a) when asked for status or (b) after B's deploy | Emulator read; no-reply port; stub log; for A, a stopped-deploy log, assumed shape | A stays "Uncertain: not claimed as delivered". In (a), B becomes "Not delivered" and its redeploy starts. In (b), B stays uncertain and nothing starts. |
| S42 | The commit id in the revision file is followed by (a) one line break, (b) two, or (c) other text | Emulator read; stub log | (a) "Delivered: the site serves A". (b) and (c) "Uncertain: not claimed as delivered". Recovery: none. |
| S43 | Hold: A failed, then B's deploy stopped as uncertain | Stopped-deploy log, assumed shape | A keeps its "failed at" line, and B is "Uncertain: not claimed as delivered". A's redeploy is due, but nothing starts. |
| S44 | Hold: A's redeploy was skipped because of B, then B's deploy stopped as uncertain | Stopped-deploy log, assumed shape | A keeps its "failed at" line, and B is "Uncertain: not claimed as delivered". Nothing starts. |
| S45 | Hold: a run of A that someone asked for was skipped because of B, then B's deploy stopped as uncertain | Stopped-deploy log, assumed shape | A keeps its "failed at" line, and B is "Uncertain: not claimed as delivered". A's redeploy is due, but nothing starts. |
| S46 | Hold: the redeploy that A and B share was skipped because of C, then C's deploy stopped as uncertain | Stopped-deploy log, assumed shape | A and B keep their "failed at" lines, and C is "Uncertain: not claimed as delivered". Nothing starts. |
| S47 | Hold: the redeploy that A and B share, on B, stopped as uncertain | Stopped-deploy log, assumed shape | A keeps its "failed at" line, and B is "Uncertain: not claimed as delivered". No second redeploy starts. |
| S48 | Hold: the catch-up of A stopped as uncertain | Stopped-deploy log, assumed shape | A is "Uncertain: not claimed as delivered", and the switch line is in the skipped run's summary. No second catch-up starts. |
| S49 | Hold: the catch-up of A and B, on B, stopped as uncertain | Stopped-deploy log, assumed shape | A keeps the switch line, and B is "Uncertain: not claimed as delivered". No second catch-up starts. |
| S50 | The hold ends: a later run of the uncertain latest main failed, was partial, or was cancelled while waiting; that commit is (a) A, or (b) B after A failed | Stopped-deploy log, assumed shape | The uncertain commit keeps "Uncertain: not claimed as delivered", and the later run's own line is in its summary only. Recovery: redeploy, starts. In (b), it is due for both A and B. |
| S51 | The hold ends: a later deploy is confirmed, by (a) a run of B, (b) C's own check, or (c) a later read after C's deploy | Emulator read; in (c) also a no-reply port; stub log; for B's first run, a stopped-deploy log, assumed shape | A keeps its "failed at" line and gets a carried lag. B, and in (b) and (c) also C, is Delivered. Recovery: none. |

## Expected against actual

The [expected outcomes](rehearsal/expected.md) for S01 to S40 were written from [Ivan's answers](https://github.com/nisavid/pipelines/issues/30#issuecomment-8076789978) and nisavid/pipelines#94 before the rehearsal scripts existed, and were then frozen. An independent comparison judged them by meaning against the output for S01 to S42, 117 cases, under an earlier revision of the plan. In the final output, those 117 cases are identical in every field.

| Result | Cases | Scenarios |
| --- | --- | --- |
| Same | 84 | S01 to S08, S10 to S12, S14 to S19, S21 to S24, S27, S28, S30, S31, S33, S35 to S37, S39 |
| The expected table leaves the outcome undecided, and the plan's rule is consistent with the answers as tested | 25 | S09, S13, S20, S25, S26, S29, S34, S38, S40 |
| Differs | 1 | S32 |
| Extra: the expected table has no such scenario | 7 | S41, S42 |

- **S32:** the expected row keeps the switch line on both A and B. The plan gives B its Delivered line, because the catch-up is a later run of B itself. The comparison found that the expected row reads the answers too widely for B, so the plan's reading stands.
- **S41 and S42:** five of the seven extra cases are consistent with the answers. In the other two, S41(a), B's outcome is consistent, but the answers read literally would make A "Not delivered", and the plan keeps A uncertain. The plan says so, and lists it among the points that need Ivan's decision.
- **S43 to S51:** these 16 cases were added after that comparison to test the hold rule: nothing starts while the latest main is uncertain after a stopped deploy. That comparison did not judge them, and the frozen table has no rows for them.

## What the rehearsal does not show

The stand-in cannot show these:

- What a real stopped deploy logs. The shape of every stopped-deploy log here is assumed.
- That a dot-named file stays out of a release. The emulator served such a file, because it does not apply the ignore list.
- Whether one commit contains another in real git history. The commit ids are made up, and the fixtures say which commit contains which.
- The five-minute retry of the run's own check. Here it is two immediate attempts.
- The built site. Its home page is a stand-in.
- Caching.
- How soon a new release can be read.
- Whether the CDN in front of the site lets the check through.
- How GitHub reports a timeout or a deploy cancelled while waiting.
- A real rollback at the provider.

Some inputs cannot arise with the pinned deploy tool, so they test the rule only: S06(c), because the tool has no "nothing to send" line for the pages, and S10(b), because the tool releases the function before the pages.

These points are open in the rules or in their coverage:

- **Partial after partial:** a redeploy that is itself partial brings another redeploy, and the plan sets no cap on that.
- **End of the hold:** the hold depends on the latest main, so it ends when a newer commit lands, even if the earlier commit is still uncertain.
- **After that:** if the newer commit's run then fails before its deploy, an older commit's redeploy can start while the earlier commit is still uncertain. The rule as written allows this, and no scenario covers it.
- **What the recovery reads as during a hold:** the plan says both "None" and that no recovery starts. The rehearsal shows "None" and gives the due recovery as a reason.
- **An unconfirmed deploy and a stopped deploy of the same latest main:** the rehearsal goes by the newest run that was not skipped, so unconfirmed and then stopped is a hold, and stopped and then unconfirmed is not. No scenario or test covers either order.
- **Other commits when the hold ends early:** the plan says that the recovery of the run that ended the hold starts. The rehearsal also lets the held recoveries of other commits start, because one deploy serves them all (S50(b)).
- **A catch-up during a hold:** if a run of the held commit is skipped because deploys are off, the hold also covers the catch-up that this makes due, after deploys are back on. Only a unit test covers this.

## What the rehearsal changed in the plan

The rehearsal and the independent comparison found these defects. The plan has been revised for each one.

- **Later run of an uncertain commit (S20(b)):** the plan gave no recovery when such a run failed or was partial. Now that run's own outcome brings its redeploy.
- **Repeated production deploys (S43 to S49):** when a redeploy or a catch-up itself stopped as uncertain, the rules could start another one, with no limit. Now nothing starts while the latest main is uncertain after a stopped deploy, with the exception that S50 shows.
- **A settling rule that contradicted itself (S41):** a stopped commit could become "Not delivered" while the site served that same commit. Now it stays uncertain, and the plan lists the case among the points that need Ivan's decision.
- **Dot-named file:** the plan said that the rehearsal can show that such a file is not served. The emulator serves it, so the plan now lists this under what the rehearsal cannot show.
- **Line break in the revision file (S42):** read literally, the plan made a file that ends in a line break unreadable, and so every such delivery uncertain. Now one trailing line feed is allowed.
- **Lag of an uncertain commit (S24(a)):** a lag was written for a commit that was still uncertain. Now a lag is written only once the change counts as delivered.
- **Skipped redeploy (S09):** the skipped run's superseded line replaced the commit's "failed at" line, although the plan says that a failed line stays. Now the superseded line is in the run's summary only.
- **Catch-up of a skipped commit (S32):** the plan's table was unclear about the line of the commit that the catch-up deploys. Now it says that this commit gets the catch-up run's line, and that the skipped run's summary keeps the switch line.
- **Read after a later deploy (S21(b)):** that read could not settle the commit just deployed, even when the site served it. Now it can settle that commit as delivered, but never as not delivered.
