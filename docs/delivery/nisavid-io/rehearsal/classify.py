#!/usr/bin/env python3
"""Applies the record rules of ../plan.md to one scenario fixture.

Evidence for: the record line, state, and recovery that the plan's rules give
for a scenario's run data. The site is really read over HTTP, and only the
content of the reply counts. The fixture field that tells the rehearsal what to
serve ("serves") is never used here to decide anything.
"""

import hashlib
import http.client
import itertools
import json
import re
import urllib.error
import urllib.request

REVISION_FILE = "revision.txt"
DEPLOY_STEP = "Deploy Hosting and Functions"
SKIP_STEP = "Skip commits superseded on main"
PARTS = ("function", "pages")

DELIVERED, FAILED, PARTIAL, UNCERTAIN = "Delivered", "Failed", "Partial", "Uncertain"
SUPERSEDED, WAITING, OFF = "Superseded", "Cancelled while waiting", "Switched off"
NOT_DELIVERED, UNDECIDED, NO_RECORD = "Not delivered", "Undecided", "No record"

OUT, NOT_OUT, NOTHING, NOT_NAMED = "went out", "did not go out", "nothing to send", "not named"

REDEPLOY, CATCH_UP, NONE = "Redeploy", "Catch-up deploy", "None"

_read_numbers = itertools.count(1)


class FixtureError(Exception):
    """The fixture describes something that the plan's rules do not allow."""


def commit_id(name):
    """The 40-digit id that stands for a named commit of a fixture."""
    return hashlib.sha1(("commit " + name).encode()).hexdigest()


# Reading the site


class NoReply(Exception):
    """The site gave no usable reply."""


def fetch(url, timeout):
    """The body at url. A status is never looked at: an error page has a body too."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        try:
            reply = opener.open(url, timeout=timeout)
        except urllib.error.HTTPError as error:
            reply = error
        with reply:
            return reply.read(1 << 20)
    except (OSError, http.client.HTTPException) as error:
        reason = getattr(error, "reason", error)
        raise NoReply("timeout" if isinstance(reason, TimeoutError) else "error")


def read_revision(base_url, timeout=10):
    """One read of the revision file: {"kind": "commit", "id": ...} or a kind that is not a read."""
    base = base_url.rstrip("/")
    try:
        body = fetch("%s/%s?read=%d" % (base, REVISION_FILE, next(_read_numbers)), timeout)
    except NoReply as error:
        return {"kind": "no reply", "reason": str(error)}
    text = body.decode("utf-8", "replace")
    text = text.removesuffix("\n")  # one trailing line feed is allowed, so it is stripped once
    if re.fullmatch(r"[0-9a-f]{40}", text):  # and then the whole body must be one commit id
        return {"kind": "commit", "id": text}
    try:
        home = fetch("%s/?read=%d" % (base, next(_read_numbers)), timeout)
    except NoReply:
        home = None
    return {"kind": "home page" if body == home else "other content"}


# Reading the log of a stopped deploy


def sort_parts(log):
    """What a deploy log shows for each part, by the plan's section "Reading the log of a stopped deploy"."""
    if log is None:
        return dict.fromkeys(PARTS, NOT_NAMED)
    lines = [re.sub(r"\x1b\[[0-9;]*m", "", line).strip() for line in log.splitlines()]
    errors = [n for n, line in enumerate(lines) if line.startswith("Error:")]
    # The tool ended with its own error line if it logged no progress after it.
    ended = bool(errors) and not any(re.match(r"(i|\u2714|===)\s", line) for line in lines[errors[-1]:])

    def seen(pattern):
        return any(re.search(pattern, line) for line in lines)

    def part(out, nothing, begun):
        if seen(out):
            return OUT
        if seen(nothing):
            return NOTHING
        return NOT_OUT if ended and not seen(begun) else NOT_NAMED

    return {
        "function": part(r"functions\[.+\] Successful ", r"functions\[.+\] Skipped ",
                         r"functions: (updating|creating) "),
        "pages": part(r"hosting\[.+\]: release complete", r"hosting\[.+\]: Skipped ",
                      r"hosting\[.+\]: releasing new version"),
    }


def judge_stopped(parts):
    """The state that a stopped deploy gives, from what its log shows for each part."""
    shown = set(parts.values())
    if NOT_NAMED in shown:
        return UNCERTAIN
    if OUT in shown:
        return PARTIAL if NOT_OUT in shown else UNCERTAIN
    return FAILED


# Runs


def run_key(run):
    """Which run this is, among those under way. A merge starts one run of its commit. A commit has one recovery run
    at a time, by start condition 2. Two runs of one commit that someone asked for are not told apart."""
    return run["commit"], run.get("started_by", "merge")


# Lines


def make_line(state, rule, texts, detail="", finished=False):
    """texts: (the plan's wording, values for the words in parentheses) pairs."""
    filled = []
    for template, values in texts:
        for value in values:
            template = re.sub(r"\([a-z]+\)", lambda _match, v=value: v, template, count=1)
        filled.append(template)
    return {"state": state, "rule": rule, "lines": filled, "templates": [t for t, _values in texts],
            "detail": detail, "finished": finished}


def delivered_line(served, rule="Delivered"):
    line = make_line(DELIVERED, rule, [("Delivered: the site serves (commit)", [served])], finished=True)
    return {**line, "served": served}


def failed_line(step):
    return make_line(FAILED, "Failed", [("Not delivered: failed at (step)", [step]),
                                        ("production unchanged by this run", [])])


def uncertain_line(unknown, finished):
    return make_line(UNCERTAIN, "Uncertain", [("Uncertain: not claimed as delivered", [])], unknown, finished)


class Ledger:
    """The records after each event of one case.

    stage(what) returns the base URL to read when the site is in the state that
    the event describes. run_deploy(step) returns the deploy step's log text.
    """

    def __init__(self, scenario, case, stage, run_deploy, timeout=10, attempts=2):
        self.parents = scenario["commits"]
        self.names = {commit_id(name): name for name in self.parents}
        self.reverted_by = scenario.get("reverted_by", {})
        self.recorded = case.get("last_recorded_delivery")
        self.stage, self.run_deploy, self.timeout, self.attempts = stage, run_deploy, timeout, attempts
        self.now = 0                 # number of the event
        self.clock = 0               # minutes since the scenario began
        self.switched_on = True
        self.main = []               # commits in the order they landed
        self.lag_start = {}
        self.first_served = {}       # commit: the first read that showed the site serving it
        self.lags = {}
        self.lines = {}              # commit: its newest line
        self.line_run = {}           # commit: event number of the run that wrote its line
        self.undecided = {}          # commit: what point 9 leaves open
        self.stopped_uncertain = {}  # commit: whether its newest run that was not skipped stopped as uncertain
        self.handed_over = set()     # commits whose recovery run was skipped because of a newer commit
        self.under_way = {}          # run that has not ended, as run_key names it: whether its deploy has finished
        self.deployed = {}           # commit: event number of its last finished deploy
        self.latest_deployed = 0     # event number of the last finished deploy of what was then the latest main
        self.due = {}                # commit: {kind of recovery: why it is due}
        self.started = []            # recoveries that the fixture says were started
        self.site = None             # the newest status about the site
        self.report = None           # a read told only to whoever asked
        self.run_summaries = []      # every run's own line, and whether it also went on the commit
        self.rules = {}              # commit: plan rows applied, in order
        self.reads = []

    # git history

    def contains(self, commit, other):
        """A commit that git does not know has no parents here, so it contains nothing but itself."""
        return commit == other or any(self.contains(parent, other) for parent in self.parents.get(commit, ()))

    def is_reverted_in(self, commit, served):
        reverter = self.reverted_by.get(commit)
        return reverter is not None and self.contains(served, reverter)

    # events

    def apply(self, event):
        self.now += 1
        self.clock = event.get("at", self.clock)
        for kind in ("merge", "switch", "start", "deploy_end", "run", "read"):
            if kind in event:
                getattr(self, "on_" + kind)(event[kind])
                return kind
        raise FixtureError("unknown event: %s" % event)

    def on_merge(self, commit):
        self.main.append(commit)
        self.under_way[run_key({"commit": commit})] = False
        self.lag_start[commit] = self.clock

    def on_switch(self, value):
        self.switched_on = value == "on"
        for commit, due in self.due.items():
            if self.switched_on and CATCH_UP in due:
                self.note(commit, "Switched back on")

    def on_start(self, start):
        """The delivery agent starts a recovery. The rules must have called for it."""
        decision = self.recovery(start["for"])
        if not decision["starts"]:
            raise FixtureError("the plan starts no recovery here: %s" % decision["why"])
        self.started.append({"recovery": decision["recovery"], "at_event": self.now})
        self.under_way[run_key({"commit": self.main[-1], "started_by": "recovery"})] = False

    def on_deploy_end(self, run):
        """The deploy step of a run finished without error before the run ends. Without this event, both end at once.
        A run that someone asked for is under way from this event on, because no earlier event tells of it."""
        self.under_way[run_key(run)] = True
        self.record_deploy(run["commit"])

    def record_deploy(self, commit):
        self.deployed[commit] = self.now
        if commit == self.main[-1]:  # as the deploy ends
            self.latest_deployed = self.now

    def on_run(self, run):
        commit = run["commit"]
        line, read = self.judge_run(run)
        self.under_way.pop(run_key(run), None)  # another run of the same commit can still be under way
        if run.get("before_records"):
            self.lag_start.pop(commit, None)
            self.note(commit, "Before the revision file")
            return
        previous = self.lines.get(commit)
        recorded = previous is not None and previous["state"] in (DELIVERED, UNCERTAIN)
        skipped = line["state"] in (OFF, SUPERSEDED)
        kept = previous is not None and (skipped or previous["state"] == DELIVERED
                                         or (previous["state"] == UNCERTAIN and not line["finished"]))
        self.run_summaries.append({"commit": commit, "state": line["state"], "lines": line["lines"],
                                   "templates": line["templates"], "detail": line["detail"], "on_commit": not kept})
        if kept:
            self.note(commit, "Later run of a recorded commit" if recorded else line["rule"])
        else:
            self.set_line(commit, line)
            self.line_run[commit] = self.now
            self.settle_by_recorded_delivery(commit)
        if not skipped:
            self.stopped_uncertain[commit] = line["state"] == UNCERTAIN and not line["finished"]
        self.bring_recovery(commit, line["state"], run)
        if read:
            self.after_read(read, own=commit, confirmed=line["state"] == DELIVERED)
        self.write_lags()  # also after a run that made no read

    def bring_recovery(self, commit, state, run):
        """What a run's own outcome makes due. A line that stays on the commit does not hold it back."""
        if state == OFF:
            self.make_due(commit, CATCH_UP, run)
        elif state == SUPERSEDED:
            if run.get("started_by") == "recovery":
                self.hand_over()
        else:
            self.due.get(commit, {}).pop(REDEPLOY, None)
            delivered = self.lines[commit]["state"] == DELIVERED
            if state in (FAILED, PARTIAL, WAITING) and not delivered:
                self.make_due(commit, REDEPLOY, run)

    def hand_over(self):
        """A skipped recovery run is not started again, for any commit that its one deploy was to serve."""
        began = self.started[-1]["at_event"] if self.started else self.now
        for commit, due in self.due.items():
            served = [kind for kind in due if due[kind]["at_event"] < began]
            for kind in served:
                del due[kind]
            if served:
                self.handed_over.add(commit)

    def on_read(self, read_event):
        read = self.read_site(read_event)
        self.after_read(read, just_deployed=read_event.get("after_deploy_of"))

    # judging a run

    def judge_run(self, run):
        """The line that this run's own outcome gives, and the read of its own check, if any."""
        commit = run["commit"]
        checks, job = run["checks"], run.get("deploy_job")
        if checks["conclusion"] != "success":
            return failed_line(checks["step"]), None
        if job is None:
            if self.switched_on:
                raise FixtureError("the deploy job did not start although the checks passed and the switch was on")
            return make_line(OFF, "Switched off", [
                ("Not delivered: its deploy was skipped while deploys were switched off", [])]), None
        superseded = make_line(SUPERSEDED, "Superseded", [
            ("Not delivered by this run: a newer commit carries it", [])])
        if not job["steps"]:
            if job["conclusion"] != "cancelled":
                raise FixtureError("a deploy job without steps must have been cancelled")
            if self.main[-1] != commit:
                return superseded, None
            return make_line(WAITING, "Cancelled while waiting, newest change", [
                ("Not delivered: cancelled while waiting", [])]), None
        for step in job["steps"]:
            if step["name"] == SKIP_STEP and step.get("newer_commit_on_main"):
                return superseded, None
            if step["name"] == DEPLOY_STEP:
                log = self.run_deploy(step)
                if step["conclusion"] == "success":
                    if not self.under_way.get(run_key(run)):
                        self.record_deploy(commit)
                    return self.own_check(run)
                return self.judge_stopped_step(log), None
            if step["conclusion"] != "success":
                return failed_line(step["name"]), None
        raise FixtureError("the deploy job ended without a reason")

    def judge_stopped_step(self, log):
        parts = sort_parts(log)
        state = judge_stopped(parts)
        shown = "; ".join("%s: %s" % (part, parts[part]) for part in PARTS)
        if state == FAILED:
            return failed_line(DEPLOY_STEP)
        if state == PARTIAL:
            out = [part for part in PARTS if parts[part] == OUT]
            rest = [part for part in PARTS if parts[part] != OUT]
            return make_line(PARTIAL, "Partial", [
                ("Partial: (part) released, (part) not, for this commit", [out[0], rest[0]])])
        return uncertain_line("the deploy step stopped, and its log shows " + shown, finished=False)

    def own_check(self, run):
        check, commit = run["own_check"], run["commit"]
        if check.get("did_not_run"):
            return uncertain_line("the run's own check could not run", finished=True), None
        read = self.read_site(check, until=commit)
        served = read.get("commit")
        if served and self.contains(served, commit):
            return delivered_line(served), read
        return uncertain_line("the run's own check got " + describe(read), finished=True), read

    def read_site(self, event, until=None):
        """A later read is one attempt. The run's own check tries again until it reads what it needs."""
        base_url = self.stage(event)
        for _attempt in range(self.attempts if until else 1):
            read = read_revision(base_url, self.timeout)
            if read["kind"] == "commit":  # an id that is not in this history is still a read
                read["commit"] = self.names.get(read["id"], read["id"])
            if until and read.get("commit") and self.contains(read["commit"], until):
                break
        self.reads.append({"event": self.now, "got": describe(read)})
        return read

    # what a read changes

    def after_read(self, read, own=None, just_deployed=None, confirmed=False):
        """own is the commit whose run made the read, and confirmed says whether that read confirmed its deploy."""
        served, recorded, new = read.get("commit"), self.recorded, []
        if confirmed:
            new.append(own)
        if served:
            self.see_served(served, own)
            for commit in self.uncertain():
                if commit != own and self.lines[commit]["finished"] and self.contains(served, commit):
                    new += self.settle_delivered(commit, served)
            # A later deploy that contains an uncertain commit is now recorded as delivered.
            for commit in self.uncertain():
                new += self.settle_by_recorded_delivery(commit)
            if not own:
                self.settle_not_delivered(served, just_deployed)
        if new:  # the newest on main: a starting value that is not on this main is older than all of it
            self.recorded = max(filter(None, [recorded, *new]),
                                key=lambda commit: self.main.index(commit) if commit in self.main else -1)
        self.write_lags()
        self.write_site(read, recorded, bool(own), bool(new))

    def uncertain(self):
        return [commit for commit in self.main if self.lines.get(commit, {}).get("state") == UNCERTAIN]

    def is_later_deploy_of(self, later, commit):
        """Whether later contains commit and its deploy finished. That deploy came after commit's, whichever run ended
        first: a deploy is skipped once a newer commit is on main."""
        return later != commit and self.contains(later, commit) and self.lines[later]["finished"]

    def settle_by_recorded_delivery(self, commit):
        """A later delivery settles an uncertain commit, whichever line came first. Both lines name one commit."""
        carrier, _is_open = self.carried_by(commit)
        if carrier and self.lines[commit]["state"] == UNCERTAIN:
            return self.settle_delivered(commit, self.lines[carrier]["served"])
        return []

    def settle_delivered(self, commit, served):
        if self.is_reverted_in(commit, served):
            return []  # point 9: see carried_by
        self.set_line(commit, delivered_line(served, "Uncertain, settled as delivered"))
        return [commit]

    def settle_not_delivered(self, served, just_deployed):
        """Only for commits that the served one does not contain, and never for the commit just deployed."""
        rule = "Uncertain, settled as not delivered"
        for commit in reversed(self.uncertain()):  # newest first: a stopped deploy follows a later one
            if commit == just_deployed or self.contains(served, commit):
                continue
            if self.lines[commit]["finished"] or any(
                    self.lines.get(later, {}).get("state") == NOT_DELIVERED and self.is_later_deploy_of(later, commit)
                    for later in self.main):
                cause = self.due.get(commit, {}).get(REDEPLOY, {}).get("cause", {})
                self.set_line(commit, make_line(NOT_DELIVERED, rule, [("Not delivered", [])],
                                                "the site serves %s" % served, self.lines[commit]["finished"]))
                self.make_due(commit, REDEPLOY, {"cause": cause})

    def see_served(self, served, own):
        """Keep the first read that showed each commit served. It ends the lag, whenever that is written."""
        for commit in self.main:
            if self.contains(served, commit) and not self.is_reverted_in(commit, served):
                self.first_served.setdefault(commit, {
                    "at": self.clock, "ended_by": "the run's own check" if own else "a later read"})

    def write_lags(self):
        """A lag for each change that now counts as delivered for the first time."""
        for commit in self.main:
            if commit in self.lags or commit not in self.lag_start or commit not in self.first_served:
                continue
            by_own_line = self.lines.get(commit, {}).get("state") == DELIVERED
            carrier, is_open = self.carried_by(commit)
            if not by_own_line and (carrier is None or is_open):
                continue
            read = self.first_served[commit]
            self.lags[commit] = {"minutes": read["at"] - self.lag_start[commit], "carried": not by_own_line,
                                 "ended_by": read["ended_by"]}
            if not by_own_line:
                self.note(commit, "Lag of a carried change")

    def write_site(self, read, recorded, own, new):
        served = read.get("commit")
        if recorded is None and not new:
            if not own:
                self.report = "the site serves %s" % served if served else (
                    "no revision file" if read["kind"] == "home page" else "Site not read: " + reason(read))
            return
        if served and (recorded is None or self.contains(served, recorded)):
            site = make_line("Nothing differs", None, [], "the site serves %s" % served)
        elif served:
            site = make_line("Site differs", "Site differs", [
                ("Differs: the site serves (commit), last recorded delivery was (commit)", [served, recorded])])
        elif read["kind"] == "home page":
            site = make_line("Site differs", "Site differs", [("no revision file", [])])
        elif own:
            return  # the plan writes "Site not read" for later reads only
        else:
            site = make_line("Site not read", "Site not read", [("Site not read: (reason)", [reason(read)])])
        self.site = site

    # lines and recoveries

    def note(self, commit, rule):
        rules = self.rules.setdefault(commit, [])
        if rule not in rules:
            rules.append(rule)

    def set_line(self, commit, line):
        self.lines[commit] = line
        self.handed_over.discard(commit)
        self.note(commit, line["rule"])
        self.due.get(commit, {}).pop(REDEPLOY, None)

    def make_due(self, commit, kind, run):
        """A redeploy counts from the run that gave the commit its line, and a catch-up from the skipped run."""
        since = self.line_run.get(commit, self.now) if kind == REDEPLOY else self.now
        self.due.setdefault(commit, {})[kind] = {"since": since, "at_event": self.now, "cause": run.get("cause", {})}

    def recovery(self, commit):
        """What the delivery agent does now on account of this commit, with every reason that holds."""

        def answer(recovery, starts, reasons):
            return {"recovery": recovery, "starts": starts, "reasons": reasons, "why": "; ".join(reasons)}

        due = self.due.get(commit, {})
        if not due:
            return answer(NONE, False, [self.why_nothing_is_due(commit)])
        latest = self.main[-1]
        cancelled = {kind: self.why_cancelled(commit, kind) for kind in due}
        is_open = {kind for kind in due if not cancelled[kind]}
        waits = []    # these hold back a recovery that is due
        if not self.switched_on:
            waits.append("deploys are switched off")
        # Every recovery deploys the latest main, so what its own runs still need counts too.
        causes = [due[kind]["cause"] for kind in is_open or due]
        causes += [entry["cause"] for entry in self.due.get(latest, {}).values()]
        if any(cause.get("checks_still_fail") for cause in causes):
            waits.append("a fix comes first: the checks still fail")
        if any(cause.get("change_at_fault") for cause in causes):
            waits.append("a fix comes first: the change caused the failure")
        if any(commit == latest for commit, _started_by in self.under_way):
            waits.append("a run of the latest main is under way")
        held = self.is_held(latest)
        if held:
            waits.append("the latest main is uncertain after a stopped deploy")
        if not is_open:
            settled = [reason for reasons in cancelled.values() for reason in reasons]
            return answer(NONE, False, list(dict.fromkeys(settled)) + waits)
        called_for = ["a catch-up is due" if kind == CATCH_UP else "a redeploy is due"
                      for kind in (REDEPLOY, CATCH_UP) if kind in is_open]
        if held:  # the plan names no recovery while this lasts
            return answer(NONE, False, called_for + waits)
        if REDEPLOY not in is_open:
            # The plan names no recovery while switched off, and the catch-up once deploys are back on.
            return answer(CATCH_UP if self.switched_on else NONE, not waits, called_for + waits)
        return answer(REDEPLOY, not waits, called_for + waits)

    def why_cancelled(self, commit, kind):
        """What leaves nothing to start for one kind of recovery. A delivery of the commit cancels only a redeploy."""
        latest, since, reasons = self.main[-1], self.due[commit][kind]["since"], []
        if self.deployed.get(latest, 0) > since:
            reasons.append("a run of the latest main has deployed it since")
        elif kind == CATCH_UP and self.latest_deployed > since:
            reasons.append("a deploy of what was then the latest main has finished since the skip")
        if kind == REDEPLOY:
            if commit != latest and self.lines.get(commit, {}).get("state") == DELIVERED:
                reasons.append("the commit is already recorded as delivered")
            if self.carried_by(commit)[0]:
                reasons.append("a later commit that contains it is recorded as delivered")
        if self.lines.get(latest, {}).get("state") == DELIVERED:
            reasons.append("the latest main is already recorded as delivered")
        return reasons

    def is_held(self, latest):
        """Whether nothing starts for any commit: the latest main is uncertain after a stopped deploy."""
        return self.lines.get(latest, {}).get("state") == UNCERTAIN and self.stopped_uncertain.get(latest, False)

    def why_nothing_is_due(self, commit):
        if commit in self.handed_over:
            return "its recovery run was skipped, and the newer commit's own line decides what follows"
        return {UNCERTAIN: "none while that deploy is uncertain",
                SUPERSEDED: "the newer commit's own line decides what follows",
                }.get(self.lines.get(commit, {}).get("state"), "nothing calls for one")

    def carried_by(self, commit):
        """The later delivered commit that contains this one, and whether point 9 leaves that open: it does if every
        such commit's line names a commit that contains the revert."""
        line = self.lines.get(commit)
        if line is None or line["state"] == DELIVERED:
            return None, False
        carriers = [later for later in self.main[self.main.index(commit) + 1:]
                    if self.lines.get(later, {}).get("state") == DELIVERED and self.contains(later, commit)]
        for later in carriers:
            if not self.is_reverted_in(commit, self.lines[later]["served"]):
                return later, False
        return (carriers[0], True) if carriers else (None, False)

    def record(self, commit):
        """The record of one commit as it stands."""
        line = self.lines.get(commit) or make_line(NO_RECORD, None, [])
        carrier, is_open = self.carried_by(commit)
        state, detail, rules = line["state"], line["detail"], list(self.rules.get(commit, []))
        if is_open:
            state = UNDECIDED
            detail = "; ".join(filter(None, [detail, "point 9 of the plan: %s reverts this change and is delivered, "
                                             "so whether it counts as delivered is open" % self.reverted_by[commit]]))
            rules.append("Reverted change")
        elif carrier:
            state += ", delivered by a later commit (%s)" % carrier
            if line["state"] != SUPERSEDED:
                rules.append("Earlier line, later delivery")
        return {"lines": line["lines"], "templates": line["templates"], "detail": detail, "state": state,
                "rules": rules, "lag": self.lags.get(commit)}


def reason(read):
    return read.get("reason", "the reply is neither a commit id nor the home page")


def describe(read):
    if read["kind"] == "commit":
        return "commit %s" % read["commit"]
    if read["kind"] == "no reply":
        return "no usable reply (%s)" % read["reason"]
    return "the home page" if read["kind"] == "home page" else "content that is not a revision file"


def classify_case(scenario, case, stage, run_deploy, timeout=10):
    """The row of one case: what the records say after its last event."""
    ledger = Ledger(scenario, case, stage, run_deploy, timeout)
    subject = scenario.get("subject", "A")
    trace = []
    for event in case["timeline"]:
        kind = ledger.apply(event)
        decision = ledger.recovery(subject)
        trace.append({"event": kind, "lines": ledger.record(subject)["lines"], "recovery": decision["recovery"],
                      "starts": decision["starts"], "reasons": decision["reasons"]})
    row = {"id": scenario["id"], "extra": scenario.get("extra", False),
           "variant": case.get("variant"), "case": case.get("case", ""), "subject": subject}
    row.update(ledger.record(subject))
    row.update(ledger.recovery(subject))
    site = ledger.site
    if site and site["rule"]:
        row["rules"].append(site["rule"])
        row["state"] += "; " + site["state"].lower()
    row["site"] = {key: site[key] for key in ("lines", "templates", "detail")} if site else None
    row["started_earlier"] = [entry["recovery"] for entry in ledger.started]
    row["others"] = {commit: {**ledger.record(commit), **ledger.recovery(commit)} for commit in ledger.main
                     if commit != subject and commit in ledger.lines}
    row["run_summaries"], row["report"] = ledger.run_summaries, ledger.report
    row["reads"], row["trace"] = ledger.reads, trace
    return row


def load_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)
