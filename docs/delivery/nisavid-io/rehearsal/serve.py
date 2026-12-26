#!/usr/bin/env python3
"""Local static server with the fallback of the site's firebase.json.

Evidence for: how a read behaves when the revision file is absent. Every path
that no file matches gets index.html with status 200, robots.txt excepted, and
files that the "ignore" list leaves out of a release are absent. It stands in
for the Hosting emulator where that is not installed.
"""

import argparse
import http.server
import json
import os
import re
import urllib.parse


def glob_pattern(glob):
    """A firebase.json glob as a regular expression over a path without a leading slash."""
    pieces = {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*"}
    return re.compile("".join(pieces.get(piece) or re.escape(piece)
                              for piece in re.split(r"(\*\*/|\*\*|\*)", glob.lstrip("/"))))


def matches(path, globs):
    return any(glob_pattern(glob).fullmatch(path) for glob in globs)


def resolve(root, hosting, url_path):
    """The file that answers url_path, or None."""
    path = urllib.parse.unquote(urllib.parse.urlsplit(url_path).path).lstrip("/") or "index.html"
    public = os.path.realpath(os.path.join(root, hosting["public"]))

    def released(name):
        file = os.path.realpath(os.path.join(public, name))
        inside = file.startswith(public + os.sep)
        return file if inside and os.path.isfile(file) and not matches(name, hosting["ignore"]) else None

    found = released(path)
    if found:
        return found
    for rule in hosting["rewrites"]:
        if matches(path, [rule["source"]]):
            return released(rule["destination"].lstrip("/"))
    return None


def make_server(root, port=0):
    """A server on 127.0.0.1 for the folder that holds firebase.json and the public folder."""
    with open(os.path.join(root, "firebase.json"), encoding="utf-8") as handle:
        hosting = json.load(handle)["hosting"]

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            file = resolve(root, hosting, self.path)
            body = b"Not found\n"
            if file:
                with open(file, "rb") as handle:
                    body = handle.read()
            self.send_response(200 if file else 404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    return http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("root", help="folder with firebase.json and its public folder")
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    server = make_server(args.root, args.port)
    print("http://127.0.0.1:%d" % server.server_port, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
