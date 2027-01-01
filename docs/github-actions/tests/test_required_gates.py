"""Run the gates' shell steps from the reference workflows against a stand-in for gh."""

import copy
import json
import os
import re
import subprocess
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
GUIDE = os.path.dirname(HERE)
REPO, RUN_ID, ATTEMPT = "example/project", "4242", "3"
JOBS = "repos/%s/actions/runs/%s/attempts/%s/jobs?per_page=100" % (REPO, RUN_ID, ATTEMPT)
TRIES = 6

# Answers call N with the file N (or the last one) and the exit status beside it.
# With no answer set up, it fails at once.
# It refuses any request but the one for this attempt's jobs.
FAKE_GH = """#!/bin/sh
printf 'call\\n' >>"$FAKE_DIR/calls"
[ "$*" = "api --paginate --slurp $FAKE_JOBS" ] || { echo "unexpected: gh $*" >&2; exit 64; }
[ "$GITHUB_TOKEN" = job-token ] && [ -z "${GH_TOKEN+set}" ] || { echo "wrong token" >&2; exit 65; }
n=$(grep -c call "$FAKE_DIR/calls")
[ "$n" -le "$FAKE_ANSWERS" ] || n=$FAKE_ANSWERS
[ "$n" -gt 0 ] || { echo "no answer set up" >&2; exit 66; }
cat "$FAKE_DIR/$n.json"
exit "$(cat "$FAKE_DIR/$n.status")"
"""


def gate_job(filename):
    """The text of jobs.required, up to the next job."""
    with open(os.path.join(GUIDE, filename), encoding="utf-8") as handle:
        text = handle.read()
    return re.search(r"^  required:\n(?:(?:    .*)?\n)+", text, re.M).group(0)


def block(text, key):
    """The literal block `key: |` of a job's text, without its indentation."""
    indent, body = re.search(r"^( +)%s: \|\n((?:\1 +.*\n|\n)+)" % key, text, re.M).groups()
    return textwrap.dedent(body)


def fixture(attempt):
    name = "btclib-benchmarks-run-32039982923-attempt-%d.json" % attempt
    with open(os.path.join(HERE, "fixtures", name), encoding="utf-8") as handle:
        return json.load(handle)


def job(name, conclusion="success", status="completed"):
    return {"name": name, "status": status, "conclusion": conclusion}


def listing(*jobs, size=100):
    """The pages that gh --paginate --slurp returns for these jobs."""
    jobs = [dict(entry, id=number) for number, entry in enumerate(jobs, 1)]
    return [{"total_count": len(jobs), "jobs": jobs[at:at + size]} for at in range(0, len(jobs), size)]


GATE = job("CI gate", None, "in_progress")
BUILD = job("build")
TESTS = [job("test (ubuntu-latest)"), job("test (ubuntu-24.04-arm)"), job("test (macos-latest)")]


class GateCase(unittest.TestCase):
    workflow = "required-matrix-gate.yml"

    def run_gate(self, *answers, needs="success,success", covered=None):
        """Run the gate's step. An answer is the pages gh returns, or a pair of raw output and exit status."""
        text = gate_job(self.workflow)
        with tempfile.TemporaryDirectory() as folder:
            for name, body in (("gh", FAKE_GH), ("sleep", "#!/bin/sh\n")):
                path = os.path.join(folder, name)
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(body)
                os.chmod(path, 0o755)
            for number, answer in enumerate(answers, 1):
                raw, status = answer if isinstance(answer, tuple) else (json.dumps(answer), 0)
                for suffix, body in (("json", raw), ("status", str(status))):
                    with open(os.path.join(folder, "%d.%s" % (number, suffix)), "w", encoding="utf-8") as handle:
                        handle.write(body)
            env = {"PATH": folder + os.pathsep + os.environ["PATH"], "FAKE_DIR": folder, "FAKE_JOBS": JOBS,
                   "FAKE_ANSWERS": str(len(answers)),
                   "GITHUB_REPOSITORY": REPO, "GITHUB_RUN_ID": RUN_ID, "GITHUB_RUN_ATTEMPT": ATTEMPT,
                   "GITHUB_TOKEN": "job-token", "GH_TOKEN": "another-token", "NEEDS_RESULTS": needs}
            if "COVERED_JOBS: |" in text:
                env["COVERED_JOBS"] = block(text, "COVERED_JOBS") if covered is None else covered
            shell = re.search(r"^ +shell: (\w+)$", text, re.M).group(1)
            done = subprocess.run([shell, "-c", block(text, "run")], env=env, text=True, timeout=30,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            calls = os.path.join(folder, "calls")
            self.calls = 0
            if os.path.exists(calls):
                with open(calls, encoding="utf-8") as handle:
                    self.calls = len(handle.readlines())
        self.output = done.stdout
        return done.returncode

    def assert_passes(self, *answers, calls=1, **kwargs):
        self.assertEqual(self.run_gate(*answers, **kwargs), 0, self.output)
        self.assertEqual(self.calls, calls)

    def assert_fails(self, reason, *answers, calls=TRIES, **kwargs):
        self.assertEqual(self.run_gate(*answers, **kwargs), 1, self.output)
        self.assertIn(reason, self.output)
        self.assertEqual(self.calls, calls)


class MatrixGateTest(GateCase):
    def test_passes_when_every_covered_job_succeeded(self):
        self.assert_passes(listing(BUILD, *TESTS, GATE))

    def test_needs_says_success_while_the_api_says_failure(self):
        for conclusion in ("failure", "cancelled", "skipped", "timed_out", "neutral", "action_required"):
            with self.subTest(conclusion):
                failed = job("test (macos-latest)", conclusion)
                self.assert_fails("test (macos-latest): completed, %s." % conclusion,
                                  listing(BUILD, *TESTS[:2], failed, GATE))

    def test_a_covered_job_outside_the_matrix_is_judged_too(self):
        self.assert_fails("build: completed, failure.", listing(job("build", "failure"), *TESTS, GATE))

    def test_recorded_run_whose_gate_passed_over_a_failed_matrix_job(self):
        covered = "6 Run the suite on *\n"
        for attempt, check in ((1, self.assert_fails), (2, self.assert_passes)):
            with self.subTest(attempt=attempt):
                page = fixture(attempt)
                # The gate itself was still running when it would have read this.
                gate = next(entry for entry in page["jobs"] if entry["name"] == "test: every job passed")
                gate.update(status="in_progress", conclusion=None)
                reason = ["Run the suite on 3.13, ubuntu-latest: completed, failure."] if attempt == 1 else []
                check(*reason, [page], needs="success", covered=covered)

    def test_needs_still_decides_first(self):
        good = listing(BUILD, *TESTS, GATE)
        for needs in ("", "success,", ",success", "success,failure", "cancelled,success", "success,skipped",
                      "success,other", "success success", "success\nsuccess"):
            with self.subTest(needs):
                self.assert_fails("Needed job results: ", good, needs=needs, calls=0)

    def test_fails_when_the_api_cannot_be_read(self):
        good = json.dumps(listing(BUILD, *TESTS, GATE))
        for name, answer in {"error": ('{"message":"Not Found"}', 1), "late error": (good, 1), "empty": ("", 0),
                             "cut short": (good[:-9], 0), "no pages": ("[]", 0), "no jobs": ("[{}]", 0),
                             "an error as the answer": ('[{"message":"Not Found"}]', 0)}.items():
            with self.subTest(name):
                self.assert_fails("try 6 of 6", answer)

    def test_reads_every_page(self):
        many = [job("test (%d)" % number) for number in range(1, 151)]
        covered = "1 build\n150 test (*)\n"
        pages = listing(BUILD, *many, GATE)
        self.assertEqual(len(pages), 2)
        self.assert_passes(pages, covered=covered)
        many[-1] = job("test (150)", "failure")
        self.assert_fails("test (150): completed, failure.", listing(BUILD, *many, GATE), covered=covered)

    def test_fails_when_a_page_is_missing(self):
        # Every covered job is on the first page, so only the total shows the gap.
        pages = listing(BUILD, *TESTS, GATE, size=4)
        self.assertEqual(len(pages), 2)
        incomplete = "The job listing is incomplete or changed while it was read."
        self.assert_fails(incomplete, pages[:1])
        self.assert_fails(incomplete, [pages[0], pages[0]])

    def test_fails_when_a_page_repeats_or_the_total_changes(self):
        incomplete = "The job listing is incomplete or changed while it was read."
        pages = listing(BUILD, *TESTS, GATE, job("lint"), job("docs"), job("site"), size=4)
        repeated = [pages[0], dict(pages[1], jobs=[pages[1]["jobs"][0]] * 4)]
        self.assert_fails(incomplete, repeated)
        # Every ID is there, and job 3 comes twice in place of the missing macOS job.
        overlapping = listing(BUILD, *TESTS[:2], GATE)[0]["jobs"]
        self.assert_fails(incomplete, [{"total_count": 4, "jobs": overlapping[:3]},
                                       {"total_count": 4, "jobs": overlapping[2:]}])
        changed = copy.deepcopy(pages)
        changed[1]["total_count"] += 1
        self.assert_fails(incomplete, changed)

    def test_fails_when_a_job_has_no_id(self):
        for job_id in ({}, {"id": None}):
            with self.subTest(job_id):
                self.assert_fails("The job listing is incomplete or changed while it was read.",
                                  [{"total_count": 1, "jobs": [dict(BUILD, **job_id)]}],
                                  needs="success", covered="1 build\n")

    def test_fails_when_a_covered_job_is_missing(self):
        self.assert_fails("Expected 1 of build, found 0.", listing(*TESTS, GATE))
        self.assert_fails("Expected 3 of test (*), found 2.", listing(BUILD, *TESTS[:2], GATE))

    def test_fails_when_the_matrix_has_grown_past_its_line(self):
        self.assert_fails("Expected 3 of test (*), found 4.", listing(BUILD, *TESTS, job("test (new)"), GATE))

    def test_fails_when_a_covered_job_is_unfinished(self):
        for status in ("queued", "in_progress", "waiting"):
            with self.subTest(status):
                self.assert_fails("test (macos-latest): %s, null." % status,
                                  listing(BUILD, *TESTS[:2], job("test (macos-latest)", None, status), GATE))
        # A conclusion does not count until the job is completed.
        self.assert_fails("build: in_progress, success.",
                          listing(job("build", "success", "in_progress"), *TESTS, GATE))

    def test_reads_again_when_the_listing_is_behind(self):
        behind = listing(BUILD, *TESTS[:2], job("test (macos-latest)", None, "in_progress"), GATE)
        good = listing(BUILD, *TESTS, GATE)
        self.assert_passes(behind, ("", 1), good, calls=3)

    def test_each_gate_in_a_shared_run_judges_only_its_own_jobs(self):
        run = listing(BUILD, *TESTS, GATE, job("docs (html)"), job("docs (pdf)", "failure"),
                      job("Docs gate", None, "in_progress"), job("optional", "failure"))
        self.assert_passes(run)
        self.assert_fails("docs (pdf): completed, failure.", run, needs="success", covered="2 docs (*\n")

    def test_does_not_judge_the_comment_job(self):
        for comment in (job("gate-passed", None, "queued"), job("gate-passed", "failure"),
                        job("gate-passed", "skipped")):
            with self.subTest(comment):
                self.assert_passes(listing(BUILD, *TESTS, GATE, comment))

    def test_called_workflow_finds_its_jobs_by_the_callers_prefix(self):
        called = [dict(entry, name="ci / " + entry["name"]) for entry in (BUILD, *TESTS, GATE)]
        other = [dict(entry, name="docs / " + entry["name"], conclusion="failure") for entry in (BUILD, *TESTS)]
        run = listing(*called, *other, job("All gates", None, "queued"))
        self.assert_passes(run, covered="1 ci / build\n3 ci / test (*)\n")
        # Without the prefix, the gate does not find its jobs in the caller's run.
        self.assert_fails("Expected 1 of build, found 0.", run)

    def test_names_are_matched_literally(self):
        run = listing(job("test [a.c]"), job("test [abc]", "failure"), GATE)
        self.assert_passes(run, needs="success", covered="1 test [a.c]\n")
        self.assert_fails("Expected 1 of test, found 0.", run, needs="success", covered="1 test\n")

    def test_a_star_can_stand_anywhere_in_the_name(self):
        run = listing(job("ubuntu-latest tests"), job("macos-latest tests"), GATE, job("ci (a) / CI gate"),
                      job("ci (b) / CI gate"), job("ci (a) / base check", "skipped"))
        both = {"needs": "success,success", "covered": "2 * tests\n2 ci (*) / CI gate\n"}
        self.assert_passes(run, **both)
        run[0]["jobs"][1]["conclusion"] = "failure"
        self.assert_fails("macos-latest tests: completed, failure.", run, **both)
        # The parts around the star may not share characters.
        self.assert_fails("Expected 1 of aba*aba, found 0.", listing(job("aba")), needs="success",
                          covered="1 aba*aba\n")
        self.assert_fails("Cannot read this COVERED_JOBS line: 1 a*b*", listing(job("ab")), needs="success",
                          covered="1 a*b*\n")

    def test_the_example_lines_do_not_match_a_longer_name(self):
        others = [job("test (ubuntu-latest) summary", "failure"), job("test (a) / build", "failure")]
        self.assert_passes(listing(BUILD, *TESTS, GATE, *others))

    def test_fails_when_a_pattern_also_matches_the_gate(self):
        run = listing(job("Docs html"), job("Docs pdf"), job("Docs gate", None, "in_progress"))
        self.assert_fails("Expected 2 of Docs *, found 3.", run, needs="success", covered="2 Docs *\n")

    def test_no_job_satisfies_two_lines(self):
        twice = " matches more than one COVERED_JOBS line."
        # Without this rule, each of these passes over a failed or missing job.
        units = [job("test-unit (a)"), job("test-unit (b)")]
        for name, jobs, covered in (
                ("test (macos-latest)", [job("build (linux)", "failure"), *TESTS], "3 test (*)\n3 test (*)\n"),
                ("test-unit (a)", units, "2 test*\n2 test-unit (*\n"),
                ("build", [BUILD], "1 build\n1 build\n")):
            with self.subTest(covered):
                self.assert_fails(name + twice, listing(*jobs, GATE), covered=covered)

    def test_fails_when_covered_jobs_cannot_be_trusted(self):
        good = listing(BUILD, *TESTS, GATE)
        one_each = "COVERED_JOBS needs one line for each job in needs."
        for covered, reason in {"": one_each, "3 test (*)\n": one_each, "1 build\n3 test (*)\n1 CI gate\n": one_each,
                                "build\n3 test (*)\n": "Cannot read this COVERED_JOBS line: build",
                                "0 build\n3 test (*)\n": "Cannot read this COVERED_JOBS line: 0 build",
                                "1 \n3 test (*)\n": "Cannot read this COVERED_JOBS line: 1 "}.items():
            with self.subTest(covered):
                self.assert_fails(reason, good, covered=covered)

    def test_the_stand_in_does_not_hang_without_an_answer(self):
        self.assert_fails("no answer set up")

    def test_has_actions_read_and_nothing_more(self):
        permissions = re.findall(r"^    permissions:(.*)\n((?:      .*\n)*)", gate_job(self.workflow), re.M)
        self.assertEqual(permissions, [("", "      actions: read\n")])


class PlainGateTest(GateCase):
    """Today's gate stays as it was: no token, no API read."""

    workflow = "required-gate.yml"

    def test_judges_needs_alone(self):
        self.assert_passes(needs="success,success", calls=0)
        for needs in ("", "success,", "success,failure", "cancelled", "skipped,success"):
            with self.subTest(needs):
                self.assert_fails("Needed job results: ", needs=needs, calls=0)

    def test_has_no_permissions(self):
        self.assertIn("\n    permissions: {}\n", gate_job(self.workflow))
        self.assertNotIn("github.token", gate_job(self.workflow))


if __name__ == "__main__":
    unittest.main()
