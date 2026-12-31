#!/usr/bin/env python3
"""Daily read of the required checks on every owned repository's default branch.

Read-only: GraphQL queries and REST GET requests through the `gh` login on the
host. It writes only to the state folder it is given. See README.md.
"""

import argparse
import contextlib
import datetime
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.parse

RED = {"failure", "timed_out", "startup_failure"}
GREEN = {"success", "neutral", "skipped"}
STATUS_RED = {"failure", "error"}
STATUS_GREEN = {"success"}
QUOTA_FLOOR = 1000
SUITE_LIMIT = 1000  # the check-runs list covers only this many of a commit's newest check suites
RESEND_AFTER = datetime.timedelta(hours=20)
GH_TIMEOUT_SECONDS = 120
# What an unexpected reply shape raises; each read boundary turns it into one error.
SHAPE_ERRORS = (LookupError, TypeError, ValueError, AttributeError)

LOGIN_QUERY = "query { viewer { login databaseId } }"
LOGIN_CHANGED = "the gh login changed during the scan, so no saved item is offered"

INVENTORY_QUERY = """
query($cursor: String) {
  viewer {
    login
    databaseId
    repositories(first: 50, after: $cursor, ownerAffiliations: OWNER, isArchived: false) {
      pageInfo { hasNextPage endCursor }
      nodes {
        nameWithOwner
        isPrivate
        defaultBranchRef {
          name
          target { ... on Commit { oid } }
          branchProtectionRule { requiredStatusCheckContexts }
        }
      }
    }
  }
}
"""


class WatchError(Exception):
    """A failure that goes to whoever reads the script's output."""


class NotFound(WatchError):
    """GitHub answered 404."""


class LoginError(WatchError):
    """The scan cannot tell which login it runs as, so it offers and saves nothing."""


class Gh:
    """The only place that talks to GitHub. Tests replace it."""

    def _run(self, args, label):
        try:
            proc = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=GH_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            raise WatchError("%s timed out after %ds" % (label, GH_TIMEOUT_SECONDS))
        except OSError as error:
            raise WatchError("%s could not run gh: %s" % (label, error))
        if proc.returncode != 0:
            text = "%s failed: %s" % (label, proc.stderr.strip()[:300])
            raise (NotFound if "HTTP 404" in proc.stderr else WatchError)(text)
        return proc.stdout

    def _json(self, args, label):
        try:
            return json.loads(self._run(args, label))
        except ValueError as error:
            raise WatchError("%s returned unreadable data: %s" % (label, error))

    def rest(self, path):
        return self._json(["api", path], path)

    def rest_pages(self, path):
        return self._json(["api", "--paginate", "--slurp", path], path)

    def graphql(self, query, cursor=None):
        args = ["api", "graphql", "-f", "query=" + query]
        if cursor is not None:
            args += ["-f", "cursor=" + cursor]
        return self._json(args, "graphql")


def now_utc():
    return datetime.datetime.now(datetime.timezone.utc)


def stamp(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_stamp(text):
    return datetime.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)


def read_exclusions(path):
    """One repository per line, as `owner/name` or `name`, in any case; `#` starts a comment."""
    names = set()
    if not path:
        return names
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.split("#", 1)[0].strip().lower()
                if line:
                    names.add(line)
    except (OSError, ValueError) as error:
        raise WatchError("exclusion file unreadable: %s" % error)
    return names


def is_excluded(full_name, exclusions):
    full = full_name.lower()
    return full in exclusions or full.rsplit("/", 1)[-1] in exclusions


def viewer_login(viewer):
    """The login a GraphQL reply names as its viewer, as the two fields an entry records."""
    name, account = viewer["login"], viewer["databaseId"]
    if not isinstance(name, str) or not name or isinstance(account, bool) or not isinstance(account, int):
        raise ValueError("reply without a login name and an account id")
    return {"login": name, "login_id": account}


def read_login(gh):
    """The login `gh` runs as. It costs no core request, so a scan reads it before the quota check and after its reads."""
    try:
        return viewer_login(gh.graphql(LOGIN_QUERY)["data"]["viewer"])
    except (WatchError,) + SHAPE_ERRORS as error:
        raise LoginError("login unreadable, so no saved item is offered: %s" % error)


def confirm_login(gh, login):
    """Read the login again and fail if `gh` no longer answers as `login`."""
    if read_login(gh) != login:
        raise LoginError(LOGIN_CHANGED)


def is_own(entry, login):
    """Whether this login made the entry. An entry that records no login, as none did at first, is not its own.

    The name and the account id must both match: a name can be changed, and then taken by another account.
    """
    return entry.get("login") == login["login"] and entry.get("login_id") == login["login_id"]


def check_quota(gh):
    remaining = gh.rest("rate_limit")["resources"]["core"]["remaining"]
    if remaining < QUOTA_FLOOR:
        raise WatchError("GitHub core quota is %d, below the floor of %d; only the login was read" % (
            remaining, QUOTA_FLOOR))


def required_checks(gh, node):
    """(required check names, whether the rules were readable): classic protection plus the rules in force."""
    branch_ref = node["defaultBranchRef"]
    required = set()
    rule = branch_ref.get("branchProtectionRule")
    if rule:
        required.update(rule.get("requiredStatusCheckContexts") or [])
    quoted = urllib.parse.quote(branch_ref["name"], safe="")
    readable = True
    try:
        pages = gh.rest_pages("repos/%s/rules/branches/%s?per_page=100" % (node["nameWithOwner"], quoted))
    except NotFound:
        pages, readable = [], False  # no rules to count, and its open items must stay offered
    for item in (rule for page in pages for rule in page):
        if item.get("type") == "required_status_checks":
            for check in item["parameters"].get("required_status_checks", []):
                required.add(check["context"])
    return required, readable


def empty_inventory():
    return {"covered": [], "excluded": [], "unread": [], "seen": [], "private": {}, "errors": [], "complete": False}


def inventory(gh, exclusions, login):
    """Read the owner's repositories. Returns a dict:

    covered: repositories with required checks in force; unread: names whose rules could not be read;
    seen: every name listed; private: whether each listed name is private; excluded: names left out by
    the exclusion list; errors; and `complete`, false when a GraphQL page failed (what was read before
    it is still returned).

    Every page names the login it lists. A page that names another login than `login` raises LoginError,
    whatever its repository data: the login is compared before that data is read.
    """
    inv = empty_inventory()
    cursor = None
    unidentified = False
    while True:
        try:
            viewer = gh.graphql(INVENTORY_QUERY, cursor=cursor)["data"]["viewer"]
            if viewer_login(viewer) != login:
                # These are another login's repositories: read on, and they would be saved and offered as this one's.
                # Compared first, so that a page with unreadable repository data cannot pass as a failed page.
                raise LoginError(LOGIN_CHANGED)
            data = viewer["repositories"]
            nodes, more, cursor_next = list(data["nodes"]), data["pageInfo"]["hasNextPage"], data["pageInfo"]["endCursor"]
        except LoginError:
            raise
        except (WatchError,) + SHAPE_ERRORS as error:
            inv["errors"].append("inventory: %s" % error)
            return inv
        if more and not cursor_next:
            inv["errors"].append("inventory: GitHub reported another page without a cursor")
            return inv
        for node in nodes:
            name = None
            try:
                name = node["nameWithOwner"]
                if not isinstance(name, str):
                    name = None
                    raise TypeError("repository without a name")
                inv["seen"].append(name)
                inv["private"][name] = node["isPrivate"]
                branch_ref = node["defaultBranchRef"]
                if not branch_ref:
                    continue
                if is_excluded(name, exclusions):
                    inv["excluded"].append(name)
                    continue
                required, readable = required_checks(gh, node)
                if not readable:
                    inv["unread"].append(name)
                if required:
                    inv["covered"].append({
                        "repo": name,
                        "private": node["isPrivate"],
                        "branch": branch_ref["name"],
                        "sha": branch_ref["target"]["oid"],
                        "required": sorted(required),
                    })
            except (WatchError,) + SHAPE_ERRORS as error:
                if name:
                    inv["unread"].append(name)
                else:
                    unidentified = True  # it may have held open items, so the inventory is not complete
                inv["errors"].append("%s: %s" % (name or "inventory node", error))
        if not more:
            inv["complete"] = not unidentified
            return inv
        cursor = cursor_next


def safe_url(url):
    """A status link is whatever its poster chose: print it only if it is a plain https URL on one line."""
    plain = isinstance(url, str) and url.isascii() and url.isprintable() and " " not in url
    return url if plain and url.startswith("https://") else "(no link)"


def observe(gh, repo):
    """Per required check with a completed red or green result:
    {"red", "first_red", "latest", "last_green"}.

    Never the commit status rollup: it leaves out scheduled runs. The latest
    completed result (time, then id) decides red or green; `first_red` is the
    result right after the last green at this head, which is red whenever the
    latest is red. A check with no such result has no entry.
    """
    name, sha = repo["repo"], repo["sha"]
    found = {}
    for page in gh.rest_pages("repos/%s/commits/%s/check-runs?per_page=100&filter=all" % (name, sha)):
        for run in page["check_runs"]:
            if run["name"] not in repo["required"] or run["status"] != "completed":
                continue
            conclusion = run["conclusion"]
            if conclusion in RED or conclusion in GREEN:
                found.setdefault(run["name"], []).append({
                    "red": conclusion in RED,
                    "at": run["completed_at"],
                    "order": run["id"],
                    "run_id": str(run["id"]),
                    "url": run["html_url"],
                })
    # Read after the runs, so a suite added while they were read is counted.
    suites = gh.rest("repos/%s/commits/%s/check-suites?per_page=1" % (name, sha))["total_count"]
    if suites > SUITE_LIMIT:
        raise WatchError("the head has %d check suites and GitHub lists check runs from only the newest %d" % (
            suites, SUITE_LIMIT))
    missing = [check for check in repo["required"] if check not in found]
    if missing:
        for page in gh.rest_pages("repos/%s/commits/%s/statuses?per_page=100" % (name, sha)):
            for status in page:
                if status["context"] in missing and (status["state"] in STATUS_RED or status["state"] in STATUS_GREEN):
                    found.setdefault(status["context"], []).append({
                        "red": status["state"] in STATUS_RED,
                        "at": status["created_at"],
                        "order": status["id"],
                        "run_id": "status-%s" % status["id"],
                        "url": safe_url(status.get("target_url")),
                    })
    results = {}
    for check, items in found.items():
        items.sort(key=lambda item: (item["at"], item["order"]))
        last_green = max((i for i, item in enumerate(items) if not item["red"]), default=-1)
        after = items[last_green + 1:]  # everything after the last green, in time order
        results[check] = {
            "red": items[-1]["red"],
            "first_red": after[0] if after else None,
            "latest": items[-1],
            "last_green": (items[last_green]["at"], items[last_green]["order"]) if last_green >= 0 else None,
        }
    return results


def run_event(gh, repo, observation):
    url = observation["url"]
    match = re.search(r"/actions/runs/(\d+)", url) if isinstance(url, str) else None
    if not match:
        return "unknown"
    try:
        return gh.rest("repos/%s/actions/runs/%s" % (repo, match.group(1)))["event"]
    except (WatchError,) + SHAPE_ERRORS:
        return "unknown"  # a failed event read is not an error: the item and its link still go out


def entry_id(state, repo, check, run_id):
    """An id no other entry has: the same red run can start a second entry when the branch returns to its commit."""
    base = text = "%s\n%s\n%s" % (repo, check, run_id)
    count = 1
    while True:
        ident = "dbw-" + hashlib.sha256(text.encode()).hexdigest()[:12]
        if find_entry(state, ident) is None:
            return ident
        count += 1
        text = "%s\n%d" % (base, count)


def empty_state():
    return {"entries": {}, "history": []}


def load_state(state_dir):
    state = empty_state()
    if state_dir:
        try:
            with open("%s/ledger.json" % state_dir, encoding="utf-8") as handle:
                loaded = json.load(handle)
            if not isinstance(loaded, dict) or not isinstance(loaded.get("entries", {}), dict):
                raise ValueError("not a ledger")
            state.update(loaded)
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as error:
            raise WatchError("ledger unreadable: %s" % error)
    return state


def save_state(state_dir, state):
    path = "%s/ledger.json" % state_dir
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(state, handle, indent=2, sort_keys=True)
        handle.write("\n")
    os.replace(tmp, path)


def own_key(state, login, repo, check):
    """The ledger key of this login's open entry for the check on the repository's default branch, or None.

    The entry's fields decide, not its key. An entry is filed under its id, so that a new one never takes the
    place of another entry for the same check; the ledger may also hold older entries filed under `repo::check`.
    """
    for key, entry in state["entries"].items():
        if (is_own(entry, login) and entry["repo"] == repo["repo"] and entry["check"] == check
                and entry["branch"] == repo["branch"]):
            return key
    return None


def print_order(entry):
    """Items print by repository and check, as the `repo::check` keys ordered them, then by branch and id."""
    return "%s::%s" % (entry["repo"], entry["check"]), entry["branch"], entry["id"]


@contextlib.contextmanager
def locked(state_dir):
    """One writer at a time: scan, mark-sent and ack all load and save the ledger under this lock."""
    try:
        handle = open("%s/.lock" % state_dir, "w")
    except OSError as error:
        raise WatchError("state folder unusable: %s" % error)
    with handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def close_entry(state, key, closed_at):
    entry = state["entries"].pop(key)
    entry["closed_at"] = closed_at
    state["history"].append(entry)


def update_ledger(gh, state, repo, moment, login):
    """Apply one repository's observations. Returns (new ids, required checks with no result).

    Only this login's entries raised on the repository's present default branch are read, closed or added
    to. Any other entry for the same check, whether another login's, one with no login, or one raised on a
    former default branch, is left as it is, and a red check gets a new entry beside it.
    """
    results = observe(gh, repo)
    new_ids = []
    for check, seen in sorted(results.items()):
        key = own_key(state, login, repo, check)
        entry = state["entries"].get(key)
        if entry and not seen["red"]:
            close_entry(state, key, seen["latest"]["at"])  # the head is green
            entry = None
        elif entry and seen["last_green"] and seen["last_green"] > (entry["red_at"], entry["red_order"]):
            close_entry(state, key, seen["last_green"][0])  # green, then a new red, at this head
            entry = None
        if not seen["red"] or entry:
            continue
        first = seen["first_red"]
        ident = entry_id(state, repo["repo"], check, first["run_id"])
        state["entries"][ident] = {
            "id": ident,
            "login": login["login"],
            "login_id": login["login_id"],
            "repo": repo["repo"],
            "private": repo["private"],
            "check": check,
            "branch": repo["branch"],
            "run_url": first["url"],
            "red_at": first["at"],
            "red_order": first["order"],
            "commit": repo["sha"],
            "event": run_event(gh, repo["repo"], first),
            "delivery": "pending",
            "found_at": stamp(moment),
        }
        new_ids.append(ident)
    return new_ids, [check for check in repo["required"] if check not in results]


def offered(state, moment, covered, unread, complete, exclusions, login):
    """This login's open entries that need sending: still in coverage, or whose repository could not be read.

    An entry is in coverage while its check is required on the default branch and that is the branch it was
    raised on. When the inventory is incomplete, every repository not excluded counts as unread. An entry
    that another login made, or that records no login, is never offered.
    """
    live = {(repo["repo"], repo["branch"], check) for repo in covered for check in repo["required"]}
    items = []
    for entry in sorted((entry for entry in state["entries"].values() if is_own(entry, login)), key=print_order):
        if is_excluded(entry["repo"], exclusions):
            continue
        if (entry["repo"], entry["branch"], entry["check"]) not in live and complete and entry["repo"] not in unread:
            continue
        if entry["delivery"] == "pending":
            items.append(entry)
        elif entry["delivery"] == "sent" and moment - parse_stamp(entry["last_sent_at"]) > RESEND_AFTER:
            items.append(entry)
    return items


def format_item(entry):
    lines = [
        "item: %s" % entry["id"],
        "repository: %s (%s)" % (entry["repo"], "private" if entry["private"] else "public"),
        "check: %s" % entry["check"],
        "branch: %s" % entry["branch"],
        "first red run: %s at %s" % (safe_url(entry["run_url"]), entry["red_at"]),
        "commit when found: %s" % entry["commit"],
        "run event: %s" % entry["event"],
        "delivery: %s" % entry["delivery"],
    ]
    return "\n".join(lines)


def write_log(state_dir, moment, repos, checks, new, offered_count, errors):
    with open("%s/run.log" % state_dir, "a", encoding="utf-8") as log:
        log.write("%s repos=%d checks=%d new=%d offered=%d errors=%d\n" % (
            stamp(moment), repos, checks, new, offered_count, errors))


def empty_summary():
    return {"covered": 0, "excluded": 0, "checks": 0, "missing": [], "new": 0, "read_repos": 0,
            "read_checks": 0, "unmatched": []}


def scan(args, gh, moment):
    """One round. Returns (items, summary, errors); writes the ledger unless a dry run."""
    summary = empty_summary()
    errors, inv = [], empty_inventory()
    try:
        state = load_state(args.state_dir)
        exclusions = read_exclusions(args.exclude_file)
        login = read_login(gh)  # before the quota check, so a quota stop still knows whose entries to offer
    except WatchError as error:
        # Without the ledger, the exclusion list or the login nothing can be sent safely.
        return [], summary, [str(error)]
    try:
        check_quota(gh)
        inv = inventory(gh, exclusions, login)
        errors += inv["errors"]
    except LoginError as error:
        return [], empty_summary(), [str(error)]  # before any entry was touched, and nothing is saved
    except (WatchError,) + SHAPE_ERRORS as error:
        errors.append(str(error))
    for entry in state["entries"].values():
        if is_own(entry, login) and entry["repo"] in inv["private"]:  # also when its rules could not be read
            entry["private"] = inv["private"][entry["repo"]]
    unread = set(inv["unread"])
    for repo in inv["covered"]:
        try:
            ids, absent = update_ledger(gh, state, repo, moment, login)
        except (WatchError,) + SHAPE_ERRORS as error:
            errors.append("%s: %s" % (repo["repo"], error))
            unread.add(repo["repo"])  # its open items stay offered, also one raised on a former default branch
            continue
        summary["read_repos"] += 1
        summary["read_checks"] += len(repo["required"])
        summary["new"] += len(ids)
        summary["missing"] += ["%s: %s" % (repo["repo"], check) for check in absent]
    try:
        confirm_login(gh, login)  # after every read, before anything is offered or saved
    except LoginError as error:
        return [], empty_summary(), [str(error)]
    items = offered(state, moment, inv["covered"], unread, inv["complete"], exclusions, login)
    summary.update(covered=len(inv["covered"]), excluded=len(inv["excluded"]),
                   checks=sum(len(r["required"]) for r in inv["covered"]))
    if inv["complete"]:
        summary["unmatched"] = sorted(name for name in exclusions
                                      if not any(is_excluded(seen, {name}) for seen in inv["seen"]))
    if not args.dry_run:
        save_state(args.state_dir, state)
    return items, summary, errors


def cmd_scan(args, gh, clock):
    moment = clock()
    if args.dry_run:
        items, summary, errors = scan(args, gh, moment)
    else:
        os.makedirs(args.state_dir, exist_ok=True)
        os.chmod(args.state_dir, 0o700)
        with locked(args.state_dir):
            items, summary, errors = scan(args, gh, moment)
            write_log(args.state_dir, moment, summary["read_repos"], summary["read_checks"], summary["new"],
                      len(items), len(errors))
    if items:
        print("\n\n".join(format_item(entry) for entry in items))
    if args.dry_run:
        sys.stderr.write("dry run: nothing written\n")
        sys.stderr.write("covered repositories: %d (excluded by file: %d), required checks: %d\n" % (
            summary["covered"], summary["excluded"], summary["checks"]))
        sys.stderr.write("required checks with no result on the default branch: %d\n" % len(summary["missing"]))
        for line in summary["missing"]:
            sys.stderr.write("  %s\n" % line)
        sys.stderr.write("items that would be offered: %d, new: %d\n" % (len(items), summary["new"]))
        for name in summary["unmatched"]:
            sys.stderr.write("exclusion matched no owned repository: %s\n" % name)
    for error in errors:
        sys.stderr.write("error: %s\n" % error)
    return 1 if errors else 0


def find_entry(state, ident):
    for entry in list(state["entries"].values()) + state["history"]:
        if entry["id"] == ident:
            return entry
    return None


def cmd_mark_sent(args, gh, clock):
    unknown = []
    with locked(args.state_dir):
        state = load_state(args.state_dir)
        for ident in args.ids:
            entry = find_entry(state, ident)
            if entry is None:
                unknown.append(ident)
            else:
                if entry["delivery"] != "acknowledged":
                    entry["delivery"] = "sent"
                entry["last_sent_at"] = stamp(clock())
                entry.setdefault("first_sent_at", entry["last_sent_at"])
        if len(unknown) < len(args.ids):
            save_state(args.state_dir, state)
    for ident in unknown:
        sys.stderr.write("error: no ledger entry with id %s\n" % ident)
    return 1 if unknown else 0


def cmd_ack(args, gh, clock):
    with locked(args.state_dir):
        state = load_state(args.state_dir)
        entry = find_entry(state, args.id)
        if entry is None:
            sys.stderr.write("error: no ledger entry with id %s\n" % args.id)
            return 1
        entry["delivery"] = "acknowledged"
        entry.setdefault("acknowledged_at", stamp(clock()))
        if args.ref:
            entry["ref"] = args.ref
        save_state(args.state_dir, state)
    return 0


def build_parser():
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    scan_cmd = sub.add_parser("scan", help="read every covered default branch and print new or unconfirmed failures")
    scan_cmd.add_argument("--state-dir", help="folder for the ledger and run log, made if absent")
    scan_cmd.add_argument("--exclude-file", help="repositories to leave out: `owner/name` or `name` per line, `#` comments")
    scan_cmd.add_argument("--dry-run", action="store_true", help="print what would be offered and write nothing")
    sent = sub.add_parser("mark-sent", help="record that these items were sent (they are offered again after 20 hours until acknowledged)")
    sent.add_argument("--state-dir", required=True)
    sent.add_argument("ids", nargs="+")
    ack = sub.add_parser("ack", help="record that the recipient confirmed an item (it is not offered again)")
    ack.add_argument("--state-dir", required=True)
    ack.add_argument("--ref", help="the repository's own record, once it comes back")
    ack.add_argument("id")
    return parser


def main(argv=None, gh=None, clock=now_utc):
    os.umask(0o077)  # the ledger names private repositories
    args = build_parser().parse_args(argv)
    if args.command == "scan" and not args.dry_run and not args.state_dir:
        sys.stderr.write("error: scan needs --state-dir unless --dry-run\n")
        return 2
    handlers = {"scan": cmd_scan, "mark-sent": cmd_mark_sent, "ack": cmd_ack}
    try:
        return handlers[args.command](args, gh or Gh(), clock)
    except (WatchError, OSError) as error:
        sys.stderr.write("error: %s\n" % error)
        return 1


if __name__ == "__main__":
    sys.exit(main())
