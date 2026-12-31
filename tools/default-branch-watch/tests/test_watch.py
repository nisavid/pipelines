import contextlib
import datetime
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import watch  # noqa: E402

REPO = "nisavid/computer-use-linux"
TRACED_SHA = "0abe2158a6a33d1145efae392c7d803a3008f7be"
RUN_ID = "47833579947"
FIRST = ("first-watcher", 101)  # made-up logins: a name and an account id
OTHER = ("other-watcher", 202)


def fixture(name):
    with open(os.path.join(HERE, "fixtures", name), encoding="utf-8") as handle:
        return json.load(handle)


def node(name, sha, protection=None, private=False, branch="main"):
    return {
        "nameWithOwner": name,
        "isPrivate": private,
        "defaultBranchRef": {
            "name": branch,
            "target": {"oid": sha},
            "branchProtectionRule": {"requiredStatusCheckContexts": protection} if protection else None,
        },
    }


def check_run(run_id, name, conclusion, at, status="completed", run="1"):
    url = "https://example.test/%s/actions/runs/%s/job/%s" % (name.replace(" ", "-"), run, run_id)
    return {"id": run_id, "name": name, "status": status, "conclusion": conclusion, "completed_at": at,
            "html_url": url, "details_url": url}


def rules_for(*contexts):
    return [{"type": "required_status_checks",
             "parameters": {"required_status_checks": [{"context": c} for c in contexts]}}]


class FakeGh:
    """A stand-in for GitHub: a REST read it was not set up for fails the test."""

    def __init__(self, pages=None, rules=None, runs=None, statuses=None, events=None, remaining=4000, failing=(),
                 suites=None, login=FIRST):
        self.pages = pages or []          # GraphQL result pages: lists of nodes
        self.rules, self.runs, self.statuses = rules or {}, runs or {}, statuses or {}
        self.events, self.remaining, self.failing = events or {}, remaining, set(failing)
        self.suites = suites or {}        # check-suite counts by path; 1 for any other commit with runs set up
        self.login = login                # the name and account id every GraphQL reply gives for its viewer
        self.calls, self.queries = [], []  # the login read is the call "login", an inventory page "graphql"

    def _check(self, path):
        self.calls.append(path)
        for needle in self.failing:
            if needle in path:
                raise watch.WatchError("%s failed: boom" % path)

    def rest(self, path):
        self._check(path)
        if path == "rate_limit":
            return {"resources": {"core": {"remaining": self.remaining}}}
        if path.startswith("repos/") and "/actions/runs/" in path:
            repo = "/".join(path.split("/")[1:3])
            run_id = path.rsplit("/", 1)[1]
            known = [run for key, pages in self.runs.items() if key.startswith("repos/%s/" % repo)
                     for page in pages for run in page if "/actions/runs/%s/" % run_id in run["html_url"]]
            if not known:
                raise AssertionError("no such run to read: " + path)
            return {"event": self.events.get(path, "push")}
        if path.endswith("/check-suites?per_page=1"):
            if path.replace("/check-suites?per_page=1", "/check-runs?per_page=100&filter=all") in self.runs:
                return {"total_count": self.suites.get(path, 1), "check_suites": []}
        raise AssertionError("unexpected read " + path)

    def rest_pages(self, path):
        self._check(path)
        if path in self.rules:
            value = self.rules[path]
            if isinstance(value, Exception):
                raise value
            return value
        if path in self.runs:
            return [{"check_runs": page} for page in self.runs[path]]
        if path in self.statuses:
            return self.statuses[path]
        raise AssertionError("unexpected read " + path)

    def graphql(self, query, cursor=None):
        self.queries.append(query)
        viewer = {"login": self.login[0], "databaseId": self.login[1]}
        if query == watch.LOGIN_QUERY:
            self._check("login")
            return {"data": {"viewer": viewer}}
        if query != watch.INVENTORY_QUERY:
            raise AssertionError("unexpected query " + query)
        self._check("graphql")
        index = int(cursor) if cursor else 0
        more = index + 1 < len(self.pages)
        viewer["repositories"] = {
            "pageInfo": {"hasNextPage": more, "endCursor": str(index + 1)}, "nodes": self.pages[index]}
        return {"data": {"viewer": viewer}}


def runs_path(repo, sha):
    return "repos/%s/commits/%s/check-runs?per_page=100&filter=all" % (repo, sha)


def suites_path(repo, sha):
    return "repos/%s/commits/%s/check-suites?per_page=1" % (repo, sha)


def statuses_path(repo, sha):
    return "repos/%s/commits/%s/statuses?per_page=100" % (repo, sha)


def rules_path(repo, branch="main"):
    return "repos/%s/rules/branches/%s?per_page=100" % (repo, branch)


def traced_gh(**kwargs):
    recorded = fixture("cul-0abe2158-check-runs.json")["check_runs"]
    return FakeGh(pages=[[node(REPO, TRACED_SHA)]],
                  rules={rules_path(REPO): [fixture("cul-main-rules.json")]},
                  runs={runs_path(REPO, TRACED_SHA): [recorded]},
                  statuses={statuses_path(REPO, TRACED_SHA): [[]]},
                  events={"repos/%s/actions/runs/%s" % (REPO, RUN_ID): fixture("cul-run-47833579947.json")["event"]}, **kwargs)


def at(day, hour=9):
    return lambda: datetime.datetime(2026, 12, day, hour, 17, tzinfo=datetime.timezone.utc)


def run(argv, gh, clock):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = watch.main(argv, gh=gh, clock=clock)
    return code, out.getvalue(), err.getvalue()


def item_ids(text):
    return [line.split(": ")[1] for line in text.splitlines() if line.startswith("item: ")]


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.state = self.dir.name

    def tearDown(self):
        self.dir.cleanup()

    def scan(self, gh, clock, *extra):
        return run(["scan", "--state-dir", self.state, *extra], gh, clock)

    def ledger(self):
        with open(os.path.join(self.state, "ledger.json")) as handle:
            return json.load(handle)

    def log_lines(self):
        with open(os.path.join(self.state, "run.log")) as handle:
            return handle.read().splitlines()


    def test_traced_failure_is_red_though_a_push_run_passed(self):
        code, out, _ = self.scan(traced_gh(), at(24))
        self.assertEqual(code, 0)
        self.assertIn("repository: %s (public)" % REPO, out)
        self.assertIn("check: cargo audit", out)
        self.assertIn("actions/runs/%s/job/" % RUN_ID, out)
        self.assertIn("at 2026-12-07T13:43:09Z", out)
        self.assertIn("run event: schedule", out)
        self.assertIn("commit when found: " + TRACED_SHA, out)
        self.assertNotIn("agnix", out)
        self.assertNotIn("publish crate", out)

    def test_reads_exact_check_runs_endpoint_and_never_the_rollup(self):
        gh = traced_gh()
        self.scan(gh, at(24))
        self.assertIn(runs_path(REPO, TRACED_SHA), gh.calls)
        self.assertFalse([c for c in gh.calls if c.endswith("/status") or "/status?" in c])
        self.assertFalse([q for q in gh.queries if "statusCheckRollup" in q or "contexts(" in q])


    def test_quiet_after_delivery_and_resent_when_unconfirmed(self):
        gh = traced_gh()
        ident = item_ids(self.scan(gh, at(24))[1])[0]
        self.assertEqual(run(["mark-sent", "--state-dir", self.state, ident], gh, at(24))[0], 0)
        self.assertEqual(self.scan(gh, at(24, 15))[1], "")
        self.assertIn("item: " + ident, self.scan(gh, at(25))[1])

    def test_pending_is_offered_again(self):
        gh = traced_gh()
        self.scan(gh, at(24))
        self.assertIn("delivery: pending", self.scan(gh, at(25))[1])

    def test_acknowledged_is_quiet_and_keeps_its_ref(self):
        gh = traced_gh()
        ident = item_ids(self.scan(gh, at(24))[1])[0]
        run(["ack", "--state-dir", self.state, "--ref", "their-record", ident], gh, at(24))
        self.assertEqual(self.scan(gh, at(30))[1], "")
        self.assertEqual(list(self.ledger()["entries"].values())[0]["ref"], "their-record")

    def test_green_closes_into_history_keeping_times_and_a_late_ack_still_lands(self):
        gh = traced_gh()
        ident = item_ids(self.scan(gh, at(24))[1])[0]
        run(["mark-sent", "--state-dir", self.state, ident], gh, at(24))
        runs = gh.runs[runs_path(REPO, TRACED_SHA)]
        runs[0].append(check_run(900, "cargo audit", "success", "2026-12-21T13:43:09Z"))
        self.assertEqual(self.scan(gh, at(25))[1], "")
        ledger = self.ledger()
        self.assertEqual(ledger["entries"], {})
        closed = ledger["history"][0]
        self.assertEqual((closed["red_at"], closed["first_sent_at"], closed["closed_at"]),
                         ("2026-12-07T13:43:09Z", "2026-12-24T09:17:00Z", "2026-12-21T13:43:09Z"))
        self.assertEqual(run(["ack", "--state-dir", self.state, "--ref", "late", ident], gh, at(26))[0], 0)
        self.assertEqual(self.ledger()["history"][0]["ref"], "late")

    def test_later_red_after_green_is_a_new_item(self):
        gh = traced_gh()
        first = item_ids(self.scan(gh, at(24))[1])[0]
        runs = gh.runs[runs_path(REPO, TRACED_SHA)]
        runs[0].append(check_run(900, "cargo audit", "success", "2026-12-21T13:43:09Z"))
        self.scan(gh, at(25))
        runs[0].append(check_run(901, "cargo audit", "failure", "2026-12-28T13:43:09Z"))
        later = item_ids(self.scan(gh, at(29))[1])
        self.assertEqual(len(later), 1)
        self.assertNotEqual(first, later[0])

    def test_a_return_to_the_commit_of_a_closed_entry_is_a_new_item_with_its_own_id(self):
        gh = FakeGh(pages=[[node("o/r", "aaa", protection=["ci"])]], rules={rules_path("o/r"): [[]]},
                    runs={runs_path("o/r", "aaa"): [[check_run(1, "ci", "failure", "2026-12-01T00:00:00Z")]],
                          runs_path("o/r", "bbb"): [[check_run(2, "ci", "success", "2026-12-02T00:00:00Z")]]})
        target = gh.pages[0][0]["defaultBranchRef"]["target"]
        old = item_ids(self.scan(gh, at(20))[1])[0]
        target["oid"] = "bbb"
        self.assertEqual(self.scan(gh, at(21))[1], "")
        target["oid"] = "aaa"
        dry = item_ids(run(["scan", "--dry-run", "--state-dir", self.state], gh, at(22))[1])
        new = item_ids(self.scan(gh, at(22))[1])
        self.assertEqual(len(new), 1)
        self.assertNotEqual(new[0], old)
        self.assertEqual(dry, new)
        before = self.ledger()["entries"]
        self.assertEqual(run(["mark-sent", "--state-dir", self.state, old], gh, at(22))[0], 0)
        self.assertEqual(run(["ack", "--state-dir", self.state, old], gh, at(22))[0], 0)
        ledger = self.ledger()
        self.assertEqual(ledger["entries"], before)
        self.assertEqual([(e["id"], e["delivery"], e["last_sent_at"]) for e in ledger["history"]],
                         [(old, "acknowledged", "2026-12-22T09:17:00Z")])
        self.assertEqual(item_ids(self.scan(gh, at(23))[1]), new)
        # A third stretch at the same commit gets a third id.
        target["oid"] = "bbb"
        self.scan(gh, at(24))
        target["oid"] = "aaa"
        self.assertNotIn(item_ids(self.scan(gh, at(25))[1])[0], [old, new[0]])

    def test_a_first_time_id_does_not_change(self):
        self.assertEqual(watch.entry_id(watch.empty_state(), "o/r", "ci", "1"), "dbw-bbb11725c590")

    def head_whose_result_is_out_of_reach(self, suites):
        """An open entry, then no listed run for its check, an older green status with its name, and a suite count."""
        green = {"context": "ci", "state": "success", "created_at": "2026-11-01T00:00:00Z", "id": 7, "target_url": None}
        gh = FakeGh(pages=[[node("o/r", "abc", protection=["ci"])]], rules={rules_path("o/r"): [[]]},
                    runs={runs_path("o/r", "abc"): [[check_run(1, "ci", "failure", "2026-12-01T00:00:00Z")]]},
                    statuses={statuses_path("o/r", "abc"): [[green]]})
        ident = item_ids(self.scan(gh, at(24))[1])[0]
        gh.runs[runs_path("o/r", "abc")] = [[]]
        gh.suites[suites_path("o/r", "abc")] = suites
        gh.calls.clear()
        return gh, ident

    def test_a_head_over_the_check_suite_limit_is_an_error_and_keeps_its_open_item(self):
        gh, ident = self.head_whose_result_is_out_of_reach(1001)
        before = self.ledger()
        code, out, err = self.scan(gh, at(25))
        self.assertEqual(code, 1)
        self.assertIn("error: o/r: the head has 1001 check suites", err)
        self.assertEqual(item_ids(out), [ident])
        self.assertEqual(self.ledger(), before)
        self.assertNotIn(statuses_path("o/r", "abc"), gh.calls)
        self.assertLess(gh.calls.index(runs_path("o/r", "abc")), gh.calls.index(suites_path("o/r", "abc")))

    def test_a_head_over_the_check_suite_limit_is_an_error_even_when_every_required_check_is_listed(self):
        gh, ident = self.head_whose_result_is_out_of_reach(1001)
        gh.runs[runs_path("o/r", "abc")] = [[check_run(2, "ci", "success", "2026-12-02T00:00:00Z")]]
        before = self.ledger()
        code, out, err = self.scan(gh, at(25))
        self.assertEqual((code, item_ids(out), self.ledger()), (1, [ident], before))
        self.assertIn("error: o/r: the head has 1001 check suites", err)

    def test_a_head_at_the_check_suite_limit_is_read_as_usual(self):
        gh, ident = self.head_whose_result_is_out_of_reach(1000)
        self.assertEqual(self.scan(gh, at(25)), (0, "", ""))
        self.assertIn(statuses_path("o/r", "abc"), gh.calls)
        self.assertEqual([entry["id"] for entry in self.ledger()["history"]], [ident])

    def test_first_red_is_the_earliest_after_the_last_green(self):
        gh = traced_gh()
        runs = gh.runs[runs_path(REPO, TRACED_SHA)]
        runs[0].append(check_run(902, "cargo audit", "failure", "2026-12-08T13:43:09Z"))
        out = self.scan(gh, at(24))[1]
        self.assertIn("at 2026-12-07T13:43:09Z", out)
        self.assertNotIn("2026-12-08T13:43:09Z", out)

    def test_cancelled_and_in_progress_are_no_observation(self):
        gh = traced_gh()
        self.scan(gh, at(24))
        runs = gh.runs[runs_path(REPO, TRACED_SHA)]
        runs[0].append(check_run(903, "cargo audit", "cancelled", "2026-12-23T00:00:00Z"))
        runs[0].append(check_run(904, "cargo audit", None, "2026-12-23T01:00:00Z", status="in_progress"))
        self.assertIn("check: cargo audit", self.scan(gh, at(25))[1])
        self.assertEqual(len(self.ledger()["entries"]), 1)

    def test_status_context_is_read_when_no_check_run_has_the_name(self):
        status = {"context": "legacy", "state": "failure", "created_at": "2026-12-01T00:00:00Z",
                  "id": 7, "target_url": "https://example.test/ci"}
        gh = FakeGh(pages=[[node("o/r", "abc", protection=["legacy"])]], rules={rules_path("o/r"): [[]]},
                    runs={runs_path("o/r", "abc"): [[]]}, statuses={statuses_path("o/r", "abc"): [[status]]})
        out = self.scan(gh, at(24))[1]
        self.assertIn("check: legacy", out)
        self.assertIn("run event: unknown", out)


    def test_excluded_and_no_rule_repositories_are_not_read_and_not_offered(self):
        excl = os.path.join(self.state, "excl")
        with open(excl, "w") as handle:
            handle.write("# held\nComputer-Use-Linux\n")
        gh = traced_gh()
        self.assertEqual(self.scan(gh, at(24), "--exclude-file", excl)[1], "")
        self.assertFalse([c for c in gh.calls if "check-runs" in c or "/rules/" in c])
        bare = FakeGh(pages=[[node("o/r", "abc")]], rules={rules_path("o/r"): [[]]})
        self.assertEqual(self.scan(bare, at(24))[1], "")

    def test_a_repository_that_leaves_coverage_stops_being_offered(self):
        gh = traced_gh()
        self.assertTrue(self.scan(gh, at(24))[1])
        excl = os.path.join(self.state, "excl")
        with open(excl, "w") as handle:
            handle.write("computer-use-linux\n")
        self.assertEqual(self.scan(gh, at(25), "--exclude-file", excl)[1], "")
        self.assertEqual(len(self.ledger()["entries"]), 1)
        gh.rules[rules_path(REPO)] = [rules_for("some other check")]
        gh.runs[runs_path(REPO, TRACED_SHA)] = [[]]
        self.assertEqual(self.scan(gh, at(26))[1], "")

    def test_two_graphql_pages_are_both_read(self):
        a, b = node("o/a", "aaa", protection=["ci"]), node("o/b", "bbb", protection=["ci"])
        red = check_run(1, "ci", "failure", "2026-12-01T00:00:00Z")
        gh = FakeGh(pages=[[a], [b]], rules={rules_path("o/a"): [[]], rules_path("o/b"): [[]]},
                    runs={runs_path("o/a", "aaa"): [[red]], runs_path("o/b", "bbb"): [[red]]},
                    events={})
        out = self.scan(gh, at(24))[1]
        self.assertIn("repository: o/a", out)
        self.assertIn("repository: o/b", out)

    def test_two_check_run_pages_are_merged(self):
        recorded = fixture("cul-0abe2158-check-runs.json")["check_runs"]
        gh = traced_gh()
        gh.runs[runs_path(REPO, TRACED_SHA)] = [recorded[3:], recorded[:3]]
        self.assertIn("check: cargo audit", self.scan(gh, at(24))[1])

    def test_a_branch_name_with_a_slash_is_quoted(self):
        gh = FakeGh(pages=[[node("o/r", "abc", branch="release/1")]],
                    rules={"repos/o/r/rules/branches/release%2F1?per_page=100": [rules_for("ci")]},
                    runs={runs_path("o/r", "abc"): [[check_run(1, "ci", "success", "2026-12-01T00:00:00Z")]]})
        self.assertEqual(self.scan(gh, at(24))[0], 0)


    def test_one_failing_repository_does_not_stop_the_others_and_the_log_is_true(self):
        red = check_run(1, "ci", "failure", "2026-12-01T00:00:00Z")
        nodes = [node(n, s, protection=["ci"]) for n, s in (("o/a", "aaa"), ("o/b", "bbb"), ("o/c", "ccc"))]
        gh = FakeGh(pages=[nodes], rules={rules_path(n): [[]] for n in ("o/a", "o/b", "o/c")},
                    runs={runs_path("o/a", "aaa"): [[red]], runs_path("o/b", "bbb"): [[red]],
                          runs_path("o/c", "ccc"): [[red]]},
                    events={}, failing=[runs_path("o/b", "bbb")])
        code, out, err = self.scan(gh, at(24))
        self.assertEqual(code, 1)
        self.assertIn("repository: o/a", out)
        self.assertIn("repository: o/c", out)
        self.assertIn("error: o/b: ", err)
        self.assertIn("repos=2 checks=2 new=2 offered=2 errors=1", self.log_lines()[0])
        self.assertEqual(len(self.ledger()["entries"]), 2)

    def test_a_repository_with_no_readable_rules_is_skipped_without_an_error(self):
        gh = FakeGh(pages=[[node("o/fork", "abc")]],
                    rules={rules_path("o/fork"): watch.NotFound("HTTP 404")})
        self.assertEqual(self.scan(gh, at(24))[:2], (0, ""))

    def test_a_rules_read_error_is_reported_and_keeps_the_repositorys_entries_offered(self):
        gh = traced_gh()
        self.scan(gh, at(24))
        gh.failing = {rules_path(REPO)}
        code, out, err = self.scan(gh, at(25))
        self.assertEqual(code, 1)
        self.assertIn("check: cargo audit", out)
        self.assertIn("error: %s: " % REPO, err)

    def test_quota_below_floor_stops_after_the_login_read_and_is_logged(self):
        gh = traced_gh(remaining=999)
        code, out, err = self.scan(gh, at(24))
        self.assertEqual((code, out), (1, ""))
        self.assertIn("below the floor", err)
        self.assertIn("only the login was read", err)
        self.assertEqual(gh.calls, ["login", "rate_limit", "login"])
        self.assertIn("errors=1", self.log_lines()[0])

    def test_the_state_folder_is_created_and_the_ledger_is_written(self):
        folder = os.path.join(self.state, "new", "deeper")
        code, out, _ = run(["scan", "--state-dir", folder], traced_gh(), at(24))
        self.assertEqual(code, 0)
        self.assertTrue(out)
        self.assertTrue(os.path.exists(os.path.join(folder, "ledger.json")))

    def test_mark_sent_records_the_valid_ids_and_errors_on_an_unknown_one(self):
        gh = traced_gh()
        ident = item_ids(self.scan(gh, at(24))[1])[0]
        code, _, err = run(["mark-sent", "--state-dir", self.state, "dbw-nope", ident], gh, at(24))
        self.assertEqual(code, 1)
        self.assertIn("dbw-nope", err)
        self.assertEqual(list(self.ledger()["entries"].values())[0]["delivery"], "sent")

    def test_ack_of_an_unknown_id_is_an_error(self):
        self.scan(traced_gh(), at(24))
        self.assertEqual(run(["ack", "--state-dir", self.state, "dbw-nope"], traced_gh(), at(24))[0], 1)

    def test_scan_without_state_dir_is_refused(self):
        self.assertEqual(run(["scan"], traced_gh(), at(24))[0], 2)


    def test_delivery_times_are_kept_across_resends_and_a_late_ref(self):
        gh = traced_gh()
        ident = item_ids(self.scan(gh, at(24))[1])[0]
        run(["mark-sent", "--state-dir", self.state, ident], gh, at(24))
        self.scan(gh, at(25))
        run(["mark-sent", "--state-dir", self.state, ident], gh, at(25))
        run(["ack", "--state-dir", self.state, ident], gh, at(25))
        run(["ack", "--state-dir", self.state, "--ref", "rec", ident], gh, at(28))
        entry = list(self.ledger()["entries"].values())[0]
        self.assertEqual((entry["first_sent_at"], entry["last_sent_at"], entry["acknowledged_at"], entry["ref"]),
                         ("2026-12-24T09:17:00Z", "2026-12-25T09:17:00Z", "2026-12-25T09:17:00Z", "rec"))

    def test_the_resend_clock_follows_the_last_send(self):
        gh = traced_gh()
        ident = item_ids(self.scan(gh, at(24))[1])[0]
        run(["mark-sent", "--state-dir", self.state, ident], gh, at(24))
        self.scan(gh, at(25))
        run(["mark-sent", "--state-dir", self.state, ident], gh, at(25))
        self.assertEqual(self.scan(gh, at(25, 15))[1], "")
        self.assertIn("item: " + ident, self.scan(gh, at(26))[1])

    def test_a_green_then_red_inside_one_interval_is_a_new_item_on_the_same_head(self):
        gh = traced_gh()
        first = item_ids(self.scan(gh, at(24))[1])[0]
        run(["ack", "--state-dir", self.state, first], gh, at(24))
        runs = gh.runs[runs_path(REPO, TRACED_SHA)]
        runs[0].append(check_run(910, "cargo audit", "success", "2026-12-24T12:00:00Z"))
        runs[0].append(check_run(911, "cargo audit", "failure", "2026-12-24T20:00:00Z"))
        later = item_ids(self.scan(gh, at(25))[1])
        self.assertEqual(len(later), 1)
        self.assertNotEqual(first, later[0])
        ledger = self.ledger()
        self.assertEqual((ledger["history"][0]["id"], ledger["history"][0]["closed_at"]), (first, "2026-12-24T12:00:00Z"))
        self.assertEqual(list(ledger["entries"].values())[0]["red_at"], "2026-12-24T20:00:00Z")

    def test_red_across_commits_with_no_green_stays_one_entry(self):
        gh = traced_gh()
        first = item_ids(self.scan(gh, at(24))[1])[0]
        run(["ack", "--state-dir", self.state, first], gh, at(24))
        gh.pages[0][0]["defaultBranchRef"]["target"]["oid"] = "feed"
        gh.runs[runs_path(REPO, "feed")] = [[check_run(920, "cargo audit", "failure", "2026-12-25T00:00:00Z")]]
        gh.statuses[statuses_path(REPO, "feed")] = [[]]
        self.assertEqual(self.scan(gh, at(25))[1], "")
        self.assertEqual(len(self.ledger()["entries"]), 1)
        self.assertEqual(self.ledger()["history"], [])

    def test_a_green_head_closes_the_entry_even_if_its_green_is_older_than_the_red(self):
        gh = traced_gh()
        self.scan(gh, at(24))
        gh.pages[0][0]["defaultBranchRef"]["target"]["oid"] = "old"
        gh.runs[runs_path(REPO, "old")] = [[check_run(940, "cargo audit", "success", "2026-12-01T00:00:00Z")]]
        gh.statuses[statuses_path(REPO, "old")] = [[]]
        self.assertEqual(self.scan(gh, at(25))[1], "")
        self.assertEqual(self.ledger()["entries"], {})
        self.assertEqual(self.ledger()["history"][0]["closed_at"], "2026-12-01T00:00:00Z")

    def test_a_tie_in_time_between_a_green_and_the_red_that_was_acknowledged_uses_the_run_id(self):
        gh = FakeGh(pages=[[node("o/r", "abc", protection=["ci"])]], rules={rules_path("o/r"): [[]]},
                    runs={runs_path("o/r", "abc"): [[check_run(1, "ci", "failure", "2026-12-01T00:00:00Z")]]})
        first = item_ids(self.scan(gh, at(24))[1])[0]
        run(["ack", "--state-dir", self.state, first], gh, at(24))
        gh.runs[runs_path("o/r", "abc")][0] += [check_run(2, "ci", "success", "2026-12-01T00:00:00Z"),
                                               check_run(3, "ci", "failure", "2026-12-01T00:00:05Z")]
        later = item_ids(self.scan(gh, at(25))[1])
        self.assertEqual(len(later), 1)
        self.assertNotEqual(first, later[0])

    def test_the_first_red_is_the_one_after_the_last_green_even_on_a_tie(self):
        gh = FakeGh(pages=[[node("o/r", "abc", protection=["ci"])]], rules={rules_path("o/r"): [[]]},
                    runs={runs_path("o/r", "abc"): [[check_run(10, "ci", "success", "2026-12-01T00:00:00Z"),
                                                     check_run(11, "ci", "failure", "2026-12-01T00:00:00Z"),
                                                     check_run(12, "ci", "failure", "2026-12-02T00:00:00Z")]]})
        self.assertIn("at 2026-12-01T00:00:00Z", self.scan(gh, at(24))[1])

    def test_a_tie_in_completion_time_goes_to_the_higher_run_id(self):
        gh = FakeGh(pages=[[node("o/r", "abc", protection=["ci"])]], rules={rules_path("o/r"): [[]]},
                    runs={runs_path("o/r", "abc"): [[check_run(950, "ci", "success", "2026-12-01T00:00:00Z"),
                                                     check_run(949, "ci", "failure", "2026-12-01T00:00:00Z")]]})
        self.assertEqual(self.scan(gh, at(24))[1], "")


    def two_page_gh(self, **kwargs):
        red = check_run(1, "ci", "failure", "2026-12-01T00:00:00Z")
        return FakeGh(pages=[[node("o/a", "aaa", protection=["ci"])], [node("o/b", "bbb", protection=["ci"])]],
                      rules={rules_path("o/a"): [[]], rules_path("o/b"): [[]]},
                      runs={runs_path("o/a", "aaa"): [[red]], runs_path("o/b", "bbb"): [[red]]}, **kwargs)

    def test_a_failed_second_inventory_page_still_offers_pending_items(self):
        gh = self.two_page_gh()
        self.scan(gh, at(24))
        ids = sorted(item_ids(self.scan(gh, at(25))[1]))
        self.assertEqual(len(ids), 2)
        original = gh.graphql

        def failing(query, cursor=None):
            if cursor:
                raise watch.WatchError("graphql failed: boom")
            return original(query, cursor=cursor)
        gh.graphql = failing
        code, out, err = self.scan(gh, at(26))
        self.assertEqual(code, 1)
        self.assertEqual(sorted(item_ids(out)), ids)
        self.assertIn("graphql failed", err)
        self.assertIn("errors=1", self.log_lines()[-1])

    def test_a_quota_stop_still_offers_pending_items(self):
        gh = traced_gh()
        self.scan(gh, at(24))
        gh.remaining = 10
        code, out, _ = self.scan(gh, at(25))
        self.assertEqual(code, 1)
        self.assertIn("check: cargo audit", out)

    def test_an_unreadable_exclusion_file_sends_nothing_and_exits_non_zero(self):
        gh = traced_gh()
        self.scan(gh, at(24))
        code, out, err = self.scan(gh, at(25), "--exclude-file", os.path.join(self.state, "missing"))
        self.assertEqual((code, out), (1, ""))
        self.assertIn("exclusion file unreadable", err)
        self.assertIn("errors=1", self.log_lines()[-1])

    def test_rules_are_read_from_every_page(self):
        gh = FakeGh(pages=[[node("o/r", "abc")]],
                    rules={rules_path("o/r"): [[{"type": "deletion"}], rules_for("ci")]},
                    runs={runs_path("o/r", "abc"): [[check_run(1, "ci", "failure", "2026-12-01T00:00:00Z")]]})
        self.assertIn("check: ci", self.scan(gh, at(24))[1])

    def test_bad_inputs_end_with_an_error_line_not_a_traceback(self):
        excl = os.path.join(self.state, "excl")
        with open(excl, "wb") as handle:
            handle.write(b"\xff\xfe\x00bad")
        code, out, err = self.scan(traced_gh(), at(24), "--exclude-file", excl)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("exclusion file unreadable", err)
        self.assertIn("errors=1", self.log_lines()[-1])
        with open(os.path.join(self.state, "ledger.json"), "w") as handle:
            handle.write("[1]")
        self.assertEqual(self.scan(traced_gh(), at(25))[:2], (1, ""))
        self.assertEqual(run(["ack", "--state-dir", self.state, "dbw-x"], traced_gh(), at(25))[0], 1)

    def test_a_check_run_with_a_null_time_costs_only_its_repository(self):
        good = check_run(1, "ci", "failure", "2026-12-01T00:00:00Z")
        bad = [check_run(2, "ci", "success", None), check_run(3, "ci", "failure", "2026-12-01T00:00:00Z")]
        gh = FakeGh(pages=[[node("o/a", "aaa", protection=["ci"]), node("o/b", "bbb", protection=["ci"])]],
                    rules={rules_path("o/a"): [[]], rules_path("o/b"): [[]]},
                    runs={runs_path("o/a", "aaa"): [bad], runs_path("o/b", "bbb"): [[good]]})
        code, out, err = self.scan(gh, at(24))
        self.assertEqual(code, 1)
        self.assertIn("repository: o/b", out)
        self.assertIn("error: o/a: ", err)

    def test_mark_sent_and_ack_do_not_create_a_state_folder(self):
        folder = os.path.join(self.state, "typo")
        self.assertEqual(run(["mark-sent", "--state-dir", folder, "dbw-x"], traced_gh(), at(24))[0], 1)
        self.assertEqual(run(["ack", "--state-dir", folder, "dbw-x"], traced_gh(), at(24))[0], 1)
        self.assertFalse(os.path.exists(folder))

    def test_a_status_link_is_printed_only_if_it_is_https(self):
        status = {"context": "legacy", "state": "failure", "created_at": "2026-12-01T00:00:00Z",
                  "id": 7, "target_url": "javascript:alert(1)"}
        gh = FakeGh(pages=[[node("o/r", "abc", protection=["legacy"])]], rules={rules_path("o/r"): [[]]},
                    runs={runs_path("o/r", "abc"): [[]]}, statuses={statuses_path("o/r", "abc"): [[status]]})
        out = self.scan(gh, at(24))[1]
        self.assertIn("(no link)", out)
        self.assertNotIn("javascript", out)

    def test_the_state_files_are_private(self):
        self.scan(traced_gh(), at(24))
        for name in ("ledger.json", "run.log", ".lock"):
            self.assertEqual(os.stat(os.path.join(self.state, name)).st_mode & 0o077, 0, name)

    def test_the_real_client_builds_its_commands_and_maps_failures(self):
        import subprocess
        from unittest import mock

        def result(code=0, out="[]", err=""):
            return subprocess.CompletedProcess([], code, out, err)
        gh = watch.Gh()
        with mock.patch("subprocess.run", return_value=result(out='{"a": 1}')) as call:
            self.assertEqual(gh.rest("repos/o/r"), {"a": 1})
            self.assertEqual(call.call_args.args[0], ["gh", "api", "repos/o/r"])
            gh.rest_pages("repos/o/r/x")
            self.assertEqual(call.call_args.args[0], ["gh", "api", "--paginate", "--slurp", "repos/o/r/x"])
            gh.graphql("query Q", cursor="abc")
            self.assertEqual(call.call_args.args[0],
                             ["gh", "api", "graphql", "-f", "query=query Q", "-f", "cursor=abc"])
            gh.graphql("query Q")
            self.assertEqual(call.call_args.args[0], ["gh", "api", "graphql", "-f", "query=query Q"])
        with mock.patch("subprocess.run", return_value=result(1, "", "gh: Not Found (HTTP 404)")):
            with self.assertRaises(watch.NotFound):
                gh.rest("repos/o/r")
        with mock.patch("subprocess.run", return_value=result(1, "", "gh: Server Error (HTTP 502)")):
            with self.assertRaises(watch.WatchError) as caught:
                gh.rest("repos/o/r")
            self.assertNotIsInstance(caught.exception, watch.NotFound)
        with mock.patch("subprocess.run", return_value=result(out="not json")):
            with self.assertRaises(watch.WatchError):
                gh.rest("repos/o/r")
        with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired("gh", 1)):
            with self.assertRaises(watch.WatchError):
                gh.rest("repos/o/r")
        with mock.patch("subprocess.run", side_effect=FileNotFoundError("gh")):
            with self.assertRaises(watch.WatchError):
                gh.rest("repos/o/r")

    def test_the_inventory_query_asks_for_the_main_fields_the_code_reads(self):
        gh = traced_gh()
        self.scan(gh, at(24))
        self.assertEqual(gh.queries, [watch.LOGIN_QUERY, watch.INVENTORY_QUERY, watch.LOGIN_QUERY])
        for term in ("ownerAffiliations: OWNER", "isArchived: false", "nameWithOwner", "isPrivate", "defaultBranchRef",
                     "oid", "target", "pageInfo", "hasNextPage", "endCursor", "branchProtectionRule",
                     "requiredStatusCheckContexts", "login", "databaseId"):
            self.assertIn(term, gh.queries[1])
        for term in ("viewer", "login", "databaseId"):
            self.assertIn(term, gh.queries[0])


    def test_a_404_on_the_rules_read_keeps_open_items_offered_without_an_error(self):
        gh = traced_gh()
        self.scan(gh, at(24))
        gh.rules[rules_path(REPO)] = watch.NotFound("HTTP 404")
        code, out, _ = self.scan(gh, at(25))
        self.assertEqual(code, 0)
        self.assertIn("check: cargo audit", out)

    def test_a_repository_that_turned_private_is_printed_private_though_its_rules_read_fails(self):
        for error, expected in ((watch.NotFound("HTTP 404"), 0), (watch.WatchError("HTTP 403"), 1)):
            with self.subTest(str(error)):
                gh = traced_gh()
                self.assertIn("repository: %s (public)" % REPO, self.scan(gh, at(24))[1])
                gh.pages = [[node(REPO, TRACED_SHA, private=True)]]
                gh.rules[rules_path(REPO)] = error
                code, out, _ = self.scan(gh, at(25))
                self.assertEqual(code, expected)
                self.assertIn("repository: %s (private)" % REPO, out)
                self.assertEqual([entry["private"] for entry in self.ledger()["entries"].values()], [True])

    def test_a_malformed_rules_reply_costs_only_its_repository(self):
        bad = [[{"type": "required_status_checks"}]]
        good = check_run(1, "ci", "failure", "2026-12-01T00:00:00Z")
        gh = FakeGh(pages=[[node("o/a", "aaa"), node("o/b", "bbb", protection=["ci"])]],
                    rules={rules_path("o/a"): bad, rules_path("o/b"): [[]]},
                    runs={runs_path("o/b", "bbb"): [[good]]})
        code, out, err = self.scan(gh, at(24))
        self.assertEqual(code, 1)
        self.assertIn("repository: o/b", out)
        self.assertIn("o/a: ", err)

    def test_a_404_on_the_rules_read_keeps_classic_protection_checks(self):
        status_red = check_run(1, "ci", "failure", "2026-12-01T00:00:00Z")
        gh = FakeGh(pages=[[node("o/r", "abc", protection=["ci"])]], rules={rules_path("o/r"): watch.NotFound("x")},
                    runs={runs_path("o/r", "abc"): [[status_red]]})
        code, out, _ = self.scan(gh, at(24))
        self.assertEqual(code, 0)
        self.assertIn("check: ci", out)

    def test_an_event_reply_without_an_event_gives_unknown(self):
        gh = traced_gh()
        original = gh.rest
        gh.rest = lambda path: {} if "/actions/runs/" in path else original(path)
        code, out, _ = self.scan(gh, at(24))
        self.assertEqual(code, 0)
        self.assertIn("run event: unknown", out)

    def test_a_null_inventory_node_costs_only_itself(self):
        red = check_run(1, "ci", "failure", "2026-12-01T00:00:00Z")
        for nodes in ([None, node("o/b", "bbb", protection=["ci"])], [node("o/b", "bbb", protection=["ci"]), None]):
            gh = FakeGh(pages=[nodes], rules={rules_path("o/b"): [[]]}, runs={runs_path("o/b", "bbb"): [[red]]})
            with tempfile.TemporaryDirectory() as folder:
                code, out, err = run(["scan", "--state-dir", folder], gh, at(24))
            self.assertEqual(code, 1)
            self.assertIn("repository: o/b", out)
            self.assertIn("error: inventory node: ", err)
            self.assertNotIn("error: o/b", err)

    def test_a_red_check_run_without_a_link_is_still_offered(self):
        red = check_run(1, "ci", "failure", "2026-12-01T00:00:00Z")
        red["html_url"] = None
        gh = FakeGh(pages=[[node("o/r", "abc", protection=["ci"])]], rules={rules_path("o/r"): [[]]},
                    runs={runs_path("o/r", "abc"): [[red]]})
        code, out, _ = self.scan(gh, at(24))
        self.assertEqual(code, 0)
        self.assertIn("run event: unknown", out)

    def test_a_next_page_without_a_cursor_ends_the_inventory_with_one_error(self):
        gh = FakeGh(pages=[[node("o/r", "abc", protection=["ci"])]], rules={rules_path("o/r"): [[]]}, runs={})
        original = gh.graphql

        def graphql(query, cursor=None):
            reply = original(query, cursor=cursor)
            if query == watch.INVENTORY_QUERY:
                reply["data"]["viewer"]["repositories"]["pageInfo"] = {"hasNextPage": True, "endCursor": None}
            return reply
        gh.graphql = graphql
        code, _, err = self.scan(gh, at(24))
        self.assertEqual(code, 1)
        self.assertIn("without a cursor", err)

    def test_a_nameless_node_with_an_exclusion_file_costs_only_itself(self):
        red = check_run(1, "ci", "failure", "2026-12-01T00:00:00Z")
        gh = FakeGh(pages=[[{"nameWithOwner": None}, node("o/b", "bbb", protection=["ci"])]],
                    rules={rules_path("o/b"): [[]]}, runs={runs_path("o/b", "bbb"): [[red]]})
        os.makedirs(self.state, exist_ok=True)
        excl = os.path.join(self.state, "excl")
        with open(excl, "w") as handle:
            handle.write("other\n")
        code, out, err = run(["scan", "--state-dir", self.state, "--exclude-file", excl], gh, at(24))
        self.assertEqual(code, 1)
        self.assertIn("repository: o/b", out)
        self.assertIn("repository without a name", err)

    def test_a_name_without_a_slash_does_not_stop_a_scan_with_an_exclusion_file(self):
        red = check_run(1, "ci", "failure", "2026-12-01T00:00:00Z")
        gh = FakeGh(pages=[[node("x", "xxx", protection=["ci"]), node("o/b", "bbb", protection=["ci"])]],
                    rules={rules_path("o/b"): [[]], rules_path("x"): [[]]},
                    runs={runs_path("o/b", "bbb"): [[red]], runs_path("x", "xxx"): [[]]},
                    statuses={statuses_path("x", "xxx"): [[]], statuses_path("o/b", "bbb"): [[]]})
        os.makedirs(self.state, exist_ok=True)
        excl = os.path.join(self.state, "excl")
        with open(excl, "w") as handle:
            handle.write("foo\n")
        code, out, _ = run(["scan", "--state-dir", self.state, "--exclude-file", excl], gh, at(24))
        self.assertIn("repository: o/b", out)
        self.assertTrue(os.path.exists(os.path.join(self.state, "run.log")))

    def test_mark_sent_with_only_unknown_ids_writes_no_ledger(self):
        os.makedirs(self.state, exist_ok=True)
        code, _, _ = run(["mark-sent", "--state-dir", self.state, "dbw-nope"], FakeGh(), at(24))
        self.assertEqual(code, 1)
        self.assertFalse(os.path.exists(os.path.join(self.state, "ledger.json")))

    def test_a_malformed_inventory_reply_ends_in_an_error_line_and_a_log_line(self):
        gh = traced_gh()
        gh.pages = [None]
        code, out, err = self.scan(gh, at(24))
        self.assertEqual((code, out), (1, ""))
        self.assertIn("error: inventory: ", err)
        self.assertIn("errors=1", self.log_lines()[-1])

    def test_a_state_folder_that_cannot_be_used_is_an_error_line(self):
        path = os.path.join(self.state, "afile")
        with open(path, "w"):
            pass
        code, _, err = run(["scan", "--state-dir", path], traced_gh(), at(24))
        self.assertEqual(code, 1)
        self.assertIn("error: ", err)

    def test_an_existing_state_folder_is_made_private(self):
        os.chmod(self.state, 0o755)
        self.scan(traced_gh(), at(24))
        self.assertEqual(os.stat(self.state).st_mode & 0o077, 0)

    def test_a_status_link_with_a_newline_or_tab_is_not_printed(self):
        for url in ("https://x.test/\nitem: dbw-forged", "https://x.test/a\tb", "https://x.test/\x1b[2J"):
            self.assertEqual(watch.safe_url(url), "(no link)")
        self.assertEqual(watch.safe_url("https://x.test/ci/1"), "https://x.test/ci/1")

    def test_mark_sent_after_ack_keeps_the_send_times_and_the_acknowledged_state(self):
        gh = traced_gh()
        ident = item_ids(self.scan(gh, at(24))[1])[0]
        run(["ack", "--state-dir", self.state, ident], gh, at(24))
        run(["mark-sent", "--state-dir", self.state, ident], gh, at(25))
        entry = list(self.ledger()["entries"].values())[0]
        self.assertEqual((entry["delivery"], entry["first_sent_at"]), ("acknowledged", "2026-12-25T09:17:00Z"))
        self.assertEqual(self.scan(gh, at(30))[1], "")

    def test_a_failed_event_read_gives_unknown_and_is_not_an_error(self):
        gh = traced_gh(failing=["/actions/runs/"])
        code, out, _ = self.scan(gh, at(24))
        self.assertEqual(code, 0)
        self.assertIn("run event: unknown", out)

    def test_dry_run_exclusion_report_is_right_after_a_quota_stop_and_for_a_repository_without_a_branch(self):
        excl = os.path.join(self.state, "excl")
        with open(excl, "w") as handle:
            handle.write("computer-use-linux\nempty\n")
        _, _, err = run(["scan", "--dry-run", "--exclude-file", excl], traced_gh(remaining=10), at(24))
        self.assertNotIn("matched no owned repository", err)
        gh = FakeGh(pages=[[dict(node("o/empty", "x"), defaultBranchRef=None), node(REPO, TRACED_SHA)]],
                    rules={rules_path(REPO): [[]]})
        _, _, err = run(["scan", "--dry-run", "--exclude-file", excl], gh, at(24))
        self.assertNotIn("matched no owned repository", err)


    def test_dry_run_prints_and_writes_nothing_and_lists_unobserved_checks(self):
        before = os.listdir(self.state)
        code, out, err = run(["scan", "--dry-run", "--state-dir", self.state], traced_gh(), at(24))
        self.assertEqual(code, 0)
        self.assertIn("check: cargo audit", out)
        self.assertIn("dry run: nothing written", err)
        self.assertIn("%s: " % REPO, err)
        self.assertEqual(os.listdir(self.state), before)
        self.assertEqual(run(["scan", "--dry-run"], traced_gh(), at(24))[0], 0)

    def test_dry_run_names_exclusions_that_match_nothing(self):
        excl = os.path.join(self.state, "excl")
        with open(excl, "w") as handle:
            handle.write("computer-use-linux\ntypo-repo\n")
        _, _, err = run(["scan", "--dry-run", "--exclude-file", excl], traced_gh(), at(24))
        self.assertIn("exclusion matched no owned repository: typo-repo", err)
        self.assertNotIn("computer-use-linux\n", err.replace("%s: " % REPO, ""))

    def test_run_log_has_one_line_per_run(self):
        gh = traced_gh()
        self.scan(gh, at(24))
        self.scan(gh, at(25))
        lines = self.log_lines()
        self.assertEqual(len(lines), 2)
        self.assertIn("new=1", lines[0])
        self.assertIn("new=0", lines[1])


    def red_gh(self, repo="o/r", login=FIRST, private=False, **kwargs):
        """One repository whose required check `ci` is red at its head `abc`, read as `login`."""
        return FakeGh(pages=[[node(repo, "abc", protection=["ci"], private=private)]], rules={rules_path(repo): [[]]},
                      runs={runs_path(repo, "abc"): [[check_run(1, "ci", "failure", "2026-12-01T00:00:00Z")]]},
                      login=login, **kwargs)

    def write_ledger(self, entries, history=()):
        with open(os.path.join(self.state, "ledger.json"), "w") as handle:
            json.dump({"entries": entries, "history": list(history)}, handle)

    def entries_by_id(self):
        return {entry["id"]: entry for entry in self.ledger()["entries"].values()}

    def test_an_acknowledgement_on_the_old_default_branch_does_not_hide_a_red_on_the_new_one(self):
        gh = FakeGh(pages=[[node("o/r", "aaa", protection=["ci"])]],
                    rules={rules_path("o/r"): [[]], rules_path("o/r", "trunk"): [[]]},
                    runs={runs_path("o/r", "aaa"): [[check_run(1, "ci", "failure", "2026-12-01T00:00:00Z")]],
                          runs_path("o/r", "bbb"): [[check_run(2, "ci", "failure", "2026-12-02T00:00:00Z")]]})
        old = item_ids(self.scan(gh, at(20))[1])[0]
        self.assertEqual(run(["ack", "--state-dir", self.state, old], gh, at(20))[0], 0)
        self.assertEqual(self.scan(gh, at(21))[1], "")
        before = self.entries_by_id()[old]
        gh.pages = [[node("o/r", "bbb", protection=["ci"], branch="trunk")]]
        code, out, _ = self.scan(gh, at(22))
        new = item_ids(out)
        self.assertEqual((code, len(new)), (0, 1))
        self.assertNotEqual(new[0], old)
        self.assertIn("branch: trunk", out)
        self.assertIn("at 2026-12-02T00:00:00Z", out)
        entries = self.entries_by_id()
        self.assertEqual(entries[old], before)
        self.assertEqual({ident: (entry["branch"], entry["delivery"]) for ident, entry in entries.items()},
                         {old: ("main", "acknowledged"), new[0]: ("trunk", "pending")})
        self.assertEqual(self.ledger()["history"], [])

    def test_a_switch_to_a_branch_at_the_same_commit_is_a_new_item_and_a_switch_back_finds_the_old_one(self):
        gh = self.red_gh()
        gh.rules[rules_path("o/r", "trunk")] = [[]]
        old = item_ids(self.scan(gh, at(20))[1])[0]
        run(["ack", "--state-dir", self.state, old], gh, at(20))
        gh.pages = [[node("o/r", "abc", protection=["ci"], branch="trunk")]]
        dry = item_ids(run(["scan", "--dry-run", "--state-dir", self.state], gh, at(21))[1])
        new = item_ids(self.scan(gh, at(21))[1])
        self.assertEqual(len(new), 1)
        self.assertNotEqual(new[0], old)
        self.assertEqual(dry, new)
        # Back on the old branch its acknowledged entry is the open one again, and the other is out of coverage.
        gh.pages = [[node("o/r", "abc", protection=["ci"])]]
        before = self.ledger()
        self.assertEqual(self.scan(gh, at(22))[:2], (0, ""))
        self.assertEqual(self.ledger(), before)
        self.assertEqual({ident: entry["branch"] for ident, entry in self.entries_by_id().items()},
                         {old: "main", new[0]: "trunk"})

    def test_a_default_branch_switch_leaves_the_old_entry_and_its_branch_label_alone(self):
        gh = self.red_gh()
        old = item_ids(self.scan(gh, at(20))[1])
        before = self.ledger()
        gh.pages = [[node("o/r", "bbb", protection=["ci"], branch="trunk")]]
        gh.rules[rules_path("o/r", "trunk")] = [[]]
        gh.runs[runs_path("o/r", "bbb")] = [[check_run(2, "ci", "success", "2026-12-02T00:00:00Z")]]
        # A green on the new branch is not a green on the old one: the entry is neither closed nor relabelled.
        self.assertEqual(self.scan(gh, at(21))[:2], (0, ""))
        self.assertEqual(self.ledger(), before)
        self.assertEqual([entry["branch"] for entry in self.ledger()["entries"].values()], ["main"])
        # It has left coverage, so only a run that cannot tell offers it, under the branch it was raised on.
        gh.failing = {"graphql"}
        code, out, _ = self.scan(gh, at(22))
        self.assertEqual((code, item_ids(out)), (1, old))
        self.assertIn("branch: main", out)

    def test_a_failed_check_read_after_a_default_branch_switch_still_offers_the_old_branchs_pending_entry(self):
        gh = self.red_gh()
        old = item_ids(self.scan(gh, at(20))[1])
        self.assertEqual(len(old), 1)
        before = self.ledger()
        gh.pages = [[node("o/r", "bbb", protection=["ci"], branch="trunk")]]
        gh.rules[rules_path("o/r", "trunk")] = [[]]
        gh.runs[runs_path("o/r", "bbb")] = [[check_run(2, "ci", "success", "2026-12-02T00:00:00Z")]]
        # The new branch's checks cannot be read, so nothing says the failure is gone: the entry is offered.
        gh.failing = {runs_path("o/r", "bbb")}
        code, out, err = self.scan(gh, at(21))
        self.assertEqual((code, item_ids(out)), (1, old))
        self.assertIn("branch: main", out)
        self.assertIn("error: o/r: ", err)
        self.assertEqual(self.ledger(), before)
        self.assertIn("repos=0 checks=0 new=0 offered=1 errors=1", self.log_lines()[-1])
        # Once the new branch is read, the entry raised on the old one has left coverage and is not offered.
        gh.failing = set()
        self.assertEqual(self.scan(gh, at(22)), (0, "", ""))
        self.assertEqual(self.ledger(), before)

    def test_a_failed_check_read_offers_a_pending_entry_whose_check_is_no_longer_required(self):
        gh = self.red_gh()
        old = item_ids(self.scan(gh, at(20))[1])
        self.assertEqual(len(old), 1)
        before = self.ledger()
        gh.pages = [[node("o/r", "bbb", protection=["lint"])]]
        gh.runs[runs_path("o/r", "bbb")] = [[check_run(2, "lint", "success", "2026-12-02T00:00:00Z")]]
        gh.failing = {runs_path("o/r", "bbb")}
        code, out, err = self.scan(gh, at(21))
        self.assertEqual((code, item_ids(out)), (1, old))
        self.assertIn("error: o/r: ", err)
        self.assertNotIn("error: inventory: ", err)
        self.assertEqual(self.ledger(), before)
        # Once the checks are read, "ci" is known to have left coverage.
        gh.failing = set()
        self.assertEqual(self.scan(gh, at(22)), (0, "", ""))
        self.assertEqual(self.ledger(), before)

    def test_another_logins_entry_is_not_offered_or_changed_when_the_inventory_is_incomplete(self):
        theirs = item_ids(self.scan(self.red_gh(repo="p/hidden", login=OTHER, private=True), at(23))[1])
        self.assertEqual(len(theirs), 1)
        before = self.ledger()
        self.assertEqual([(entry["login"], entry["login_id"]) for entry in before["entries"].values()], [OTHER])
        code, out, err = self.scan(FakeGh(failing=["graphql"]), at(24))
        self.assertEqual((code, out), (1, ""))
        self.assertIn("error: inventory: ", err)
        self.assertEqual(self.ledger(), before)
        self.assertIn("offered=0 errors=1", self.log_lines()[-1])

    def test_the_same_logins_entries_are_still_offered_when_its_inventory_is_incomplete(self):
        self.scan(self.red_gh(repo="p/hidden", login=OTHER, private=True), at(23))
        gh = self.two_page_gh()
        mine = sorted(item_ids(self.scan(gh, at(24))[1]))
        self.assertEqual(len(mine), 2)
        before = self.ledger()
        self.assertEqual(len(before["entries"]), 3)
        gh.failing = {"graphql"}
        code, out, _ = self.scan(gh, at(25))
        self.assertEqual((code, sorted(item_ids(out))), (1, mine))
        self.assertNotIn("p/hidden", out)
        self.assertEqual(self.ledger(), before)

    def test_an_entry_with_no_login_is_left_alone_and_its_red_check_is_offered_as_a_new_entry(self):
        # As the script saved entries before they recorded a login: under `repo::check`, open and closed.
        old = {"o/r::ci": {
            "id": "dbw-bbb11725c590", "repo": "o/r", "private": False, "check": "ci", "branch": "main",
            "run_url": "https://example.test/ci/actions/runs/1/job/1", "red_at": "2026-12-01T00:00:00Z",
            "red_order": 1, "commit": "abc", "event": "push", "delivery": "pending",
            "found_at": "2026-12-20T09:17:00Z"}}
        closed = dict(old["o/r::ci"], id="dbw-0123456789ab", red_at="2026-11-01T00:00:00Z",
                      closed_at="2026-11-02T00:00:00Z")
        self.write_ledger(old, [closed])
        # A run with an incomplete inventory does not offer it.
        code, out, _ = self.scan(self.red_gh(failing=["graphql"]), at(24))
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(self.ledger(), {"entries": old, "history": [closed]})
        # Its check is red, on the same run: a new entry with its own id, and the old one as it was,
        # with the visibility it had.
        code, out, _ = self.scan(self.red_gh(private=True), at(25))
        new = item_ids(out)
        self.assertEqual((code, len(new)), (0, 1))
        self.assertNotIn(new[0], ("dbw-bbb11725c590", "dbw-0123456789ab"))
        self.assertIn("repository: o/r (private)", out)
        entries = self.ledger()["entries"]
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries["o/r::ci"], old["o/r::ci"])
        mine = self.entries_by_id()[new[0]]
        self.assertEqual((mine["login"], mine["login_id"], mine["branch"], mine["delivery"]),
                         FIRST + ("main", "pending"))
        self.assertEqual(item_ids(self.scan(self.red_gh(private=True), at(26))[1]), new)
        # A green closes the new entry only.
        green = self.red_gh()
        green.runs[runs_path("o/r", "abc")][0].append(check_run(2, "ci", "success", "2026-12-26T12:00:00Z"))
        self.assertEqual(self.scan(green, at(27))[:2], (0, ""))
        ledger = self.ledger()
        self.assertEqual(ledger["entries"], old)
        self.assertEqual([entry["id"] for entry in ledger["history"]], ["dbw-0123456789ab"] + new)
        self.assertEqual(ledger["history"][0], closed)

    def test_a_check_red_under_this_login_is_a_new_entry_beside_another_logins(self):
        theirs = item_ids(self.scan(self.red_gh(login=OTHER), at(23))[1])[0]
        self.assertEqual(run(["ack", "--state-dir", self.state, theirs], FakeGh(), at(23))[0], 0)
        before = self.entries_by_id()[theirs]
        self.assertEqual((before["login"], before["login_id"], before["private"], before["delivery"]),
                         OTHER + (False, "acknowledged"))
        # The repository has turned private since: that is written to this login's entry only.
        code, out, _ = self.scan(self.red_gh(private=True), at(24))
        mine = item_ids(out)
        self.assertEqual((code, len(mine)), (0, 1))
        self.assertNotEqual(mine[0], theirs)
        entries = self.entries_by_id()
        self.assertEqual(sorted(entries), sorted([theirs, mine[0]]))
        self.assertEqual(entries[theirs], before)
        self.assertEqual((entries[mine[0]]["login"], entries[mine[0]]["login_id"], entries[mine[0]]["private"]),
                         FIRST + (True,))
        # Each login is offered its own entry and leaves the other's as it is.
        after = self.ledger()
        self.assertEqual(self.scan(self.red_gh(login=OTHER, private=True, failing=["graphql"]), at(25))[:2], (1, ""))
        self.assertEqual(self.ledger(), after)
        self.assertEqual(item_ids(self.scan(self.red_gh(private=True), at(25))[1]), mine)
        self.assertEqual(self.ledger(), after)
        # A green this login reads closes its own entry only.
        green = self.red_gh(private=True)
        green.runs[runs_path("o/r", "abc")][0].append(check_run(2, "ci", "success", "2026-12-26T00:00:00Z"))
        self.assertEqual(self.scan(green, at(27))[:2], (0, ""))
        self.assertEqual(self.entries_by_id(), {theirs: before})
        self.assertEqual([entry["id"] for entry in self.ledger()["history"]], mine)

    def test_a_login_name_under_another_account_id_is_another_login_and_so_is_a_new_name(self):
        self.scan(self.red_gh(), at(24))
        before = self.ledger()
        for login in ((FIRST[0], 303), ("renamed-watcher", FIRST[1])):
            with self.subTest(login):
                code, out, _ = self.scan(self.red_gh(login=login, failing=["graphql"]), at(25))
                self.assertEqual((code, out), (1, ""))
                self.assertEqual(self.ledger(), before)

    LOGIN_UNREADABLE = "login unreadable, so no saved item is offered"
    UNREADABLE_LOGINS = {  # None fails the query; a pair gives a malformed viewer
        "failed read": None,
        "no name": (None, FIRST[1]),
        "empty name": ("", FIRST[1]),
        "no account id": (FIRST[0], None),
        "account id of another type": (FIRST[0], True),
    }

    def test_a_login_that_cannot_be_read_offers_nothing_and_exits_non_zero(self):
        self.assertEqual(len(item_ids(self.scan(self.red_gh(), at(24))[1])), 1)
        before = self.ledger()
        for label, bad in self.UNREADABLE_LOGINS.items():
            with self.subTest(label):
                gh = self.red_gh(failing=["login"]) if bad is None else self.red_gh(login=bad)
                self.assert_stopped_scan(gh, before, self.LOGIN_UNREADABLE, calls=["login"])
        self.assert_stopped_scan(self.red_gh(failing=["login"]), before, self.LOGIN_UNREADABLE,
                                 "--dry-run", calls=["login"])

    def test_a_quota_stop_after_the_login_read_offers_only_that_logins_own_entries(self):
        theirs = item_ids(self.scan(self.red_gh(repo="p/hidden", login=OTHER, private=True), at(23))[1])
        gh = self.red_gh()
        mine = item_ids(self.scan(gh, at(24))[1])
        self.assertEqual((len(theirs), len(mine)), (1, 1))
        before = self.ledger()
        gh.remaining = 10
        gh.calls.clear()
        code, out, err = self.scan(gh, at(25))
        self.assertEqual((code, item_ids(out)), (1, mine))
        self.assertNotIn("p/hidden", out)
        self.assertIn("below the floor", err)
        self.assertEqual(gh.calls, ["login", "rate_limit", "login"])
        self.assertEqual(self.ledger(), before)
        self.assertIn("repos=0 checks=0 new=0 offered=1 errors=1", self.log_lines()[-1])

    def test_an_inventory_page_that_names_no_login_is_not_read_and_leaves_the_inventory_incomplete(self):
        gh = self.two_page_gh()
        mine = sorted(item_ids(self.scan(gh, at(24))[1]))
        before = self.ledger()
        gh.pages[1] = [node("p/hidden", "ccc", protection=["ci"], private=True)]
        original = gh.graphql

        def nameless(query, cursor=None):
            reply = original(query, cursor=cursor)
            if cursor:
                del reply["data"]["viewer"]["login"]
            return reply
        gh.graphql = nameless
        gh.calls.clear()
        code, out, err = self.scan(gh, at(25))
        self.assertEqual((code, sorted(item_ids(out))), (1, mine))
        self.assertIn("error: inventory: ", err)
        self.assertNotIn("p/hidden", out)
        self.assertFalse([call for call in gh.calls if "p/hidden" in call])
        self.assertEqual(self.ledger(), before)

    def test_a_login_that_changes_during_the_inventory_offers_nothing_and_saves_nothing(self):
        gh = self.two_page_gh()
        self.assertEqual(len(item_ids(self.scan(gh, at(24))[1])), 2)
        before = self.ledger()
        # From the second page on, `gh` answers as another login, with a repository only that login sees.
        gh.pages[1] = [node("p/hidden", "ccc", protection=["ci"], private=True)]
        gh.rules[rules_path("p/hidden")] = [[]]
        gh.runs[runs_path("p/hidden", "ccc")] = [[check_run(3, "ci", "failure", "2026-12-03T00:00:00Z")]]
        original = gh.graphql

        def switching(query, cursor=None):
            if cursor:
                gh.login = OTHER
            return original(query, cursor=cursor)
        gh.graphql = switching
        gh.calls.clear()
        self.assert_stopped_scan(gh, before, watch.LOGIN_CHANGED,
                                 calls=["login", "rate_limit", "graphql", rules_path("o/a"), "graphql"])

    MALFORMED = {  # repository data that an inventory page cannot be read from
        "no repository data": None,
        "no node list": {"pageInfo": {"hasNextPage": False, "endCursor": None}},
        "a null node list": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": None},
        "no page information": {"nodes": []},
    }

    def gh_with_a_malformed_second_page(self, repositories, login=FIRST):
        """Two pages: the second names `login` and has `repositories` as its repository data."""
        gh = self.two_page_gh()
        original = gh.graphql

        def malformed(query, cursor=None):
            if cursor:
                gh.login = login
            reply = original(query, cursor=cursor)
            if cursor:
                reply["data"]["viewer"]["repositories"] = repositories
            return reply
        gh.graphql = malformed
        return gh

    def test_a_malformed_inventory_page_that_names_another_login_offers_nothing_and_saves_nothing(self):
        self.assertEqual(len(item_ids(self.scan(self.two_page_gh(), at(24))[1])), 2)
        before = self.ledger()
        for label, repositories in self.MALFORMED.items():
            with self.subTest(label):
                gh = self.gh_with_a_malformed_second_page(repositories, login=OTHER)
                self.assert_stopped_scan(gh, before, watch.LOGIN_CHANGED,
                                         calls=["login", "rate_limit", "graphql", rules_path("o/a"), "graphql"])

    def test_a_malformed_inventory_page_that_names_the_expected_login_leaves_the_inventory_incomplete(self):
        mine = sorted(item_ids(self.scan(self.two_page_gh(), at(24))[1]))
        self.assertEqual(len(mine), 2)
        before = self.ledger()
        for label, repositories in self.MALFORMED.items():
            with self.subTest(label):
                code, out, err = self.scan(self.gh_with_a_malformed_second_page(repositories), at(25))
                self.assertEqual((code, sorted(item_ids(out))), (1, mine))
                self.assertIn("error: inventory: ", err)
                self.assertNotIn("the gh login changed", err)
                self.assertEqual(self.ledger(), before)
                self.assertIn("offered=2 errors=1", self.log_lines()[-1])

    TWO_REPO_READS = (
        runs_path("o/a", "abc"),
        runs_path("o/b", "def"),
        statuses_path("o/b", "def"),
        "repos/o/b/actions/runs/1",
    )

    def two_repo_gh(self, **kwargs):
        """Two repositories: `o/a` turned private and green; `o/b` has a new red `ci` and an unobserved `pr-only`."""
        return FakeGh(
            pages=[[node("o/a", "abc", protection=["ci"], private=True),
                    node("o/b", "def", protection=["ci", "pr-only"])]],
            rules={rules_path("o/a"): [[]], rules_path("o/b"): [[]]},
            runs={
                runs_path("o/a", "abc"): [[check_run(1, "ci", "failure", "2026-12-01T00:00:00Z"),
                                           check_run(2, "ci", "success", "2026-12-25T00:00:00Z")]],
                runs_path("o/b", "def"): [[check_run(3, "ci", "failure", "2026-12-25T00:00:00Z")]],
            },
            statuses={statuses_path("o/b", "def"): [[]]},
            **kwargs,
        )

    def on_second_login(self, gh, login=None):
        """Before the second login query on `gh`, fail it (`login is None`) or switch `gh.login` to `login`."""
        original = gh.graphql
        reads = 0

        def graphql(query, cursor=None):
            nonlocal reads
            if query == watch.LOGIN_QUERY:
                reads += 1
                if reads == 2:
                    if login is None:
                        gh.failing.add("login")
                    else:
                        gh.login = login
            return original(query, cursor=cursor)
        gh.graphql = graphql
        return gh

    def assert_stopped_scan(self, gh, before, error, *extra, calls=None, after=()):
        """Run a scan that must stop on a login error: offer nothing, save nothing, and report all zeros."""
        self.assertFalse(calls is not None and after, "give `calls` or `after`, not both")
        logs_before = self.log_lines()
        code, out, err = self.scan(gh, at(25), *extra)
        self.assertEqual((code, out), (1, ""))
        self.assertEqual(self.ledger(), before)
        lines = err.splitlines()
        if "--dry-run" in extra:
            self.assertEqual(self.log_lines(), logs_before)
            self.assertEqual(lines[:4], [
                "dry run: nothing written",
                "covered repositories: 0 (excluded by file: 0), required checks: 0",
                "required checks with no result on the default branch: 0",
                "items that would be offered: 0, new: 0",
            ])
            error_lines = lines[4:]
        else:
            self.assertEqual(len(self.log_lines()), len(logs_before) + 1)
            self.assertTrue(self.log_lines()[-1].endswith(" repos=0 checks=0 new=0 offered=0 errors=1"))
            error_lines = lines
        self.assertEqual(len(error_lines), 1, err)
        self.assertTrue(error_lines[0].startswith("error: " + error), err)
        if calls is not None:
            self.assertEqual(gh.calls, calls)
        else:
            self.assertEqual((gh.calls[:1], gh.calls[-1:], gh.calls.count("login")), (["login"], ["login"], 2))
            for path in after:
                self.assertIn(path, gh.calls[1:-1])

    def test_a_login_switch_before_a_quota_stop_offers_nothing(self):
        self.assertEqual(len(item_ids(self.scan(self.red_gh(), at(24))[1])), 1)
        before = self.ledger()
        for new_login in (OTHER, (FIRST[0], 303), ("renamed-watcher", FIRST[1])):
            with self.subTest(new_login):
                gh = self.on_second_login(self.red_gh(remaining=10), new_login)
                self.assert_stopped_scan(gh, before, watch.LOGIN_CHANGED, calls=["login", "rate_limit", "login"])
        gh = self.on_second_login(self.red_gh(remaining=10), OTHER)
        self.assert_stopped_scan(gh, before, watch.LOGIN_CHANGED, "--dry-run", calls=["login", "rate_limit", "login"])

    def test_a_login_switch_after_the_last_inventory_page_offers_and_saves_nothing(self):
        self.assertEqual(len(item_ids(self.scan(self.red_gh(repo="o/a"), at(24))[1])), 1)
        before = self.ledger()
        excl = os.path.join(self.state, "excl")
        with open(excl, "w") as handle:
            handle.write("unmatched-repo\n")
        for new_login in (OTHER, (FIRST[0], 303), ("renamed-watcher", FIRST[1])):
            with self.subTest(new_login):
                gh = self.on_second_login(self.two_repo_gh(), new_login)
                self.assert_stopped_scan(gh, before, watch.LOGIN_CHANGED, "--exclude-file", excl,
                                         after=self.TWO_REPO_READS)
        # Under --dry-run, the summary is all zeros and lists no missing check or unmatched exclusion.
        gh = self.on_second_login(self.two_repo_gh(), OTHER)
        self.assert_stopped_scan(gh, before, watch.LOGIN_CHANGED, "--dry-run", "--exclude-file", excl,
                                 after=self.TWO_REPO_READS)
        # Even if a check-runs read failed before the switch is seen, nothing is saved or named on stderr.
        gh = self.on_second_login(self.two_repo_gh(failing=[runs_path("o/a", "abc")]), OTHER)
        self.assert_stopped_scan(gh, before, watch.LOGIN_CHANGED, after=self.TWO_REPO_READS)

    def test_a_login_switch_after_a_failed_inventory_offers_and_saves_nothing(self):
        self.assertEqual(len(item_ids(self.scan(self.two_page_gh(), at(24))[1])), 2)
        before = self.ledger()
        # Page 1 would save a new entry, page 2 fails, and the login switches before the confirmation read.
        # The fake knows no read for `o/b`, so a page 2 that did not fail would break the test.
        gh = self.red_gh(repo="o/c")
        gh.pages.append([node("o/b", "bbb", protection=["ci"])])
        original = gh.graphql

        def fail_page_two(query, cursor=None):
            if cursor:
                raise watch.WatchError("graphql failed: boom")
            return original(query, cursor=cursor)
        gh.graphql = fail_page_two
        self.on_second_login(gh, OTHER)
        self.assert_stopped_scan(gh, before, watch.LOGIN_CHANGED,
                                 after=(runs_path("o/c", "abc"), "repos/o/c/actions/runs/1"))
        # Same when the first inventory page itself fails.
        gh = self.on_second_login(self.two_page_gh(failing=["graphql"]), OTHER)
        self.assert_stopped_scan(gh, before, watch.LOGIN_CHANGED, calls=["login", "rate_limit", "graphql", "login"])

    def test_an_unreadable_second_login_read_offers_and_saves_nothing(self):
        self.assertEqual(len(item_ids(self.scan(self.red_gh(repo="o/a"), at(24))[1])), 1)
        before = self.ledger()
        for label, bad in self.UNREADABLE_LOGINS.items():
            with self.subTest(label):
                gh = self.on_second_login(self.two_repo_gh(), bad)
                self.assert_stopped_scan(gh, before, self.LOGIN_UNREADABLE, after=self.TWO_REPO_READS)
        # Covers a quota stop, a failed inventory, and a dry run as well.
        gh = self.on_second_login(self.two_repo_gh(remaining=10))
        self.assert_stopped_scan(gh, before, self.LOGIN_UNREADABLE, calls=["login", "rate_limit", "login"])
        gh = self.on_second_login(self.two_repo_gh(failing=["graphql"]))
        self.assert_stopped_scan(gh, before, self.LOGIN_UNREADABLE, calls=["login", "rate_limit", "graphql", "login"])
        gh = self.on_second_login(self.two_repo_gh())
        self.assert_stopped_scan(gh, before, self.LOGIN_UNREADABLE, "--dry-run", after=self.TWO_REPO_READS)


if __name__ == "__main__":
    unittest.main()
