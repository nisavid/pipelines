#!/usr/bin/env python3
"""Runs every scenario fixture and prints the ACTUAL outcome table.

Evidence for: what the plan's rules yield for each scenario when the deploy log
comes from a stub process and the revision file is read from a running server.
With --firebase that server is the real Hosting emulator, started only where no
network can be reached; without it, it is serve.py.
"""

import argparse
import contextlib
import glob
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import classify  # noqa: E402
import serve  # noqa: E402

PROJECT = "demo-delivery-rehearsal"  # a "demo-" id makes the emulator use no real project
EMULATOR_PORT = 5000                 # the tool's default; the site's firebase.json names no port
READ_TIMEOUT = 2


class RunError(Exception):
    """The rehearsal cannot go on."""


class Site:
    """The scratch copy of the site that the server serves."""

    def __init__(self, root):
        self.root = root
        self.public = os.path.join(root, "dist")
        os.mkdir(self.public)
        shutil.copy(os.path.join(HERE, "site", "firebase.json"), root)
        for name in ("index.html", "robots.txt"):
            shutil.copy(os.path.join(HERE, "site", name), self.public)

    def put(self, name, content):
        with open(os.path.join(self.public, name), "w", encoding="utf-8") as handle:
            handle.write(content)

    def serve_state(self, serves, ending=""):
        """Make the site serve a commit's revision file, or none ("home page"). The ending follows the id."""
        path = os.path.join(self.public, classify.REVISION_FILE)
        if serves != "home page":
            self.put(classify.REVISION_FILE, classify.commit_id(serves) + ending)
        elif os.path.exists(path):
            os.replace(path, os.path.join(self.root, "withdrawn.txt"))


@contextlib.contextmanager
def static_server(root):
    server = serve.make_server(root)
    thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
    thread.start()
    try:
        yield "http://127.0.0.1:%d" % server.server_port
    finally:
        server.shutdown()
        server.server_close()


def network_is_reachable():
    """Whether any route leaves this host. Only the loopback device may have one."""
    with open("/proc/net/route", encoding="ascii") as handle:
        devices = [line.split()[0] for line in handle.readlines()[1:]]
    with contextlib.suppress(FileNotFoundError), open("/proc/net/ipv6_route", encoding="ascii") as handle:
        devices += [line.split()[-1] for line in handle]
    return any(device != "lo" for device in devices)


@contextlib.contextmanager
def emulator(root, firebase, node):
    """The real Hosting emulator, with an empty home folder and no credentials."""
    if network_is_reachable():
        raise RunError("refusing to start the emulator where a network can be reached; see the unshare command")
    home = os.path.join(root, "home")
    os.mkdir(home)
    environment = {"PATH": os.path.dirname(node) + ":/usr/bin:/bin", "HOME": home}
    log_path = os.path.join(root, "emulator.log")
    with open(log_path, "w", encoding="utf-8") as log:
        process = subprocess.Popen(
            [node, firebase, "emulators:start", "--only", "hosting", "--project", PROJECT, "--non-interactive"],
            cwd=root, env=environment, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    base_url = "http://127.0.0.1:%d" % EMULATOR_PORT
    try:
        deadline = time.monotonic() + 60
        while True:
            if process.poll() is not None or time.monotonic() > deadline:
                with open(log_path, encoding="utf-8") as log:
                    raise RunError("the emulator did not start; use the static server.\n" + log.read())
            with contextlib.suppress(classify.NoReply):
                classify.fetch(base_url + "/", READ_TIMEOUT)
                break
            time.sleep(0.2)
        yield base_url
    finally:
        if process.poll() is None:
            process.send_signal(signal.SIGINT)
            try:
                process.wait(30)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


@contextlib.contextmanager
def dead_ends():
    """Two addresses that give no usable reply: a closed port, and one that accepts and stays silent."""
    with socket.socket() as closed, socket.socket() as silent:
        closed.bind(("127.0.0.1", 0))  # bound but not listening: a connection is refused
        silent.bind(("127.0.0.1", 0))
        silent.listen(64)
        yield {"error": "http://127.0.0.1:%d" % closed.getsockname()[1],
               "timeout": "http://127.0.0.1:%d" % silent.getsockname()[1]}


def run_stub(step):
    """The log text of a deploy step, from the stub's real output."""
    if (step["exit"] == 0) != (step["conclusion"] == "success"):
        raise RunError("exit code and conclusion disagree: %s" % step)
    done = subprocess.run([sys.executable, "-I", "-B", os.path.join(HERE, "stub-firebase.py"), "--log", step["log"],
                           "--exit", str(step["exit"]), "deploy", "--project", PROJECT, "--only", "hosting,functions",
                           "--non-interactive"], capture_output=True, encoding="utf-8")
    if done.returncode != step["exit"] or done.stderr:
        raise RunError("the stub failed: %s" % done.stderr)
    return done.stdout or None  # no output is a missing log


def check_server(site, base_url):
    """What the server itself shows, apart from any scenario."""
    def body(path):
        return classify.fetch(base_url + path, READ_TIMEOUT)

    site.serve_state("home page")
    absent = classify.read_revision(base_url, READ_TIMEOUT)["kind"]
    site.serve_state("A")
    present = classify.read_revision(base_url, READ_TIMEOUT)
    dotted = "." + classify.REVISION_FILE
    site.put(dotted, classify.commit_id("A"))
    home = body("/")
    return {
        "absent revision file gets the home page": absent == "home page",
        "present revision file is read": present.get("id") == classify.commit_id("A"),
        "unknown path gets the home page": body("/no/such/path") == home,
        "robots.txt gets its own content": body("/robots.txt") != home,
        "dot-named file is not served": body("/" + dotted) == home,
    }


def run_all(scenarios, site, base_url, server_name):
    rows = []
    with dead_ends() as ends:
        for scenario in scenarios:
            for case in scenario["cases"]:
                used = set()

                def stage(event):
                    serves = event["serves"]
                    if serves in ends:
                        used.add("no reply")
                        return ends[serves]
                    site.serve_state(serves, event.get("ending", ""))
                    used.add(server_name)
                    return base_url

                row = classify.classify_case(scenario, case, stage, run_stub, READ_TIMEOUT)
                row["served_by"] = sorted(used)
                rows.append(row)
    return rows


def quoted(record):
    text = " and ".join('"%s"' % line for line in record["lines"]) or "none"
    return text + (" (%s)" % record["detail"] if record["detail"] else "")


def newest_lines(row, commit):
    return (row if commit == row["subject"] else row["others"][commit])["lines"]


def cells(row):
    line = quoted(row)
    if row["lag"]:
        line += "; lag %d min by %s%s" % (row["lag"]["minutes"], row["lag"]["ended_by"],
                                          ', "carried"' if row["lag"]["carried"] else "")
    if row["site"]:
        line += "; site: " + (quoted(row["site"]) if row["site"]["lines"] else row["site"]["detail"])
    if row["report"]:
        line += "; told to whoever asked: " + row["report"]
    recovery = "%s (%s)" % (row["recovery"], row["why"])
    if row["started_earlier"]:
        recovery += "; started earlier: " + ", ".join(row["started_earlier"])
    others = []
    for commit, record in row["others"].items():
        others.append("%s: %s" % (commit, quoted(record)))
        if record["recovery"] != classify.NONE:
            others[-1] += ", %s, starts: %s" % (record["recovery"], "yes" if record["starts"] else "no")
    for entry in row["run_summaries"]:
        if not entry["on_commit"]:
            others.append("run summary only, %s: %s" % (entry["commit"], quoted(entry)))
        elif entry["state"] == classify.OFF and entry["lines"] != newest_lines(row, entry["commit"]):
            others.append("skipped run's summary, %s: %s" % (entry["commit"], quoted(entry)))
    name = row["id"] + ("(%s)" % row["variant"] if row["variant"] else "")
    return [name, row["case"], line, row["state"], recovery, "yes" if row["starts"] else "no", "; ".join(others)]


def table(rows):
    header = ["id", "case", "record line", "state", "recovery", "starts", "other lines"]
    lines = [header, ["---"] * len(header)] + [cells(row) for row in rows]
    return "\n".join("| " + " | ".join(cell.replace("|", "\\|") for cell in line) + " |" for line in lines)


def tally(rows):
    """How many scenarios each server answered at least one read of."""
    names = {row["id"] for row in rows}
    by_server = {}
    for row in rows:
        for server in row["served_by"]:
            by_server.setdefault(server, set()).add(row["id"])
    by_server["no read in the scenario"] = names - set().union(*by_server.values())
    return {server: len(ids) for server, ids in sorted(by_server.items())}


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True, help="where to write the outcomes as JSON")
    parser.add_argument("--scenarios", default=os.path.join(HERE, "scenarios"))
    parser.add_argument("--firebase", help="lib/bin/firebase.js of an installed firebase-tools: use its emulator")
    parser.add_argument("--node", default=shutil.which("node"), help="the Node.js program that runs --firebase")
    args = parser.parse_args()
    scenarios = [classify.load_json(path) for path in sorted(glob.glob(os.path.join(args.scenarios, "S*.json")))]
    with tempfile.TemporaryDirectory() as root:
        site = Site(root)
        if args.firebase:
            name, server = "emulator", emulator(root, os.path.abspath(args.firebase), os.path.realpath(args.node))
        else:
            name, server = "static server", static_server(root)
        with server as base_url:
            checks = check_server(site, base_url)
            rows = run_all(scenarios, site, base_url, name)
    result = {"server": name, "server_checks": checks, "scenarios": len(scenarios), "tally": tally(rows),
              "rows": rows}
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2)
        handle.write("\n")
    print("# ACTUAL outcomes\n\nServer: %s\n" % name)
    for check, passed in checks.items():
        note = " (the emulator does not apply the ignore list)" if name == "emulator" and "dot-named" in check else ""
        print("- %s: %s%s" % (check, "yes" if passed else "NO", note))
    print("\n%s\n\n%d scenarios, %d cases. Scenarios by server: %s" % (
        table(rows), len(scenarios), len(rows), ", ".join("%s %d" % item for item in result["tally"].items())))


if __name__ == "__main__":
    try:
        main()
    except (RunError, classify.FixtureError) as error:
        sys.exit("run.py: %s" % error)
