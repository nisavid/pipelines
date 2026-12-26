"""Evidence for: the classifier's helpers, and reads that go by content and never by status.

All data here is invented for the tests.
"""

import contextlib
import http.server
import json
import os
import socket
import sys
import tempfile
import threading
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import classify  # noqa: E402
import run  # noqa: E402
import serve  # noqa: E402

A, B = classify.commit_id("A"), classify.commit_id("B")
HOME = b"<title>home</title>"


@contextlib.contextmanager
def site(replies):
    """A server that answers each path with (status, body), and any other path with the home page."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            status, body = replies.get(self.path.split("?")[0], (200, HOME))
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
    try:
        yield "http://127.0.0.1:%d" % server.server_port
    finally:
        server.shutdown()
        server.server_close()


def read(status, body):
    with site({"/revision.txt": (status, body)}) as url:
        return classify.read_revision(url, 2)


class ReadTest(unittest.TestCase):
    def test_home_page_with_success_status_is_not_a_read(self):
        with site({}) as url:
            self.assertEqual(classify.read_revision(url, 2), {"kind": "home page"})

    def test_whole_body_must_be_one_commit_id(self):
        for body in (A.encode(), A.encode() + b"\n"):
            with self.subTest(body=body):
                self.assertEqual(read(200, body), {"kind": "commit", "id": A})
        for body in (b"", A.encode() + b"\r\n", A.encode() + b"\n\n", b"\n" + A.encode(), A.encode() + b" x\n",
                     A.encode() * 2, A[:39].encode(), A.upper().encode(), b"id " + A.encode()):
            with self.subTest(body=body):
                self.assertEqual(read(200, body), {"kind": "other content"})

    def test_status_is_ignored(self):
        self.assertEqual(read(500, A.encode()), {"kind": "commit", "id": A})
        self.assertEqual(read(404, HOME), {"kind": "home page"})
        self.assertEqual(read(200, b"please wait"), {"kind": "other content"})

    def test_no_reply(self):
        with socket.socket() as closed, socket.socket() as silent:
            closed.bind(("127.0.0.1", 0))
            silent.bind(("127.0.0.1", 0))
            silent.listen()
            for end, reason in ((closed, "error"), (silent, "timeout")):
                url = "http://127.0.0.1:%d" % end.getsockname()[1]
                self.assertEqual(classify.read_revision(url, 0.2), {"kind": "no reply", "reason": reason})

    def test_classifier_goes_by_the_server_and_not_by_the_fixture(self):
        scenario = {"id": "T", "commits": {"A": []}}
        step = {"name": classify.DEPLOY_STEP, "conclusion": "success", "log": "x", "exit": 0}
        case = {"timeline": [{"merge": "A"}, {"run": {
            "commit": "A", "checks": {"conclusion": "success"}, "own_check": {"serves": "A"},
            "deploy_job": {"conclusion": "success", "steps": [step]}}}]}
        with site({}) as url:
            row = classify.classify_case(scenario, case, lambda _event: url, lambda _step: "", 2)
        self.assertEqual(row["state"], "Uncertain")
        with site({"/revision.txt": (200, A.encode())}) as url:
            row = classify.classify_case(scenario, case, lambda _event: url, lambda _step: "", 2)
        self.assertEqual(row["state"], "Delivered")


UPDATING = "i  functions: updating Node.js 22 (2nd Gen) function f(r)...\n"
FUNCTION_OUT = "\u2714  functions[f(r)] Successful update operation.\n"
FUNCTION_SKIPPED = "\u2714  functions[f(r)] Skipped (No changes detected)\n"
RELEASING = "i  hosting[s]: releasing new version...\n"
PAGES_OUT = "\u2714  hosting[s]: release complete\n"
ERROR = "\nError: it broke\n"


class LogTest(unittest.TestCase):
    def check(self, log, function, pages, state):
        parts = classify.sort_parts(log)
        self.assertEqual(parts, {"function": function, "pages": pages})
        self.assertEqual(classify.judge_stopped(parts), state)

    def test_each_rule(self):
        out, not_out, nothing, unnamed = "went out", "did not go out", "nothing to send", "not named"
        self.check(None, unnamed, unnamed, "Uncertain")
        self.check("", unnamed, unnamed, "Uncertain")
        self.check("no part is named here\n", unnamed, unnamed, "Uncertain")
        self.check(ERROR, not_out, not_out, "Failed")
        self.check(FUNCTION_OUT + ERROR, out, not_out, "Partial")
        self.check(FUNCTION_OUT, out, unnamed, "Uncertain")
        self.check(UPDATING + ERROR, unnamed, not_out, "Uncertain")
        self.check(FUNCTION_SKIPPED + ERROR, nothing, not_out, "Failed")
        self.check(FUNCTION_SKIPPED + RELEASING + ERROR, nothing, unnamed, "Uncertain")
        self.check(UPDATING + FUNCTION_OUT + RELEASING + PAGES_OUT, out, out, "Uncertain")

    def test_error_line_alone_does_not_decide(self):
        self.check(UPDATING + RELEASING + ERROR, "not named", "not named", "Uncertain")
        self.check(FUNCTION_SKIPPED, "nothing to send", "not named", "Uncertain")

    def test_error_line_must_end_the_log(self):
        self.check(ERROR + "i  functions: something went on\n", "not named", "not named", "Uncertain")
        self.check(ERROR + "- a detail\n[error] the step ended with code 2\n", "did not go out", "did not go out",
                   "Failed")

    def test_terminal_colors(self):
        self.check("\x1b[32m\x1b[1m\u2714  hosting[s]:\x1b[22m\x1b[39m release complete\n", "not named", "went out",
                   "Uncertain")


class LineTest(unittest.TestCase):
    def test_words_in_parentheses_are_filled_in_order(self):
        line = classify.make_line("x", None, [("(part) then (part) at (step)", ["one", "two", "three (3)"])])
        self.assertEqual(line["lines"], ["one then two at three (3)"])
        self.assertEqual(line["templates"], ["(part) then (part) at (step)"])


class LedgerTest(unittest.TestCase):
    def ledger(self, merged="AB", **extra):
        scenario = {"commits": {"X": [], "A": ["X"], "B": ["A"], "C": ["B"]}, **extra}
        ledger = classify.Ledger(scenario, {}, None, None)
        for commit in merged:
            ledger.apply({"merge": commit})
        return ledger

    def uncertain(self, ledger, commit, finished):
        ledger.now += 1
        ledger.set_line(commit, classify.uncertain_line("test", finished))
        ledger.line_run[commit] = ledger.now
        ledger.under_way.pop(classify.run_key({"commit": commit}), None)

    def finished(self, ledger, commit):
        self.uncertain(ledger, commit, True)

    def stopped(self, ledger, commit):
        self.uncertain(ledger, commit, False)

    def states(self, ledger, commits="AB"):
        return [ledger.lines[commit]["state"] for commit in commits]

    def run_event(self, commit, steps, conclusion="success", **extra):
        return {"run": {"commit": commit, "checks": {"conclusion": "success"},
                        "deploy_job": {"conclusion": conclusion, "steps": steps}, **extra}}

    def failed_run(self, commit, **extra):
        return self.run_event(commit, [{"name": "Install", "conclusion": "failure"}], "failure", **extra)

    def superseded_run(self, commit, **extra):
        return self.run_event(commit, [{"name": classify.SKIP_STEP, "conclusion": "success",
                                        "newer_commit_on_main": True}], **extra)

    def test_contains(self):
        ledger = self.ledger()
        self.assertTrue(ledger.contains("C", "X"))
        self.assertTrue(ledger.contains("A", "A"))
        self.assertFalse(ledger.contains("A", "B"))

    def test_a_runs_own_check_settles_no_commit_as_not_delivered(self):
        ledger = self.ledger()
        self.finished(ledger, "A")
        self.finished(ledger, "B")
        ledger.after_read({"kind": "commit", "commit": "X"}, own="B")
        self.assertEqual(ledger.lines["A"]["state"], "Uncertain")
        ledger.after_read({"kind": "commit", "commit": "X"})
        self.assertEqual([ledger.lines[c]["state"] for c in "AB"], ["Not delivered"] * 2)

    def test_a_read_after_the_next_deploy_never_settles_that_deploy_as_not_delivered(self):
        for served, expected in (("X", ["Not delivered", "Uncertain"]), ("A", ["Delivered", "Uncertain"]),
                                 ("B", ["Delivered", "Delivered"])):
            with self.subTest(served=served):
                ledger = self.ledger()
                self.finished(ledger, "A")
                self.finished(ledger, "B")
                ledger.after_read({"kind": "commit", "commit": served}, just_deployed="B")
                self.assertEqual(self.states(ledger), expected)

    def test_a_stopped_deploy_is_settled_only_through_a_later_deploy(self):
        for served, expected in (("X", ["Not delivered"] * 2), ("A", ["Uncertain", "Not delivered"]),
                                 ("B", ["Delivered"] * 2)):
            with self.subTest(served=served):
                ledger = self.ledger()
                self.stopped(ledger, "A")
                for early in "AX":
                    ledger.after_read({"kind": "commit", "commit": early})
                    self.assertEqual(ledger.lines["A"]["state"], "Uncertain")
                self.finished(ledger, "B")
                ledger.after_read({"kind": "commit", "commit": served})
                self.assertEqual(self.states(ledger), expected)

    def test_a_stopped_deploy_stays_uncertain_while_a_commit_that_contains_it_is_served(self):
        ledger = self.ledger()
        ledger.apply({"merge": "C"})
        self.stopped(ledger, "A")
        self.stopped(ledger, "B")
        self.finished(ledger, "C")
        ledger.after_read({"kind": "commit", "commit": "B"})
        self.assertEqual(self.states(ledger, "ABC"), ["Uncertain", "Uncertain", "Not delivered"])
        ledger.after_read({"kind": "commit", "commit": "X"})
        self.assertEqual(self.states(ledger, "ABC"), ["Not delivered"] * 3)

    def test_lag_waits_until_the_change_counts_as_delivered(self):
        ledger = self.ledger()
        self.stopped(ledger, "A")
        ledger.clock = 5
        ledger.after_read({"kind": "commit", "commit": "A"})
        self.assertEqual(ledger.lags, {})
        self.finished(ledger, "B")
        ledger.clock = 9
        ledger.after_read({"kind": "commit", "commit": "B"})
        self.assertEqual({commit: lag["minutes"] for commit, lag in ledger.lags.items()}, {"A": 5, "B": 9})

    def test_a_skipped_run_leaves_the_commits_line(self):
        ledger = self.ledger()
        ledger.apply(self.failed_run("A"))
        ledger.apply(self.superseded_run("A"))
        ledger.apply({"switch": "off"})
        ledger.apply({"run": {"commit": "A", "checks": {"conclusion": "success"}, "deploy_job": None}})
        self.assertEqual(ledger.lines["A"]["state"], "Failed")
        self.assertEqual([(entry["state"], entry["on_commit"]) for entry in ledger.run_summaries],
                         [("Failed", True), ("Superseded", False), ("Switched off", False)])

    def test_a_skipped_recovery_is_not_started_again(self):
        for started_by, recovery in (("recovery", "None"), ("request", "Redeploy")):
            with self.subTest(started_by=started_by):
                ledger = self.ledger()
                ledger.apply(self.failed_run("A"))
                ledger.apply(self.superseded_run("A", started_by=started_by))
                self.assertEqual(ledger.recovery("A")["recovery"], recovery)

    def test_a_later_run_brings_its_recovery_only_to_an_uncertain_commit(self):
        cancelled = self.run_event("B", [], "cancelled")
        for later in (self.failed_run("B"), cancelled):
            ledger = self.ledger()
            self.finished(ledger, "B")
            ledger.apply(later)
            self.assertEqual(ledger.lines["B"]["state"], "Uncertain")
            self.assertEqual((ledger.recovery("B")["recovery"], ledger.recovery("B")["starts"]), ("Redeploy", True))
            ledger.after_read({"kind": "commit", "commit": "B"})
            self.assertEqual(ledger.recovery("B")["recovery"], "None")
            ledger.apply(later)
            self.assertEqual(ledger.recovery("B")["recovery"], "None")

    def stopped_run(self, commit, log, **extra):
        step = {"name": classify.DEPLOY_STEP, "conclusion": "failure", "log": log}
        return self.run_event(commit, [step], "failure", **extra)

    def held_ledger(self):
        """A failed, and the deploy of B, the latest main, stopped as uncertain."""
        ledger = self.ledger()
        ledger.run_deploy = lambda step: step["log"]
        ledger.apply(self.failed_run("A"))
        ledger.apply(self.stopped_run("B", ""))
        return ledger

    def starts(self, ledger, commits="AB"):
        return [ledger.recovery(commit)["starts"] for commit in commits]

    def test_nothing_starts_while_the_latest_main_is_uncertain_after_a_stopped_deploy(self):
        ledger = self.held_ledger()
        self.assertEqual(ledger.recovery("A"), {
            "recovery": "None", "starts": False,
            "reasons": ["a redeploy is due", "the latest main is uncertain after a stopped deploy"],
            "why": "a redeploy is due; the latest main is uncertain after a stopped deploy"})
        with self.assertRaises(classify.FixtureError):
            ledger.apply({"start": {"for": "A"}})
        ledger.apply({"switch": "off"})  # a skipped run is passed over, and its catch-up is held too
        ledger.apply({"run": {"commit": "B", "checks": {"conclusion": "success"}, "deploy_job": None}})
        ledger.apply({"switch": "on"})
        self.assertEqual(self.starts(ledger), [False, False])
        ledger.after_read({"kind": "commit", "commit": "B"})  # a read alone settles no stopped deploy
        self.assertEqual(self.starts(ledger), [False, False])

    def test_the_newest_run_of_the_latest_main_lifts_or_renews_the_hold(self):
        partial = self.stopped_run("B", FUNCTION_OUT + ERROR)
        for later in (self.failed_run("B"), partial, self.run_event("B", [], "cancelled")):
            ledger = self.held_ledger()
            ledger.apply(later)
            self.assertEqual(ledger.lines["B"]["state"], "Uncertain")
            self.assertEqual(self.starts(ledger), [True, True])
            ledger.apply(self.stopped_run("B", ""))
            self.assertEqual(self.starts(ledger), [False, False])

    def test_an_unconfirmed_deploy_of_the_latest_main_is_not_a_hold(self):
        ledger = self.reading_ledger()
        ledger.apply(self.finished_run("B", "error"))
        self.assertIn("B", ledger.deployed)
        ledger.apply(self.failed_run("A"))  # B's deploy finished before this run ended, so it is not "since"
        self.assertEqual(self.starts(ledger), [True, False])

    def test_a_partial_redeploy_is_followed_by_another(self):
        ledger = self.ledger()
        ledger.run_deploy = lambda step: step["log"]
        for started_by in ("merge", "recovery", "recovery"):
            ledger.apply(self.stopped_run("B", FUNCTION_OUT + ERROR, started_by=started_by))
            self.assertEqual(ledger.lines["B"]["state"], "Partial")
            self.assertEqual(ledger.recovery("B")["starts"], True)

    def test_a_skipped_shared_recovery_is_not_started_again_for_any_commit(self):
        ledger = self.ledger()
        ledger.apply(self.failed_run("A"))
        ledger.apply(self.failed_run("B"))
        ledger.apply({"start": {"for": "B"}})
        ledger.apply({"merge": "C"})
        ledger.apply(self.superseded_run("B", started_by="recovery"))
        ledger.under_way.clear()
        self.assertEqual(self.starts(ledger), [False, False])

    def reading_ledger(self, merged="AB", **extra):
        """A ledger whose reads give what an event's "serves" says, without a server."""
        def read_revision(serves, _timeout):
            if serves == "error":
                return {"kind": "no reply", "reason": serves}
            return {"kind": serves} if serves == "home page" else {"kind": "commit", "id": classify.commit_id(serves)}

        patcher = mock.patch.object(classify, "read_revision", read_revision)
        patcher.start()
        self.addCleanup(patcher.stop)
        ledger = self.ledger(merged, **extra)
        ledger.recorded = "X"
        ledger.stage, ledger.run_deploy = lambda event: event["serves"], lambda step: step.get("log")
        return ledger

    def finished_run(self, commit, serves, **extra):
        step = {"name": classify.DEPLOY_STEP, "conclusion": "success"}
        return self.run_event(commit, [step], own_check={"serves": serves}, **extra)

    def failed_checks(self, commit):
        """The commit's checks fail because of the commit."""
        return {"run": {"commit": commit, "checks": {"conclusion": "failure", "step": "Test"},
                        "cause": {"checks_still_fail": True, "change_at_fault": True}}}

    def test_a_later_run_never_undoes_a_recorded_delivery(self):
        for later, site in ((self.finished_run("B", "error"), "the site serves B"),
                            (self.finished_run("B", "X"), "Differs"),
                            (self.finished_run("B", "home page"), "no revision file"),
                            (self.stopped_run("B", ""), "the site serves B"),
                            (self.failed_run("B"), "the site serves B")):
            with self.subTest(later=later):
                ledger = self.reading_ledger()
                ledger.apply(self.finished_run("B", "B"))
                ledger.apply(later)
                self.assertEqual((ledger.lines["B"]["state"], ledger.recorded), ("Delivered", "B"))
                self.assertFalse(ledger.run_summaries[-1]["on_commit"])
                self.assertIn(site, " ".join(ledger.site["lines"]) or ledger.site["detail"])
                ledger.apply({"read": {"serves": "X"}})
                self.assertEqual(ledger.lines["B"]["state"], "Delivered")
                self.assertEqual(ledger.site["lines"], [
                    "Differs: the site serves X, last recorded delivery was B"])
                self.assertEqual(self.starts(ledger), [False, False])

    def test_a_rerun_that_ends_after_a_later_delivery_leaves_the_commit_delivered(self):
        ledger = self.reading_ledger()
        ledger.apply(self.finished_run("A", "error"))
        ledger.apply({"deploy_end": {"commit": "A", "started_by": "request"}})
        ledger.apply(self.finished_run("B", "B"))
        self.assertEqual(self.states(ledger), ["Delivered", "Delivered"])
        ledger.apply(self.finished_run("A", "error", started_by="request"))
        self.assertEqual(self.states(ledger), ["Delivered", "Delivered"])
        self.assertEqual((ledger.run_summaries[-1]["state"], ledger.run_summaries[-1]["on_commit"]),
                         ("Uncertain", False))
        self.assertEqual((ledger.recorded, self.starts(ledger)), ("B", [False, False]))

    def test_an_uncertain_line_written_after_a_later_delivery_is_settled_as_delivered(self):
        for late in (self.finished_run("A", "error"), self.stopped_run("A", "")):
            for served, before in (("B", ["Delivered", "Delivered"]), ("error", ["Uncertain", "Uncertain"])):
                with self.subTest(late=late, served=served):
                    ledger = self.reading_ledger()
                    ledger.apply(self.finished_run("B", served))
                    ledger.apply(late)
                    self.assertEqual(self.states(ledger), before)
                    for later_read in "BX":
                        ledger.apply({"read": {"serves": later_read}})
                        self.assertEqual(self.states(ledger), ["Delivered", "Delivered"])
                    self.assertEqual(ledger.lines["A"]["lines"], ["Delivered: the site serves B"])
                    self.assertFalse(ledger.lags["A"]["carried"])
                    self.assertEqual(self.starts(ledger), [False, False])

    def test_a_later_delivery_settles_a_change_that_the_commit_it_names_reverts(self):
        unread = [self.finished_run(commit, "error") for commit in "AB"]
        for order in (["B", "C", "A"], ["A", "B", "C"], ["B", "A", "C"]):  # C reverts A: git history decides (point 9)
            with self.subTest(order=order):
                runs = {"A": unread[0], "B": unread[1], "C": self.finished_run("C", "C")}
                ledger = self.reading_ledger("ABC")
                for commit in order:
                    ledger.apply(runs[commit])
                self.assertEqual(self.states(ledger, "ABC"), ["Delivered", "Delivered", "Delivered"])
                self.assertEqual(ledger.lines["A"]["lines"], ["Delivered: the site serves C"])
                self.assertEqual(ledger.lines["B"]["lines"], ["Delivered: the site serves C"])
                self.assertEqual(self.starts(ledger, "ABC"), [False] * 3)

    def test_deployed_since_counts_from_the_run_and_not_from_the_read_that_settled_the_line(self):
        ledger = self.reading_ledger()
        for commit in "AB":
            ledger.apply(self.finished_run(commit, "error"))
        ledger.apply({"read": {"serves": "X", "after_deploy_of": "B"}})
        self.assertEqual(self.states(ledger), ["Not delivered", "Uncertain"])
        self.assertEqual(self.starts(ledger), [False, False])
        ledger.apply({"read": {"serves": "X"}})
        self.assertEqual(self.states(ledger), ["Not delivered", "Not delivered"])
        self.assertEqual(self.starts(ledger), [False, True])

    def test_an_older_redeploy_waits_while_the_latest_main_needs_a_fix(self):
        ledger = self.ledger()
        ledger.apply(self.failed_run("A"))
        ledger.apply(self.failed_checks("B"))
        self.assertEqual(self.starts(ledger), [False, False])
        self.assertIn("a fix comes first: the checks still fail", ledger.recovery("A")["reasons"])

    def test_no_recovery_for_a_commit_that_a_later_one_delivered(self):
        ledger = self.reading_ledger()
        ledger.apply(self.failed_run("A"))
        ledger.apply(self.finished_run("B", "B"))
        ledger.apply({"merge": "C"})
        ledger.apply(self.failed_run("C"))
        self.assertEqual(self.starts(ledger, "ABC"), [False, False, True])
        self.assertEqual(ledger.recovery("A")["recovery"], "None")
        for earlier_runs in ([], [self.failed_run("A")]):  # the last run of A ends after every deploy
            with self.subTest(earlier_runs=len(earlier_runs)):
                ledger = self.reading_ledger("ABC")
                for event in (*earlier_runs, self.finished_run("B", "B"), self.finished_run("C", "error"),
                              self.failed_run("A")):
                    ledger.apply(event)
                self.assertEqual(self.states(ledger, "ABC"), ["Failed", "Delivered", "Uncertain"])
                self.assertEqual(self.starts(ledger, "ABC"), [False] * 3)
                self.assertEqual(ledger.recovery("A")["reasons"], [
                    "a later commit that contains it is recorded as delivered"])

    def unconfirmed_then_stopped(self):
        """A, the latest main, has a deploy that was not confirmed, and then one that stopped as uncertain."""
        ledger = self.reading_ledger("A")
        ledger.apply(self.finished_run("A", "error"))
        ledger.apply(self.stopped_run("A", ""))
        self.assertEqual(ledger.lines["A"]["state"], "Uncertain")
        self.assertTrue(ledger.is_held("A"))
        return ledger

    def test_a_read_settles_a_commit_by_the_deploy_that_gave_it_its_line(self):
        for served, state, recovery in (("X", "Not delivered", ("Redeploy", True)),
                                        ("A", "Delivered", ("None", False))):
            with self.subTest(served=served):
                ledger = self.unconfirmed_then_stopped()
                ledger.apply({"read": {"serves": served}})
                self.assertEqual(ledger.lines["A"]["state"], state)
                self.assertFalse(ledger.is_held("A"))
                decision = ledger.recovery("A")
                self.assertEqual((decision["recovery"], decision["starts"]), recovery)

    def test_a_read_settles_nothing_once_a_stopped_redeploy_gave_the_commit_its_line(self):
        ledger = self.unconfirmed_then_stopped()
        ledger.apply({"read": {"serves": "X"}})
        ledger.apply({"start": {"for": "A"}})
        ledger.apply(self.stopped_run("A", "", started_by="recovery"))
        ledger.apply({"read": {"serves": "X"}})
        self.assertEqual(ledger.lines["A"]["state"], "Uncertain")
        self.assertTrue(ledger.is_held("A"))
        self.assertEqual(self.starts(ledger, "A"), [False])

    def test_an_id_that_git_does_not_know_is_a_read_of_a_commit_that_contains_nothing(self):
        ledger = self.reading_ledger()
        ledger.apply(self.finished_run("B", "B"))
        ledger.apply({"read": {"serves": "unknown"}})
        self.assertEqual(ledger.site["lines"], [
            "Differs: the site serves %s, last recorded delivery was B" % classify.commit_id("unknown")])
        ledger = self.reading_ledger()
        ledger.apply(self.finished_run("B", "unknown"))
        self.assertEqual(ledger.lines["B"]["state"], "Uncertain")
        ledger.apply({"read": {"serves": "unknown"}})
        self.assertEqual((ledger.lines["B"]["state"], self.starts(ledger)), ("Not delivered", [False, True]))

    def test_the_newest_of_an_unconfirmed_and_a_stopped_deploy_decides_the_hold(self):
        unconfirmed, stopped = self.finished_run("B", "error"), self.stopped_run("B", "")
        for runs, start in (((unconfirmed, stopped), False), ((stopped, unconfirmed), True)):
            with self.subTest(start=start):
                ledger = self.reading_ledger()
                for event in (*runs, self.failed_run("A")):
                    ledger.apply(event)
                self.assertEqual(ledger.lines["B"]["state"], "Uncertain")
                self.assertEqual(self.starts(ledger), [start, False])

    def skip_while_off(self, ledger, commit, **extra):
        """A run of the commit skips its deploy because deploys are off. They are then switched back on."""
        ledger.apply({"switch": "off"})
        ledger.apply({"run": {"commit": commit, "checks": {"conclusion": "success"}, "deploy_job": None, **extra}})
        ledger.apply({"switch": "on"})

    def test_a_skip_while_off_makes_a_catch_up_due_for_a_delivered_commit_too(self):
        for newest, expected in ((self.finished_run("B", "error"), ("Catch-up deploy", True)),
                                 (self.stopped_run("B", ""), ("None", False))):  # the hold
            with self.subTest(expected=expected):
                ledger = self.reading_ledger()
                ledger.apply(self.finished_run("A", "A"))
                ledger.apply(newest)
                self.skip_while_off(ledger, "A")
                self.assertEqual(ledger.lines["A"]["state"], "Delivered")
                decision = ledger.recovery("A")
                self.assertEqual((decision["recovery"], decision["starts"]), expected)
                self.assertIn("a catch-up is due", decision["reasons"])

    def test_a_catch_up_stays_due_when_a_later_delivery_cancels_the_redeploy_of_the_same_commit(self):
        ledger = self.reading_ledger()
        ledger.apply(self.failed_run("A"))
        ledger.apply(self.finished_run("B", "B"))
        ledger.apply({"merge": "C"})
        ledger.apply(self.finished_run("C", "error"))
        self.skip_while_off(ledger, "A")
        self.assertEqual(set(ledger.due["A"]), {classify.REDEPLOY, classify.CATCH_UP})
        self.assertEqual(ledger.recovery("A"), {
            "recovery": "Catch-up deploy", "starts": True,
            "reasons": ["a catch-up is due"], "why": "a catch-up is due"})

    def test_a_catch_up_that_was_served_is_not_due_again_after_the_next_merge_fails(self):
        ledger = self.reading_ledger()
        self.skip_while_off(ledger, "B")
        self.assertEqual(self.starts(ledger), [False, True])
        ledger.apply({"start": {"for": "B"}})
        ledger.apply(self.finished_run("B", "B", started_by="recovery"))
        ledger.apply({"merge": "C"})
        ledger.apply(self.failed_run("C"))
        self.assertEqual(self.starts(ledger, "BC"), [False, True])
        self.assertEqual(ledger.recovery("B")["reasons"], [
            "a deploy of what was then the latest main has finished since the skip"])

    def test_a_catch_up_waits_while_the_latest_main_needs_a_fix(self):
        for at_fault in (True, False):
            with self.subTest(at_fault=at_fault):
                ledger = self.reading_ledger()
                self.skip_while_off(ledger, "A")
                ledger.apply(self.stopped_run("B", ERROR, cause={"change_at_fault": at_fault}))
                self.assertEqual(ledger.lines["B"]["lines"][0], "Not delivered: failed at " + classify.DEPLOY_STEP)
                decision = ledger.recovery("A")
                self.assertEqual((decision["recovery"], decision["starts"]), ("Catch-up deploy", not at_fault))
                self.assertEqual(decision["reasons"], ["a catch-up is due"] + [
                    "a fix comes first: the change caused the failure"] * at_fault)

    def test_a_deploy_counts_for_a_catch_up_if_its_commit_was_the_latest_main_as_it_ended(self):
        for merged_during_the_deploy, expected in ((False, False), (True, True)):
            with self.subTest(merged_during_the_deploy=merged_during_the_deploy):
                ledger = self.reading_ledger()
                self.skip_while_off(ledger, "A")
                if merged_during_the_deploy:
                    ledger.apply({"merge": "C"})
                ledger.apply(self.finished_run("B", "error"))
                if not merged_during_the_deploy:
                    ledger.apply({"merge": "C"})
                ledger.apply(self.failed_run("C"))
                self.assertEqual(self.starts(ledger, "AC"), [expected, True])

    def test_a_merge_after_the_deploy_ended_and_before_its_run_ends_leaves_no_catch_up_due(self):
        ledger = self.reading_ledger()
        self.skip_while_off(ledger, "A")
        for event in ({"deploy_end": {"commit": "B"}}, {"merge": "C"}, self.finished_run("B", "error"),
                      self.failed_run("C")):
            ledger.apply(event)
        self.assertEqual(self.starts(ledger, "AC"), [False, True])
        self.assertEqual(ledger.recovery("A")["reasons"], [
            "a deploy of what was then the latest main has finished since the skip"])

    def test_deployed_since_counts_from_the_end_of_the_deploy_and_not_of_its_run(self):
        ledger = self.reading_ledger()
        for event in ({"deploy_end": {"commit": "B"}}, self.failed_run("A"), self.finished_run("B", "error")):
            ledger.apply(event)
        self.assertEqual(self.starts(ledger), [True, False])

    def test_a_deploy_of_an_earlier_latest_main_does_not_count_for_a_redeploy(self):
        ledger = self.reading_ledger()
        ledger.apply(self.failed_run("A"))
        ledger.apply(self.finished_run("B", "error"))
        self.assertEqual(self.starts(ledger), [False, False])
        ledger.apply({"merge": "C"})
        ledger.apply(self.failed_run("C"))
        self.assertEqual(self.starts(ledger, "ABC"), [True, False, True])

    def test_a_read_that_settles_a_commit_keeps_the_cause_of_its_redeploy(self):
        ledger = self.reading_ledger()
        ledger.apply(self.finished_run("B", "error"))
        ledger.apply(self.failed_checks("B"))
        self.assertEqual(self.starts(ledger), [False, False])
        ledger.apply({"read": {"serves": "X"}})
        self.assertEqual(ledger.lines["B"]["state"], "Not delivered")
        self.assertEqual(self.starts(ledger), [False, False])
        self.assertIn("a fix comes first: the change caused the failure", ledger.recovery("B")["reasons"])

    def test_a_run_without_a_read_writes_the_lag_of_a_commit_already_carried(self):
        ledger = self.reading_ledger()
        ledger.apply({"at": 7, **self.finished_run("B", "B")})
        self.assertNotIn("A", ledger.lags)
        ledger.apply({"at": 9, **self.superseded_run("A")})
        self.assertEqual(ledger.lags.get("A"), {"minutes": 7, "carried": True, "ended_by": "the run's own check"})

    def test_a_later_delivery_carries_an_uncertain_or_superseded_change_that_it_reverts(self):
        """Point 9: S25. B reverts A and is delivered; git history alone makes A delivered."""
        ledger = self.reading_ledger()
        ledger.apply({"at": 0, **self.finished_run("A", "error")})
        ledger.apply({"at": 70, **self.finished_run("B", "B")})
        self.assertEqual(self.states(ledger), ["Delivered", "Delivered"])
        self.assertEqual(ledger.lags["A"], {"minutes": 70, "carried": False, "ended_by": "the run's own check"})
        self.assertEqual(self.starts(ledger), [False, False])
        ledger = self.reading_ledger()
        ledger.apply({"at": 0, **self.superseded_run("A")})
        ledger.apply({"at": 60, **self.finished_run("B", "B")})
        record = ledger.record("A")
        self.assertEqual(record["state"], "Superseded, delivered by a later commit (B)")
        self.assertEqual(ledger.lags["A"], {"minutes": 60, "carried": True, "ended_by": "the run's own check"})
        self.assertEqual(self.starts(ledger), [False, False])

    def test_the_last_recorded_delivery_never_moves_to_an_older_commit(self):
        ledger = self.reading_ledger()
        ledger.apply(self.finished_run("A", "error"))
        ledger.apply(self.finished_run("B", "B"))
        for _read in range(2):
            ledger.apply({"read": {"serves": "A"}})
            self.assertEqual(ledger.recorded, "B")
            self.assertEqual(ledger.site["lines"], ["Differs: the site serves A, last recorded delivery was B"])

    def test_every_reason_is_reported(self):
        ledger = self.ledger()
        ledger.make_due("A", classify.REDEPLOY, {"cause": {"checks_still_fail": True, "change_at_fault": True}})
        ledger.apply({"switch": "off"})
        self.assertEqual(ledger.recovery("A")["reasons"], [
            "a redeploy is due", "deploys are switched off", "a fix comes first: the checks still fail",
            "a fix comes first: the change caused the failure", "a run of the latest main is under way"])
        ledger.under_way.clear()
        ledger.deployed["B"] = ledger.now + 1
        ledger.set_line("B", classify.delivered_line("B"))
        self.assertEqual(ledger.recovery("A")["reasons"][:2], [
            "a run of the latest main has deployed it since", "the latest main is already recorded as delivered"])

    def test_recovery_waits_for_a_run_under_way(self):
        ledger = self.ledger()
        ledger.make_due("A", classify.REDEPLOY, {})
        self.assertFalse(ledger.recovery("A")["starts"])
        ledger.under_way.clear()
        self.assertTrue(ledger.recovery("A")["starts"])
        ledger.apply({"switch": "off"})
        self.assertFalse(ledger.recovery("A")["starts"])

    def test_a_recovery_waits_for_the_one_under_way_when_another_run_of_the_commit_ends(self):
        ledger = self.ledger("A")
        ledger.apply(self.failed_run("A"))
        ledger.apply({"start": {"for": "A"}})
        ledger.apply(self.failed_run("A", started_by="request"))
        self.assertEqual(self.starts(ledger, "A"), [False])
        self.skip_while_off(ledger, "A", started_by="request")
        self.assertEqual(ledger.recovery("A")["reasons"], [
            "a redeploy is due", "a catch-up is due", "a run of the latest main is under way"])
        self.assertEqual(self.starts(ledger, "A"), [False])
        ledger.apply(self.failed_run("A", started_by="recovery"))
        self.assertEqual(self.starts(ledger, "A"), [True])

    def test_a_recovery_waits_for_a_requested_run_whose_deploy_has_finished(self):
        ledger = self.reading_ledger()
        for event in (self.failed_run("B"), {"deploy_end": {"commit": "B", "started_by": "request"}},
                      self.failed_run("A")):
            ledger.apply(event)
        self.assertEqual(ledger.recovery("A")["reasons"], [
            "a redeploy is due", "a run of the latest main is under way"])
        self.assertEqual(self.starts(ledger), [False, False])
        with self.assertRaises(classify.FixtureError):
            ledger.apply({"start": {"for": "A"}})
        ledger.apply(self.finished_run("B", "error", started_by="request"))
        self.assertEqual(self.starts(ledger), [True, False])

    def test_starting_a_recovery_that_is_not_due_is_an_error(self):
        with self.assertRaises(classify.FixtureError):
            self.ledger().apply({"start": {"for": "A", "by": "recovery"}})


class ServerTest(unittest.TestCase):
    def test_static_server(self):
        with tempfile.TemporaryDirectory() as root:
            scratch = run.Site(root)
            with run.static_server(root) as url:
                self.assertEqual(set(run.check_server(scratch, url).values()), {True})
                with self.subTest("outside the public folder"):
                    home = classify.fetch(url + "/", 2)
                    self.assertEqual(classify.fetch(url + "/%2e%2e/firebase.json", 2), home)

    def test_globs(self):
        for path, glob, expected in ((".a", "**/.*", True), ("b/.a", "**/.*", True), ("a.txt", "**/.*", False),
                                     ("node_modules/x/y", "**/node_modules/**", True), ("any/thing", "**", True),
                                     ("robots.txt", "/robots.txt", True), ("robotsxtxt", "/robots.txt", False)):
            with self.subTest(path=path, glob=glob):
                self.assertEqual(serve.matches(path, [glob]), expected)


class FixtureTest(unittest.TestCase):
    def test_ids_logs_and_marks(self):
        folder = os.path.dirname(HERE)
        logs = classify.load_json(os.path.join(folder, "logs.json"))
        for name, log in logs.items():
            self.assertEqual(log["shape"], "assumed", name)
            for line in log["lines"] or []:
                self.assertTrue(line.get("shape") == "assumed" or line.get("source"), line)
        used = set()
        for number in range(1, 58):
            name = "S%02d" % number
            scenario = classify.load_json(os.path.join(folder, "scenarios", name + ".json"))
            self.assertEqual(scenario["id"], name)
            text = json.dumps(scenario)
            used |= {log for log in logs if '"log": "%s"' % log in text}
        self.assertEqual(used, set(logs))


if __name__ == "__main__":
    unittest.main()
