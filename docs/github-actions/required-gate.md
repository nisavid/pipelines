# Required gate jobs in GitHub Actions

End each workflow that gates merging with one [required gate job](required-gate.yml).
The gate succeeds only when it receives at least one result and every result
is `success`. The example uses `build` and `test` as placeholders. Copy
`jobs.required` into your workflow and list your required jobs in `needs`.

If a job in `needs` has a `strategy.matrix`, use the
[gate for a matrix workflow](required-matrix-gate.yml) instead. For a matrix
job, `needs.*.result` may not show that one of its jobs failed, so this gate
could pass over the failure. See
[Gate a workflow with a matrix job](#gate-a-workflow-with-a-matrix-job).

## Wire the gate

1. List every job whose success is required in `needs`, even when another
   listed job already depends on it. To add an existing job to the gate, edit
   `needs`. The step reads `needs.*.result` for all direct dependencies and
   fails on `failure`, `cancelled`, `skipped`, or any other value besides
   `success`. The gate relies on GitHub supplying a documented `result` for
   each direct dependency because `needs.*.result` omits dependencies without
   that property. With one `success` and one missing `result`, the gate would
   pass. The log lists the results in an unspecified order. Use the run's job
   list to see which job reported each result. Leave `continue-on-error` off
   for required work.
   [GitHub Actions contexts](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#needs-context),
   [Object filters](https://docs.github.com/en/actions/reference/workflows-and-actions/expressions#object-filters)
2. For required work that only applies to some changes, keep its job eligible
   to run. Put the applicability condition on the work's steps and add a step
   that logs a successful no-op when the work does not apply. Leave purely
   optional jobs out of `needs`.
3. Keep `if: ${{ always() }}` on the gate job and its shell step. GitHub
   accepts `skipped` and `neutral` conclusions for required checks. The gate
   must run and explicitly fail on a non-success result. Keep it short and
   self-contained so it can finish during ordinary cancellation. Cancelling
   the entire run can still prevent the gate from reaching its shell step.
   The gate sets `shell` and `working-directory` to override workflow
   `defaults.run`.
   [Required status check troubleshooting](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks#handling-skipped-but-required-checks),
   [Expressions](https://docs.github.com/en/actions/reference/workflows-and-actions/expressions#always),
   [Workflow cancellation](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-cancellation)
4. Set the gate's `name` to a stable name unique across all jobs in the
   repository's workflows. Use the workflow's purpose as a prefix, such as
   `CI gate` or `Docs gate`.
   [About protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches#about-branch-protection-rules)

## Gate a workflow with a matrix job

For a matrix job, `needs.*.result` may not show that one of its jobs failed.
In four public runs, one or more jobs of a matrix failed, a gate that fails on
`failure`, `cancelled`, and `skipped` succeeded, and the run concluded
`failure`. [One of them](https://github.com/btclib-org/btclib-benchmarks/actions/runs/32039982923/attempts/1)
is replayed in the tests, and
[#103](https://github.com/nisavid/pipelines/issues/103) lists all four. The
value that those gates received was not recorded. No such run is known for a
workflow without a matrix job, so the [plain gate](required-gate.yml) stays
the one to use there.

The [matrix gate](required-matrix-gate.yml) checks `needs.*.result` first, as
the plain gate does. It then lists the jobs of its own run attempt through the
API and passes only if every job it covers is completed with the conclusion
`success`. The steps in [Wire the gate](#wire-the-gate) apply to it too.
[List jobs for a workflow run attempt](https://docs.github.com/en/rest/actions/workflow-jobs#list-jobs-for-a-workflow-run-attempt)

1. Copy `jobs.required` from the matrix gate and list your required jobs in
   `needs`.
2. In `COVERED_JOBS`, write one line for each job in `needs`: how many jobs it
   runs, a space, and their name in the run's job list. Write 1 for a job
   without a matrix. For a job with `uses`, see
   [Use the matrix gate in a called workflow](#use-the-matrix-gate-in-a-called-workflow).
   One `*` in the name, at any place, stands for any text. The listing shows
   names, not job IDs, so use the job's `name` if it has one. Without a
   `name`, the jobs of the example's matrix are listed as
   `test (ubuntu-latest)` and so on, which `3 test (*)` matches. For
   `name: ${{ matrix.os }} tests`, write `3 * tests`. Copy the names from a
   real run.

   A line must match the jobs of its own `needs` entry and no other job in the
   run, including the gate itself. `2 Docs *` also matches `Docs gate`, for
   example. Rename a job if no such line can be written. The gate fails if a
   job matches two lines, but it cannot tell that a job matched by one line is
   the wrong one.
   [Workflow syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idname)
3. When you add or remove a matrix value or rename a job, change its line. The
   gate fails until the count and the name match. If an earlier job computes
   the matrix, have that job output the count too, add it to `needs`, and use
   `${{ needs.<job_id>.outputs.<output_id> }}` as the count.
4. Keep the gate's `permissions` at `actions: read`, which reading the jobs
   takes. Every permission that is not listed is set to `none`. The step needs
   `bash`, `gh`, and `jq` on the runner.
   [Permissions for GitHub Apps](https://docs.github.com/en/rest/authentication/permissions-required-for-github-apps#repository-permissions-for-actions),
   [Workflow syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#permissions)

The gate fails if the API cannot be read, if the jobs it received do not add
up to the listing's `total_count`, or if a covered job is missing, unfinished,
or anything but successful. It reads up to six times, five seconds apart, in
case the listing is briefly behind the run. After each try that fails, the log
says what was wrong and names each covered job that did not succeed. If
`needs.*.result` already holds another value than `success`, the gate fails
before it lists any jobs, and the log shows only those values, as the plain
gate's does.
[Pagination](https://docs.github.com/en/rest/using-the-rest-api/using-pagination-in-the-rest-api)

The gate ignores every job that `COVERED_JOBS` does not name. Several gates
can therefore share one run, each with its own list. Do not list the gate
itself, which is still running when it reads, or a comment job such as
`gate-passed`, which starts only after the gate.

After "Re-run failed jobs", the new attempt's listing also held the jobs that
were not run again. This was observed in the three runs above that were re-
run, and GitHub's documentation does not promise it. If such a job were
missing, the gate would fail, and re-running all jobs should give a full list.
[Re-running workflows and jobs](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs)

### Use the matrix gate in a called workflow

Under `workflow_call`, the `github` context is the caller's, so the gate lists
the jobs of the caller's whole run. Four things follow:

- **Names carry the caller's prefix.** In observed runs, a called job is
  listed as `<calling job> / <called job>`, for example `ci / build`. Write
  the names that way in `COVERED_JOBS`. If the workflow also runs on its own,
  or several jobs call it, take the prefix as a required input. On its own
  triggers, such as `pull_request`, the workflow has no such input, and the
  prefix is empty.
- **The calling job must grant `actions: read`.** A called workflow can lower
  the permissions its caller passes but not raise them.
- **A calling job has no entry of its own.** In observed runs, a job with
  `uses` that ran was listed only through the jobs it called. If a matrix gate
  in the entry workflow needs it, name the called workflow's gate on its line,
  for example `1 docs / Docs gate`. If the called workflow has no gate, add
  one. If every job it runs is required, you can instead count them all on the
  one line, for example `2 lint / *`.
- **A calling job can have a matrix of its own.** Then the entry workflow's
  gate must be a matrix gate too. Its line counts the called gates, for
  example `2 ci (*) / CI gate` for two calls. In observed runs, the matrix
  values follow the calling job's ID or its fixed `name`, as in
  `ci (a) / build` or `Test (a) / build`. A `name` that uses `matrix` is
  listed as it evaluates, with no values added. Copy the prefix from a real
  run. If the called workflow's own gate is a matrix gate, pass that prefix to
  it, for example `job-prefix: "ci (${{ matrix.target }}) / "`.

[Reusing workflow configurations](https://docs.github.com/en/actions/reference/workflows-and-actions/reusing-workflow-configurations#github-context),
[Matrix with a reusable workflow](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows#using-a-matrix-strategy-with-a-reusable-workflow),
[Context availability](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#context-availability)

```yaml
# In the called workflow
on:
  workflow_call:
    inputs:
      job-prefix:
        type: string
        required: true

# In its gate's env
COVERED_JOBS: |
  1 ${{ inputs.job-prefix }}build
  3 ${{ inputs.job-prefix }}test (*)

# In the entry workflow
jobs:
  ci:
    uses: ./.github/workflows/ci.yml
    with:
      job-prefix: "ci / "
    permissions:
      actions: read
      contents: read # Grant what ci.yml's jobs request.
```

### Test the gates

```sh
python3 -I -B -m unittest discover -s docs/github-actions/tests
```

The tests run each gate's own shell step with `bash`, `sh`, and `jq` and make
no GitHub call: a stand-in for `gh` answers the one request the gate may send.

## Run it for every change that can merge

- Subscribe to `pull_request` activities `opened`, `synchronize`, `reopened`,
  and `edited`. Changing the base branch emits `edited` and runs the workflow,
  but do not assume that run tests the new base. In each of five base changes
  observed in test repositories, the `edited` run used the test merge commit
  from before the change and ran the old base's version of the workflow.
  Whether it always does has not been established. After every base change,
  check the gate run whose result the pull request shows for the required
  check. GitHub documents the run's `GITHUB_SHA` as the last merge commit on
  the pull request's merge branch. A job in the same run can compare that
  commit's first parent with the base the run's event names. Run the job only
  on `pull_request` events (`if: github.event_name == 'pull_request'`), check
  out with `fetch-depth: 2`, and in a step with `shell: bash`, set `BASE_REF`
  to `${{ github.event.pull_request.base.ref }}` and `BASE_SHA` to
  `${{ github.event.pull_request.base.sha }}` in its `env`, print `BASE_REF`,
  and run `test "$(git rev-parse "$GITHUB_SHA^1")" = "$BASE_SHA"`. Count the
  run as not checked against the pull request's current base unless that job
  succeeded and printed that base as `BASE_REF`. Both are needed: in each
  trial below, the run that started before the base change would have passed
  the comparison, although its event named the old base. Meeting both is not
  proof that the run tested the current base, and no run after a base change
  that met both was observed. This rests on observation, not on GitHub's
  documentation: the guide relies on no documented meaning of
  `pull_request.base.sha`. In four test-repository trials, the first parent
  matched `pull_request.base.sha` in each run before the base change. In
  those trials' `edited` runs, `pull_request.base.ref` named the new base,
  `pull_request.base.sha` was the new base's tip, and the first parent was
  the old base's tip. No run after a base branch advanced was observed. Keep
  the job out of the gate, which stays short and self-contained, and out of
  the gate's `needs`: a needed job that is skipped, as this one is on a merge
  group, fails the gate. Grant the job what its checkout needs:
  `actions/checkout` recommends `contents: read`. The observed runs that
  tested the old base also ran the old base's version of the workflow, so
  such a run has the comparison only if that version already has the job.
  Title and description edits also emit `edited` and run the workflow. Keep
  the required jobs and gate eligible on those edits. Skipping a needed job
  fails the gate, and skipping the gate itself can satisfy the required
  check.
  [Workflow events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request),
  [Pull request webhook](https://docs.github.com/en/webhooks/webhook-events-and-payloads#pull_request),
  [Required status check troubleshooting](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks#handling-skipped-but-required-checks),
  [Checkout permissions](https://github.com/actions/checkout#recommended-permissions)

  Keep `edited` in the list all the same. GitHub reports a base change as
  `edited`, so without that activity a base change starts no gate run, and
  there is no run to check. The cost is a repeated run on every title or
  description edit. [#63](https://github.com/nisavid/pipelines/issues/63)
  looked for a variant that skips those edits and found none better than
  repeating the run: one leaves a skipped gate under the required name, which
  GitHub accepts, and the other leaves a failed check under another name on
  every edit. If an app's description edits cause the repeated runs, see the
  next bullet.
- Like a person's edit, a title or description edit by a GitHub App or other
  automation emits `edited`. The event starts another workflow run unless the
  edit uses `GITHUB_TOKEN`. If an app writes summaries into the description,
  configure it to post them in a comment. For CodeRabbit, set the V2 key
  `reviews.high_level_summary_in_walkthrough` to `true` to put the summary in
  the walkthrough comment. Do not add this key to a `version: 3`
  configuration file. CodeRabbit settings can come from the organization or
  a repository file, so follow CodeRabbit's documentation and change the
  setting where the repository's settings are managed. On the first pull
  request that opens after the change and gets a CodeRabbit review, wait for
  the review to finish, then check that CodeRabbit did not edit the
  description.
  [CodeRabbit PR summaries](https://docs.coderabbit.ai/pr-reviews/summaries#moving-the-summary-to-the-walkthrough),
  [CodeRabbit configuration resolution](https://docs.coderabbit.ai/configuration/resolution),
  [Check which configuration a review used](https://docs.coderabbit.ai/configuration/guides/check-effective-configuration)
- Leave `pull_request` unfiltered by base branch and avoid `paths` and
  `paths-ignore` on the gating workflow. Workflow filters and skip directives
  in commit messages can leave required checks pending. Resolve merge conflicts
  before expecting a `pull_request` run.
  [Workflow events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request),
  [Required status check troubleshooting](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks#handling-skipped-but-required-checks)
- For a merge queue, also use `merge_group` with `types: [checks_requested]`.
  Make sure required jobs can run on the merge group's commit and that any
  applicability logic works without a pull request payload.
  [Merge group event](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#merge_group)
- The example triggers only on `pull_request` and `merge_group`. Keeping a
  `push` trigger on a gating workflow can add a second gate result under the
  same name to a pull request's head, and the two results can differ.
  Drop `push` from gating workflows, or move it to a separate workflow whose
  gate has its own name.
- With `GITHUB_TOKEN`, `opened`, `synchronize`, and `reopened` create runs that
  a user with write access must approve. A retarget using `GITHUB_TOKEN` emits
  `edited` and creates no run. After such a retarget, have a maintainer push a
  new commit to the pull request's head branch or reopen the pull request using
  their own credentials, then verify the new run against the new base. For
  unattended automation, use a GitHub App installation token or a personal
  access token to trigger runs without the `GITHUB_TOKEN` approval prompt.
  [Triggering a workflow from a workflow](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow#triggering-a-workflow-from-a-workflow)

## Require the gate

After the gate reports successfully, add its reported check name (for example,
`CI gate`) to the target branch ruleset's required status checks. Select
**GitHub Actions** as the expected source. Require only the gate from each
gating workflow. Keep the individual job results available for diagnosis in
the workflow run.
[Available rules for rulesets](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#require-status-checks-to-pass-before-merging)

## Opt in to a gate-passed comment

Copy `jobs.gate-passed` from the [reference workflow](required-gate.yml) into
one workflow only: the one whose final gate needs every gate. If your gates
run in separate workflows, first put them in one entry workflow (see
[Put multiple gates in one entry workflow](#put-multiple-gates-in-one-entry-workflow)).
Remove every other copy, including any in a called workflow: each copy posts
the head's only comment once its own gate passes and suppresses the rest.

The gate still ends the workflow's required work. The comment job runs after
that gate succeeds. Keep the comment job out of the gate's `needs` and out of
the branch's required checks. The comment job uses `pull-requests: write` to
post and sets `continue-on-error: true`. If only the comment job fails, the pull
request shows a failed advisory check. The workflow run still succeeds, and
the gate's check stays successful.

That failed check can still hold up automation that merges only when GitHub
reports the pull request's `mergeable_state` as `clean`, because the state may
be `unstable` instead. GitHub documents the GraphQL `UNSTABLE` merge state as
mergeable with a non-passing commit status, and counts the checks GitHub Actions
creates apart from commit statuses. A failed comment job making the state
`unstable` has not been observed on a hosted run. On the pull requests that such
automation merges, either skip the comment job with a condition in its `if` on
the base or head branch, which also means no comment there, or have the
automation accept `unstable` only when every required check passed and this
comment job is the only check or commit status that did not.
[MergeStateStatus](https://docs.github.com/en/graphql/reference/pulls#enum-mergestatestatus),
[Status checks](https://docs.github.com/en/pull-requests/reference/status-checks#types-of-status-checks-on-github)

The comment means only that every gate in this run passed at the stated
head. It does not mean the pull request can merge. Whether the pull request
can merge depends on the repository's merge rules, which GitHub enforces.
App checks, such as those from DCO or CodeRabbit, and gates that cannot join
the run, such as one on `pull_request_target`, are outside the comment's
scope. Other required checks can still be pending or failing. Anyone the
comment wakes still needs to read the pull request's checks before acting,
including any required checks from either group before merging.

The job skips merge-queue runs, pull requests from forks, and pull requests
that Dependabot opened or whose run Dependabot started.

A new comment triggers notifications. Who receives them depends on
subscriptions. For example, the pull request's author can receive a
notification. Add this job only where something waiting on a pull request
needs a fresh comment for each green head.
[Create an issue comment](https://docs.github.com/en/rest/issues/comments#create-an-issue-comment),
[About notifications](https://docs.github.com/en/subscriptions-and-notifications/concepts/about-notifications)

The job posts with `GITHUB_TOKEN`, so its comments start no workflow runs.
[Triggering a workflow from a workflow](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow#triggering-a-workflow-from-a-workflow)

The job posts at most once per pull request head. Its concurrency group
serializes comment jobs for that pull request and head across the repository
without cancelling the job in progress. An existing bot comment with either
the current marker or a legacy per-gate marker for that head suppresses a new
comment. A base change leaves the head SHA unchanged, and a force-push can
restore an earlier head. Sticky mode was removed.
[Workflow concurrency](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency)

The job reads the pull request's current head before writing. The step fails
if it cannot read the head and skips the write if the SHA differs from the
run's head. If the head changes between the read and the write, the job can
still write a comment for an older head.

If the repository already runs the earlier per-gate `gate-passed` job, the
two jobs do not see each other during an upgrade. The earlier job's
concurrency group includes `github.workflow_ref` and the new job's does not,
so GitHub does not serialize the two for the same head. Only the new job reads
the other's marker: the earlier job looks only for its own markers, such as
`<!-- gate-passed:<gate name>:<sha> -->`. A run that still uses the earlier
job can therefore post a second comment on a head the new job has already
commented on. After the upgrade merges, the runs known to still use the
earlier job include any gated run on another open pull request that has not
completed, and any re-run of a run that started before the merge.
A re-run uses the original run's `GITHUB_SHA`, so it runs the workflow from the
test merge commit it first ran on.
[Re-running workflows and jobs](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs)

To keep those runs from posting a second comment:

- Merge the upgrade only when no other open pull request has a gated run
  that has not completed.
- After the merge, do not re-run gated runs that started before the upgrade
  merged.

These two conditions may not cover every case. It is unsettled whether a new
run that starts after the merge on another open pull request, for example on
an `edited` event, can still use the earlier workflow because that pull
request's test merge commit has not been updated for the advanced base. That
has not been observed. The base-change runs described under
[Run it for every change that can merge](#run-it-for-every-change-that-can-merge)
used a test merge commit that had not been updated, which is related but does
not settle this case. The second-comment hazard itself is read from the two
versions of the workflow, not observed on a hosted run.

Keep the comment job on `pull_request` with the same-repository check.
`pull_request_target` would run with the base repository's token on other
people's pull requests.
[Workflow events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#pull_request_target),
[GITHUB_TOKEN](https://docs.github.com/en/actions/concepts/security/github_token)

### Put multiple gates in one entry workflow

Start with the [reference workflow](required-gate.yml) as the `pull_request`
entry point. In both forms below, replace `build` and `test` with the jobs shown,
set `jobs.required.name` to `All gates` and `jobs.required.needs` to `[ci, docs]`,
and keep `jobs.gate-passed` after `required`. List every gate in the final gate's
`needs`.

**Call reusable workflows.** Give each called workflow a `workflow_call`
trigger and a gate that fails when any of its required work fails or skips.
Grant each calling job the permissions its workflow needs, and pass any
secrets it uses with `secrets: inherit` or by name. Require only the entry
workflow's `All gates` check from GitHub Actions for the gates it covers.
A called workflow sees its caller's name in `github.workflow`; re-key any
concurrency group in a called workflow that uses it, or the called workflows
can cancel each other or the entry workflow's run. If a calling job or a called
workflow's job has a matrix, see
[Use the matrix gate in a called workflow](#use-the-matrix-gate-in-a-called-workflow).
[Reusing workflow configurations](https://docs.github.com/en/actions/reference/workflows-and-actions/reusing-workflow-configurations#supported-keywords-for-jobs-that-call-a-reusable-workflow)

```yaml
jobs:
  ci:
    uses: ./.github/workflows/ci.yml
    permissions:
      contents: read # Grant what ci.yml's jobs request.
  docs:
    uses: ./.github/workflows/docs.yml
    permissions:
      contents: read # Grant what docs.yml's jobs request.
```

GitHub documents `name` as the job's display name but does not specify the
reported check name for a job inside a reusable workflow. Verify the names
GitHub actually reports before relying on a called job's check name.
[Workflow syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idname),
[Reuse workflows](https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows),
[List check runs](https://docs.github.com/en/rest/checks/runs#list-check-runs-for-a-git-reference)

**Inline the gates.** Move each existing gate job whole, keeping its `needs`
and `if: ${{ always() }}`, and move the jobs it needs. Give every moved job a
unique job ID, and when you rename one, update every `needs` entry and
expression that refers to it. Keep each gate's existing `name` to keep today's
required check names. If a moved gate is a matrix gate, check that each line
of its `COVERED_JOBS` still matches only its own jobs, now that other jobs
share the run.

Moving a job into the entry workflow drops anything its old workflow set at
the top level: `permissions`, `env`, `defaults`, and `concurrency`. For each
moved job, compare its effective settings before and after, and give it at job
level whatever it relied on, keeping any value the job sets itself. Runs
triggered by Dependabot pull requests get a read-only `GITHUB_TOKEN` unless
`permissions` raises it, so a write scope at job level also reaches those
runs, which can run code from the updated dependencies. Grant one only where
that is acceptable. A job-level `concurrency` group applies to every job and
workflow in the repository that uses the same group, and it serializes jobs,
not runs: moved jobs that share one group wait on or cancel each other, and
jobs in separate groups can overlap jobs of another run. Choose groups for
what the old workflow-level group protected, and re-key any group built from
`github.workflow`, which now names the entry workflow.
[Workflow syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#permissions),
[GITHUB_TOKEN](https://docs.github.com/en/actions/concepts/security/github_token),
[Workflow concurrency](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency)

Job-level groups with `cancel-in-progress` can also split two runs on one
head. This caution is reasoned from the configuration and has not been
observed. Two runs queued close together on one head, for example after a base
change or another `edited` event, can each win different groups. If each run
has a job cancelled that its final gate depends on, directly or through
another gate, neither final gate should pass, because a gate fails on
`cancelled`.
An older run's final gate can pass only if none of the jobs it depends on was
cancelled, which might happen if that run won every group the two runs
contested. Whether its pass and its gate-passed comment can then be the latest
result for the required check is open. Separately, if an individual gate is
itself a required check, the older run might pass that gate while its final
gate fails. Which of two results with the same name on one head a required
check uses, and how it treats the results of a cancelled run, has not been
established here.

A review of this layout recommended one workflow-level group keyed on the
workflow, event name, and ref (for example
`${{ github.workflow }}-${{ github.event_name }}-${{ github.ref }}`), with
`cancel-in-progress: true`, while the `gate-passed` job keeps its own group.
This guide reads "one group" as replacing the job-level groups on the other
jobs. This layout is unverified. GitHub processes runs in a group in the
order each started waiting on the group, not the order in which the workflows
were dispatched, and says that ordering is not guaranteed, so the run from the
newer event is not promised to be the one that survives. When a run is
cancelled, a running job whose `if` still evaluates to true, such as the
gates' `always()`, is not cancelled, so do not assume that cancelling a run
stops its gate from reporting; as step 3 of [Wire the gate](#wire-the-gate)
says, cancelling the entire run can also keep a gate from reaching its shell
step. The layout does not show which base a run tested, so the base check in
[Run it for every change that can merge](#run-it-for-every-change-that-can-merge)
still applies.
[Workflow syntax](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#concurrency),
[Workflow cancellation](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-cancellation)

A moved job also runs on the entry workflow's events, without its old
triggers and filters. Put any condition those filters supplied in its steps,
as in step 2 of [Wire the gate](#wire-the-gate), and make it work on
`merge_group`, where `github.base_ref` is not available.
[GitHub Actions contexts](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#github-context)

Before switching the required checks, compare each moved job's last run in
its old workflow with its run in the entry workflow on each kind of event it
will now see: a pull request from this repository, a pull request from a fork
if the repository accepts them, a merge group, and a Dependabot pull request
if Dependabot opens them. The same steps should run, skip, and succeed. An
event the old workflow never ran on has no earlier run to compare. For that
event, check the moved job's run against what its steps are meant to do on
it.

```yaml
jobs:
  ci-build:
    runs-on: ubuntu-latest
    permissions:
      contents: read # Grant only the scopes this job's steps need.
    steps:
      - run: exit 1 # Replace this job with a moved job the CI gate needs.
  ci:
    name: CI gate
    needs: [ci-build]
    if: ${{ always() }}
    runs-on: ubuntu-latest
    steps:
      - run: exit 1 # Replace this job with the moved CI gate job.
  docs:
    name: Docs gate
    runs-on: ubuntu-latest
    steps:
      - run: exit 1 # Replace this job with the moved Docs gate job.
```

If you plan to replace the old required check names, wait for the new
`All gates` check to report successfully before switching the rule. Until then,
keep the old checks reporting, or pull requests wait on a required check that
never arrives. Remove every other gate-passed comment job, old or new, when
enabling the entry workflow's comment job.
