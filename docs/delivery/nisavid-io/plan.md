# Delivery records for nisavid.io production: plan

This is the written plan that nisavid/pipelines#94 asks for. It turns [Ivan's answers](https://github.com/nisavid/pipelines/issues/30#issuecomment-8076789978) into record lines, recoveries, and the changes they need. The answers are the authority; where this plan adds a rule of its own, it says so. Nothing here authorizes implementation, a production deploy, or a change to the site's build, workflow, agent docs, or deploy switch.

The site was read at commit [`8628d38`](https://github.com/nisavid/nisavid.io/tree/8628d38449b543d25219cd12ef1a950cb3ba874d), and the deploy tool at the version that commit pins, [firebase-tools 15.34.0](https://github.com/nisavid/nisavid.io/blob/8628d38449b543d25219cd12ef1a950cb3ba874d/package.json#L98). Neither production nor the hosting provider was contacted.

## Records and recoveries

"Redeploy" is the redeploy of the latest main. "Contains" means that the commit is in the other commit's git history, subject to point 9. The delivery agent (point 10) starts every recovery in the table below. A commit's "own deploy" is the deploy of the run that gave the commit its present line. The scenario ids are those of the rehearsal.

### Start conditions

A recovery that is due starts only when all of these hold. Each one that is due is checked by itself, and "this commit" is the commit on whose account it is due.

1. Deploys are switched on. If they are off, wait until they are switched back on.
2. No run of the latest `main` is under way. If one is, wait for its line.
3. The latest `main` is not recorded as delivered. If it is, start nothing.
4. No run of the latest `main` has deployed it since. If one has, start nothing. "Since" means that the deploy finished after the end of the run that gave this commit its present line or, for a catch-up, after the end of the skipped run. A read that settled that line later does not move this point. For a catch-up, a deploy counts also if its commit was the latest `main` as that deploy ended, even if it no longer is.
5. For a redeploy only: no later commit that contains this one is recorded as delivered. If one is, start no redeploy for this commit.
6. There is no hold. The hold is on while the latest `main` is recorded as uncertain and its newest run that was not skipped is a deploy that stopped as uncertain. While it is on, start nothing for any commit. Look at that run's summary, because the commit's status can still show an earlier run's result.
7. No fix is needed first: the checks that run before the deploy no longer fail, and the change itself did not cause the failure. This looks at the failure behind whatever conditions 3 to 5 leave due for this commit, and at the latest `main`'s own failure. If a fix is needed, it comes first.

One deploy serves every recovery that is due. If its run is skipped because a newer commit is on main, it is not started again: the newer commit's own line decides what follows.

This list is where the plan states these conditions; the table below says what becomes due. The text for the site's agent docs carries a word-for-word copy of the list, so a change to one is made to both. Conditions 1 and 3 come from the answers. The others are, in whole or in part, this plan's own:

- **Condition 2** is this plan's own.
- **Condition 4** comes from the answers, but what "since" means (S53) and the last sentence are this plan's own. A commit's own deploy never counts against its own redeploy. A newer commit's deploy that finished while the older commit's run was still going does not count either, so one more deploy of the newer commit can follow. The last sentence is wider than the answers, which name only the latest main: a deploy that finished after the skip already carried the skipped change.
- **Condition 5** is this plan's own. Read literally, the Failed answer gives this redeploy, but the change is already live.
- **Condition 6** (S43 to S51) is this plan's own and needs Ivan's decision (see Open points).
- **Condition 7** comes from the answers for a redeploy. For a catch-up, and in looking at the latest main's own failure, it is this plan's own: every recovery is a deploy of the latest main, so it would release that failure too.

### Lines and recoveries

If the commit of a skipped or superseded run already has a line, that line stays on the commit, and the run's own line goes only in its summary. Any other later run gives the commit a new line, unless the "Later run of a recorded commit" row applies. Both rules are this plan's own.

Where the "Later run of a recorded commit" row applies, it comes before every other row and decides where the run's outcome goes.

| Scenario group | Trigger | Record line | Recovery | Scenarios |
| --- | --- | --- | --- | --- |
| Delivered | The deploy step finished without error, and the run's own check read this commit, or a later one that contains it. | "Delivered: the site serves (commit)", with the delivery lag | None. | S01, S02, S39 |
| Failed | The checks failed; or the run failed, timed out, or was cancelled before the deploy step began and the job was not waiting; or the deploy step stopped and its log shows, for each part, that it did not go out or had nothing to send. | "Not delivered: failed at (step)" and "production unchanged by this run" | Redeploy. | S03, S04, S05, S06, S07, S08, S54 |
| Partial | The deploy step stopped, and its log shows that one part went out and that the other did not. | "Partial: (part) released, (part) not, for this commit" | Redeploy, in place of the Failed one. A function change that went live is assessed separately from the pages. | S10 |
| Uncertain | The deploy step stopped with a part its log does not account for, stopped after at least one part went out and none is shown as not out, or finished, but the check could not read the file or read a commit that does not contain this one. | "Uncertain: not claimed as delivered", followed by what is unknown | None while that deploy is uncertain. | S11, S12, S14, S15, S16, S17, S19, S23, S24 |
| Uncertain, settled as delivered | A later deploy that contains the commit is recorded as delivered; or, only where the commit's own deploy finished, a later read names it or a later commit that contains it. | The Delivered line replaces the uncertain one. | None. | S18, S21 |
| Uncertain, settled as not delivered | A later read names a commit that does not contain this one, and either this commit's own deploy finished or a later deploy that contains it finished and is settled this way. The read is made for status or after a later deploy finished, and is never a run's own check. | "Not delivered" replaces the uncertain line, followed by the commit the site serves. | Redeploy. If someone had rolled the pages back, or changed them, at the provider, that redeploy may release the change again. This is a notice, not a start condition. | S22 |
| Superseded | The deploy was skipped because a newer commit was on main, or was cancelled while waiting and a newer commit is on main. | "Not delivered by this run: a newer commit carries it". The line stays when a later commit delivers the change, which then counts as delivered. | None for this commit, also when the skipped run was itself a recovery. | S09, S27, S28 |
| Cancelled while waiting, newest change | The deploy was cancelled while waiting, and its commit is the head of main. | "Not delivered: cancelled while waiting" | Redeploy. | S30 |
| Switched off | The checks passed, and the deploy job did not start because the switch was off. This holds for a merge and for a deploy that someone asks for, whether or not a newer commit is on main. | "Not delivered: its deploy was skipped while deploys were switched off". The line stays when a later commit delivers the change. | None while switched off. The skip makes a catch-up due whatever the skipped commit's own record is, also when that commit is already delivered, by itself or through a later one. | S29, S31, S34, S56, S57 |
| Switched back on | Deploys are switched back on after at least one such skip. | The skipped commits get no new line, except the one that the catch-up deploys: its newest line is the catch-up run's own, such as Delivered, and the skipped run's summary keeps the switch line. | Catch-up deploy from the latest main. | S32, S33 |
| Site differs | A read names a commit that does not contain the last recorded delivery, or gets the home page where the file should be. A later commit that contains that delivery is not a difference. | "Differs: the site serves (commit), last recorded delivery was (commit)", or "no revision file" | None. | S35, S36, S37 |
| Site not read | A later read gets no usable reply. | "Site not read: (reason)". The last delivery stays recorded. | None. The next read tries again. | S38 |
| Earlier line, later delivery | A commit with a failed, partial, cancelled, or "Not delivered" line is delivered later. | Delivered by a later commit: the earlier line stays, and the later commit's line shows the delivery. Delivered by a later run of the same commit: that commit's newest line is the Delivered line. | No redeploy (start condition 5, where a later commit delivered it). | S13 |
| Later run of a recorded commit | The commit is recorded as delivered, and a later run of it ends in any way; or it is recorded as uncertain, and a later run of it does not finish its deploy. | The commit stays delivered or uncertain. The later run's own outcome is written in that run's summary only, but what its check read still sets the site status. | If the commit is delivered: no redeploy. If it is uncertain: the recovery that this table gives the later run's own outcome. A skip because deploys were off follows the Switched off row in both cases. | S20, S52, S56 |
| Lag of a carried change | A commit counts as delivered through a later one. | Its own line stays as it is. It gets its own lag, marked "carried". | None. | S40 |
| Before the revision file | The commit was deployed before the first run that writes records. | No line and no lag. A read with nothing recorded to compare shows the commit read, or "no revision file". | None. | S26 |
| Reverted change | A later commit reverts all or part of a change that is uncertain or carried. | Decision for Ivan: point 9 below. | None: the latest main is delivered. | S25 |

## Changes the answers need

No change below is to a provider, an account, or a repository setting. If one becomes necessary (point 2 names the only candidate found), it is a separate decision.

### Revision file and its check

The build writes `dist/revision.txt` after the site is built, holding the full commit id and at most one trailing line feed (LF), which the check strips before it compares; a CR LF ending is not accepted (S42). The name does not start with a dot, because the [ignore list in the hosting configuration](https://github.com/nisavid/nisavid.io/blob/8628d38449b543d25219cd12ef1a950cb3ba874d/firebase.json#L12) covers such files.

A new job in the deployment workflow, "Record delivery", runs on main after the checks and the deploy job, whatever their result. It writes the records of each run. The delivery agent writes those of later reads. Nothing else claims a delivery, so the step that now reports "Firebase deployment succeeded" is removed. The job has no production credentials. It needs three read permissions (repository contents, workflow runs, and pull requests) and one write permission (commit statuses), all set in the workflow file.

- **After a finished deploy:** the job reads `https://nisavid.io/revision.txt` with a new query string on each attempt, for up to five minutes. The attempts end at the first read that names this commit or a later one that contains it; otherwise the last attempt is the result. A read counts only if the whole body is then one commit id. Anything else, including the home page with a success status, is not a read. After each such read, the job fetches main and checks in git whether the commit it read contains this one. An id that git does not know after a fetch that succeeded counts as a commit that contains nothing recorded, also in later reads (S55). If the fetch fails and git does not know the id, the read settles nothing and writes no site status, and the job tries again; if that is still so at the last attempt, the run's line is Uncertain. The job writes the run's line, the site status, and the lag of each change that now counts as delivered for the first time, and it settles as delivered any earlier uncertain commit that this read settles. It settles none as not delivered, because the new file may not be readable yet; this rule is the plan's own.
- **After a stopped deploy:** the job reads the deploy step's log and sorts each part by the rules under [Reading the log of a stopped deploy](#reading-the-log-of-a-stopped-deploy). It does not read the site, because a read cannot settle a stopped deploy.
- **After any run:** if the run's commit already counts as delivered through a later one and has no lag yet, the job writes that lag. It ends at the first read that showed the commit served.
- **If the job itself cannot run or write:** the run has no line, which is not a claim of delivery. The delivery agent then writes it from the same run data, unless the line would stand in the run's summary only.

### Reading the log of a stopped deploy

These rules sort each part of a deploy that stopped, also one that timed out or was cancelled. "CLI" is the deploy tool, and point 1a gives the sources.

- **Went out:** the log has "Successful" for the function, or "release complete" for the pages.
- **Had nothing to send:** the log has "Skipped" for the part.
- **Did not go out:** the CLI ended with its own error line, and the log never has "updating" or "creating" for the function, or "releasing new version..." for the pages. The error line alone does not show this.
- **Not named:** every other case, including a function update that started and then errored.

### Record lines

Unless a rule above keeps it in the summary only, each line goes to two places: the summary of the run that produced it, which holds the detail, and a commit status on the commit it is about, which GitHub shows beside that commit on main. GitHub keeps earlier statuses, so a settled line replaces the shown one without erasing it. What the delivery agent writes goes to the commit status only, because a later read has no run summary.

| Commit status | Holds | What it shows |
| --- | --- | --- |
| `delivery/change` | The commit's own line | Green only for Delivered. Yellow for Uncertain. Red for every other line, including a line that stays after a later commit delivers the change. |
| `delivery/lag` | The lag and the read that ended it | Green, with the time. Absent until the change counts as delivered. |
| `delivery/site` | The newest read of the site, on the last recorded delivery: the newest commit on main that is recorded as delivered | Green, with the commit served, when nothing differs. Red for "Differs" or "no revision file". Yellow for "Site not read". |

A green run is not a delivery, and neither is GitHub's own deployment entry: a skipped run ends green today and probably leaves a successful entry. Where no delivery is recorded yet, a read is reported only to whoever asked for it.

### Delivery lag

The lag runs from the merge time of the change's pull request (or, for a commit pushed without one, the start of the run its push created) to the first read that shows the site serving it. Each merged change gets one, including one that a later commit carried. A lag is marked "carried" only when the commit's own line is not Delivered. It is written only once the change counts as delivered: an uncertain commit has none until it is settled, and its lag then still ends at the first read that showed it served. The status says whether the run's own check or a later read ended it, because a later read overstates the time. No figure is set, and no lag starts a recovery.

### Text for the site's agent docs

This section is added to the site's `AGENTS.md`. Two older passages in `docs/firebase-deployment.md` are changed to point to it: the advice to run the workflow manually whenever the latest commit did not deploy ([lines 8 to 11](https://github.com/nisavid/nisavid.io/blob/8628d38449b543d25219cd12ef1a950cb3ba874d/docs/firebase-deployment.md?plain=1#L8-L11)), and the advice to dispatch a new run for a failed or superseded one ([lines 564 to 566](https://github.com/nisavid/nisavid.io/blob/8628d38449b543d25219cd12ef1a950cb3ba874d/docs/firebase-deployment.md?plain=1#L564-L566)). The site's `AGENTS.md` now only refers to that file for this, so its reference changes too. The text's three links to this plan follow its main branch here. When the text is added, they are pinned to the commit of this plan that was authorized.

```markdown
## Production delivery

The delivery agent is the agent whose current assignment, from Ivan or from someone acting for him, gives it the delivery of nisavid.io. One agent at a time has it. An agent without that assignment starts none of the deploys named below, and passes what is due to the agent that has it. If no agent has it, none of these deploys starts, and whoever finds one due tells Ivan.

The delivery agent follows each deployment run on `main` to its record line, reads the site, writes the records described below, starts the deploys named below, switches deploys back on when asked, and sets the delivery lag tolerance from the recorded lags. It tells Ivan the tolerance, and he can change it at any time.

A commit's delivery is what its `delivery/change` status says. The color of the run and GitHub's deployment list do not show it. The workflow writes the records of each run, and reads `https://nisavid.io/revision.txt` after each deploy that finishes. The delivery agent reads it whenever it is asked for status, and after a later deploy finishes while an earlier commit is still uncertain. Compare the content, never the response status. Fetch `main` before testing whether one commit contains another. An id that git does not know after a fetch that succeeded counts as a commit that contains nothing recorded. If the fetch fails and git does not know the id, the read settles nothing: write no status from it, and try again.

After each of its reads, the delivery agent writes these commit statuses:

- **`delivery/change`**, on each commit that the read settles: "Delivered: the site serves (commit)", or "Not delivered" followed by the commit the site serves.
- **`delivery/lag`**, on each change that now counts as delivered for the first time: the time from its merge to the first read that showed it served, marked as ended by a later read, and marked "carried" if the commit's own line is not Delivered.
- **`delivery/site`**, on the last recorded delivery (the newest commit on `main` that is recorded as delivered): the commit served; or "Differs: the site serves (commit), last recorded delivery was (commit)" if the commit served does not contain that delivery; or "no revision file" if the home page came back; or "Site not read: (reason)" if there was no usable reply.

If the workflow could not write a run's line, the delivery agent writes it from that run's data, unless the run is one of the three kinds below that leave the status as it is. For a deploy that stopped, sort its log only by [the delivery plan's rules for it](https://github.com/nisavid/pipelines/blob/main/docs/delivery/nisavid-io/plan.md#reading-the-log-of-a-stopped-deploy); if you cannot apply them, write "Uncertain: not claimed as delivered", followed by what is unknown. The delivery plan has the exact words of every line under [Records and recoveries](https://github.com/nisavid/pipelines/blob/main/docs/delivery/nisavid-io/plan.md#records-and-recoveries), and the color of every status under [Record lines](https://github.com/nisavid/pipelines/blob/main/docs/delivery/nisavid-io/plan.md#record-lines).

A commit's own deploy is the deploy of the run that gave the commit its present line, even if a later run of it has stopped since. Either of the delivery agent's reads settles an uncertain commit whose own deploy finished: as delivered if it names that commit or a later one that contains it, and as "Not delivered" if it names a commit that does not. One exception: the read after a later deploy never settles the commit just deployed as "Not delivered". The workflow's own check can settle an earlier commit as delivered, but it never settles any commit as "Not delivered". A commit whose own deploy stopped is not settled by a read alone. It takes the result of a later deploy that contains it and finishes, but it stays uncertain if that result is "Not delivered" while the site serves it or a later commit that contains it.

Ivan has given his word for three production deploys. The delivery agent starts each one without asking again, by running the "Firebase deployment" workflow from the latest `main`:

- **Failed:** after "Not delivered: failed at (step)", after "Not delivered: cancelled while waiting", and after a later read has changed an uncertain line to "Not delivered". In that last case, if someone had rolled the pages back, or changed them, at the provider, that redeploy may release the change again. This is a notice, not a start condition.
- **Partial:** after "Partial: (part) released, (part) not, for this commit". This takes the place of the Failed deploy. Assess any function change that went live separately from the pages.
- **Promotion catch-up:** after deploys are switched back on, if any run skipped its deploy because they were off. The delivery agent starts it even when Ivan switched them back on himself.

Three kinds of run leave a commit's `delivery/change` status as it is: any later run of a delivered commit, a later run of an uncertain commit that does not finish its deploy, and a skipped or superseded run of a commit that already has a line. The outcome of such a run is in its summary only. If the commit is uncertain and that outcome is one of the Failed or Partial lines above, start the same deploy.

Before starting one, check all of these start conditions, which are a word-for-word copy of the delivery plan's list. Check each deploy that is due by itself. A "redeploy" is the Failed or the Partial deploy, a "catch-up" is the Promotion catch-up, and "this commit" is the commit on whose account the deploy is due.

1. Deploys are switched on. If they are off, wait until they are switched back on.
2. No run of the latest `main` is under way. If one is, wait for its line.
3. The latest `main` is not recorded as delivered. If it is, start nothing.
4. No run of the latest `main` has deployed it since. If one has, start nothing. "Since" means that the deploy finished after the end of the run that gave this commit its present line or, for a catch-up, after the end of the skipped run. A read that settled that line later does not move this point. For a catch-up, a deploy counts also if its commit was the latest `main` as that deploy ended, even if it no longer is.
5. For a redeploy only: no later commit that contains this one is recorded as delivered. If one is, start no redeploy for this commit.
6. There is no hold. The hold is on while the latest `main` is recorded as uncertain and its newest run that was not skipped is a deploy that stopped as uncertain. While it is on, start nothing for any commit. Look at that run's summary, because the commit's status can still show an earlier run's result.
7. No fix is needed first: the checks that run before the deploy no longer fail, and the change itself did not cause the failure. This looks at the failure behind whatever conditions 3 to 5 leave due for this commit, and at the latest `main`'s own failure. If a fix is needed, it comes first.

One deploy serves every recovery that is due. If its run is skipped because a newer commit is on `main`, do not start it again: act on the newer commit's own line.

This word covers nothing else. It gives no deploy for an uncertain outcome, for "Differs", for "no revision file", or for a slow delivery, and no change at the hosting provider.
```

### Order

1. **Revision file.** It changes nothing else, and its own deploy puts the first file on the site.
2. **"Record delivery" job.** The run of its own merge writes the first line and sets the first recorded delivery. If this came first, every deploy would be uncertain for want of a file.
3. **Agent docs text.** Ivan's word takes effect here, once the lines it depends on exist. Until then an agent starts a production deploy only when asked.

Each of the three merges is itself a production deploy under the present workflow.

## Open points

Points 1 to 11 are those of nisavid/pipelines#94, in its order; the last five are cases the answers leave open or do not fit. "CLI" is firebase-tools 15.34.0, and "workflow" is [the site's deployment workflow](https://github.com/nisavid/nisavid.io/blob/8628d38449b543d25219cd12ef1a950cb3ba874d/.github/workflows/firebase-deploy.yml).

| Point | How it is settled | Handling |
| --- | --- | --- |
| 1a. Does the log of a stopped deploy name the parts it released? (S06, S10, S11, S12, S14) | Read from source | The CLI can name them, so a partial line can arise. The function goes first ([target order](https://github.com/firebase/firebase-tools/blob/v15.34.0/src/deploy/index.ts#L37-L50), [kept by the filter](https://github.com/firebase/firebase-tools/blob/v15.34.0/src/filterTargets.ts#L11-L21), [one after another](https://github.com/firebase/firebase-tools/blob/v15.34.0/src/deploy/index.ts#L133-L137)) and logs "Successful update operation" or "Skipped (No changes detected)" ([source](https://github.com/firebase/firebase-tools/blob/v15.34.0/src/deploy/functions/release/fabricator.ts#L1236-L1244)). The pages log "releasing new version..." and then "release complete" ([source](https://github.com/firebase/firebase-tools/blob/v15.34.0/src/deploy/hosting/release.ts#L45-L65)). When the CLI fails, it ends with its own [error line](https://github.com/firebase/firebase-tools/blob/v15.34.0/src/logError.ts#L4-L22). A function release that starts logs ["updating" or "creating"](https://github.com/firebase/firebase-tools/blob/v15.34.0/src/deploy/functions/release/fabricator.ts#L1217-L1227). The CLI [starts the update and then polls it](https://github.com/firebase/firebase-tools/blob/v15.34.0/src/deploy/functions/release/fabricator.ts#L843-L849), so an error there does not show that the old function is still live. "Pages released, function not" cannot arise with this CLI, because a function error [stops it](https://github.com/firebase/firebase-tools/blob/v15.34.0/src/deploy/functions/release/index.ts#L140-L162) before the pages release. The rules that follow from this are under [Reading the log of a stopped deploy](#reading-the-log-of-a-stopped-deploy). |
| 1b. Is the log of a deploy that was timed out or cancelled complete and readable by the record job? | Not observed | The first stopped deploy settles it: compare its step log with the rules under [Reading the log of a stopped deploy](#reading-the-log-of-a-stopped-deploy). Until then, a log that is missing or ends without the CLI's error line leaves the parts it does not name uncertain. |
| 2a. Does caching delay a new revision file? | Documented | A redeploy [clears the hosting cache](https://firebase.google.com/docs/hosting/manage-cache), whose key includes the query string. The site's [README](https://github.com/nisavid/nisavid.io/blob/8628d38449b543d25219cd12ef1a950cb3ba874d/README.md?plain=1#L106) also names the Cloudflare CDN, which by default [does not cache this file type](https://developers.cloudflare.com/cache/concepts/default-cache-behavior/#default-cached-file-extensions) and also [keys on the query string](https://developers.cloudflare.com/cache/how-to/cache-keys/). A new query string on each read therefore avoids a cached copy under default settings. |
| 2b. How soon can the new file be read, and can the run read it at all? | Not observed | The first deploys with the record job settle it: the job logs the time from the end of the deploy step to the first correct read. The README also names [Cloudflare Bot Fight Mode](https://github.com/nisavid/nisavid.io/blob/8628d38449b543d25219cd12ef1a950cb3ba874d/README.md?plain=1#L126), which [may challenge automated requests and cannot be skipped for one path by a custom rule](https://developers.cloudflare.com/bots/get-started/bot-fight-mode/). If it blocks the check, every delivery stays uncertain, and any change to that setting is a separate decision. |
| 3. Content, not status; no leading dot (S16) | Read from source | The hosting configuration [has dot files on its ignore list](https://github.com/nisavid/nisavid.io/blob/8628d38449b543d25219cd12ef1a950cb3ba874d/firebase.json#L12) and [serves the home page for unmatched paths](https://github.com/nisavid/nisavid.io/blob/8628d38449b543d25219cd12ef1a950cb3ba874d/firebase.json#L18-L21). The file name and the whole-body test above follow from that. |
| 4a. Does a job that times out show as failed or cancelled? (S04, S06) | Documented | GitHub [cancels a job at its time limit](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idtimeout-minutes). The line does not depend on the label: the record job looks at which step was reached and at the log. |
| 4b. Can a newer run cancel a validation run as well as a waiting deploy? (S05, S27) | Read from source | A waiting deploy, yes; a validation run, no. Only the deploy job is in the shared [concurrency group](https://github.com/nisavid/nisavid.io/blob/8628d38449b543d25219cd12ef1a950cb3ba874d/.github/workflows/firebase-deploy.yml#L111-L113), where a newer job [replaces the waiting one](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency); the [validation job](https://github.com/nisavid/nisavid.io/blob/8628d38449b543d25219cd12ef1a950cb3ba874d/.github/workflows/firebase-deploy.yml#L21-L24) has none. If a validation run is cancelled some other way, the Failed row covers it. |
| 4c. How does a deploy cancelled while waiting look in the run data? (S27, S30) | Not observed | The first such cancellation settles it: read that job's steps and conclusion. Until then, a cancelled deploy job in which no step started counts as cancelled while waiting. |
| 5. Does a deploy asked for while deploys are switched off run? (S34) | Read from source | No. The deploy job's [own condition](https://github.com/nisavid/nisavid.io/blob/8628d38449b543d25219cd12ef1a950cb3ba874d/.github/workflows/firebase-deploy.yml#L103-L105) requires the switch, for a manual run too. A deploy that has already started is [not stopped by the switch](https://github.com/nisavid/nisavid.io/blob/8628d38449b543d25219cd12ef1a950cb3ba874d/docs/firebase-deployment.md?plain=1#L570-L572). |
| 6. Does a failed or partial line change after a later delivery? (S13) | Rule chosen | It stays, as the answers already have the superseded and switched-off lines stay. The line is about that commit's deploy, and that deploy did fail. |
| 7. Is a recovery started again when a newer commit makes its run skip? (S09) | Rule chosen | No. The newer commit's run is already the deploy of the latest main, and its own line decides what follows. A restart would duplicate the recovery that line brings, or start a deploy that the hold withholds. |
| 8. What does a later run add to a commit already delivered or uncertain? (S20) | Rule chosen | A delivered commit stays delivered however the later run ends, because the answers say that such a run does not undo that record. An uncertain commit's line changes only if the later run finishes its deploy, because a stopped deploy proves nothing new about the earlier one. The later run's own outcome still brings an uncertain commit its recovery: the answers withhold one only while the deploy itself is uncertain, and a later deploy that failed or went out in part is not. |
| 9. What if a later change reverts one that is uncertain or carried? (S25) | Needs Ivan | When the reverting commit is delivered, does the reverted change count as delivered too? Proposed answer: yes, by git history alone. A run can check that for every commit, while a partial revert cannot be detected reliably. The cost is that a change can read as delivered although its content was never live. The alternative is to leave a fully reverted change on its earlier line. Until that is answered the change keeps its earlier line. The record job's rules and the agent docs text above are written for the proposed answer, and both change if he chooses the other. Neither starts a deploy. |
| 10. Which agent does what? | Rule chosen | One delivery agent holds every task the answers name, also the catch-up when Ivan switches deploys back on himself. The agent docs text above lists the tasks and says how an agent knows that they are its own, and what happens when no agent has them. A single holder keeps two agents from starting the same recovery. |
| 11. In which order do the changes land, and what of earlier deploys? (S26) | Rule chosen | The order above. Earlier deploys get no line, because nothing on the site could confirm them. |
| Skipped with a newer commit on main and the switch off (S29) | Read from source | The switch line, and a catch-up is due. The switch is tested [before the job starts](https://github.com/nisavid/nisavid.io/blob/8628d38449b543d25219cd12ef1a950cb3ba874d/.github/workflows/firebase-deploy.yml#L103-L105), and the newer commit only by [a step inside it](https://github.com/nisavid/nisavid.io/blob/8628d38449b543d25219cd12ef1a950cb3ba874d/.github/workflows/firebase-deploy.yml#L163-L173), so the switch is what skipped the deploy. |
| The site serves a commit whose own deploy stopped, after a later deploy finished unconfirmed (S41) | Needs Ivan | Is the commit whose deploy stopped then uncertain, not delivered, or delivered? Until that is answered it stays uncertain, also when the read names a later commit that contains it and whose own deploy stopped. The answers would have it follow the later commit, which that read settles as not delivered, although the site serves it. Delivered does not fit either, because its own run did not finish the function. Proposed answer: uncertain. The later commit's redeploy is the same in every case. |
| The latest main is uncertain after a stopped deploy, and a recovery or catch-up is due for another reason (S43 to S51) | Needs Ivan | Does it start? Until that is answered it does not: this is the hold, start condition 6. Read literally, the Failed and Promotion answers start it, while the Uncertain answer gives no recovery for an uncertain deploy, and every recovery is a deploy of that same latest main. Proposed answer: it does not start. Otherwise production deploys could follow one another for as long as each one stops without a clear log. The cost is that nothing more goes out until the next merge deploys or someone asks for a deploy. The plan sets no separate cap on repeated redeploys: this rule stops those whose outcome is unknown, but only while the hold is on. A later read can end the hold: if the latest main's present line comes from an earlier deploy that finished, the read settles that commit, although the outcome of its newest deploy is still unknown. If it is settled as not delivered, a redeploy can then start. A newer commit on main ends the hold, even while the earlier commit is still uncertain. If the newer commit's run then fails before its deploy, an older commit's redeploy can start. |
| A status read fails after a recorded delivery (S38) | Rule chosen | A failed read shows nothing about the site, so it neither undoes the delivery nor counts as a difference. |
| Lag of a change that a newer commit carried (S40) | Rule chosen | It is recorded, because the answers measure from a merge until the site serves that change. Leaving it out would hide the longest waits. |

## Rehearsal

[The rehearsal](rehearsal.md) shows, with stand-ins, the line and the recovery that these rules give in each scenario. It also lists [what it does not show](rehearsal.md#what-the-rehearsal-does-not-show).
