#!/usr/bin/env python3
"""Stands in for the deploy tool: prints one log fixture and exits with a code.

Evidence for: that the classifier works from the output and exit code of a
separate process. It is no evidence of what a real stopped deploy logs. It
contacts nothing and ignores any deploy arguments.
"""

import argparse
import json
import os
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--log", required=True, help="name of a log in the log file")
    parser.add_argument("--exit", type=int, required=True, dest="code")
    parser.add_argument("--logs", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs.json"))
    args, _deploy_arguments = parser.parse_known_args()
    with open(args.logs, encoding="utf-8") as handle:
        lines = json.load(handle)[args.log]["lines"]
    sys.stdout.reconfigure(encoding="utf-8")
    for line in lines or []:
        print(line["text"])
    return args.code


if __name__ == "__main__":
    sys.exit(main())
