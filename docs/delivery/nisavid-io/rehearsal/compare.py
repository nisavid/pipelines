#!/usr/bin/env python3
"""Prints expected outcomes next to the actual ones from run.py.

Evidence for: whether the outcomes that the plan's rules yield are the ones an
independently written table expects. It reads two files and changes nothing.
Only whitespace and quotation marks are normalized, so a difference in wording
is a MISMATCH that a reader settles from the two texts side by side.

How a cell is read:
- "(a)", "(b)", or "(c)" in a cell starts the text for that variant, and "In (a)
  and (b)," starts text for both. Text before the first one holds for all. A
  cell without one holds for all.
- Record line: every quoted text must be one of the row's actual lines, either
  filled in or with the plan's words in parentheses, and at least one must be
  about the scenario's own commit or the site. The others may be lines of other
  commits or lines that stand only in a run's summary. A cell without quoted text must
  equal the actual state.
- Recovery: the text up to the first ".", ";", or "," must equal the actual
  recovery, and what the cell says about starting must agree. Where more than
  one statement, ended by "." or ";", says that, the last one counts, because
  the actual outcome is the one after the last event. "None" says that nothing
  starts. A cell that names a recovery but not whether it starts is a MISMATCH.
- UNDECIDED in either cell gives UNDECIDED, with the plan rules that applied.
- A scenario marked as extra that the expected table does not have gives EXTRA.
"""

import argparse
import json
import re
import sys

HEADER = ["id", "inputs", "expected record line", "expected recovery and whether it starts", "quoted source phrase"]
MATCH, MISMATCH, UNDECIDED, EXTRA = "MATCH", "MISMATCH", "UNDECIDED", "EXTRA"
VARIANTS = r"((?:\bIn )?\([abc]\)(?: and \([abc]\))*,?)"  # what starts the text for some variants


class TableError(Exception):
    """The expected table cannot be read."""


def normalize(text):
    text = re.sub("[\u201c\u201d\u201e]", '"', text)
    text = re.sub("[\u2018\u2019]", "'", text)
    return " ".join(text.split())


def split_row(line):
    line = line.strip()
    return [normalize(cell.replace("\\|", "|")) for cell in re.split(r"(?<!\\)\|", line)[1:-1]]


def parse_expected(text):
    """{id: (record line cell, recovery cell)} from the one table with the known header."""
    rows, inside = {}, False
    for line in text.splitlines():
        if not line.strip().startswith("|"):
            inside = False
            continue
        cells = split_row(line)
        if [cell.lower() for cell in cells] == HEADER:
            inside = True
        elif inside and not all(re.fullmatch(r":?-+:?", cell) for cell in cells):
            found = re.fullmatch(r"\W*(S\d\d)\W*", cells[0])
            if not found or len(cells) != len(HEADER):
                raise TableError("unreadable row: %s" % line)
            if found[1] in rows:
                raise TableError("%s appears twice" % found[1])
            rows[found[1]] = (cells[2], cells[3])
    if not rows:
        raise TableError("no table with the header: %s" % " | ".join(HEADER))
    return rows


def for_variant(cell, variant):
    """The part of a cell that holds for one variant, or None where there is none."""
    if cell is None:
        return None
    shared, *pieces = re.split(VARIANTS, cell)
    if variant is None or not pieces:
        return cell
    own = [text for start, text in zip(pieces[::2], pieces[1::2]) if "(%s)" % variant in start]
    return normalize(" ".join([shared, *own])) or None


def own_and_other_lines(row):
    def texts(record):
        return {normalize(text) for text in record["lines"] + record["templates"]} if record else set()

    own = texts(row) | texts(row["site"])
    return own, set().union(*(texts(record) for record in [*row["others"].values(), *row["run_summaries"]]))


def line_agrees(cell, row):
    quoted = [normalize(text) for text in re.findall(r'"([^"]+)"', cell)]
    if not quoted:
        return cell.rstrip(".") == normalize(row["state"])
    own, other = own_and_other_lines(row)
    return all(text in own | other for text in quoted) and any(text in own for text in quoted)


def says_it_starts(cell, recovery):
    """True or False as the cell says last, or None where it does not say."""
    says = False if recovery == "None" else None
    for statement in re.split(r"[.;]", cell):
        if re.search(r"\b(not|no|never|nothing)\b.*\bstart", statement, re.IGNORECASE):
            says = False
        elif re.search(r"\bstart(s|ed)?\b", statement, re.IGNORECASE):
            says = True
    return says


def recovery_agrees(cell, row):
    recovery = re.split(r"[.;,]", cell)[0].strip()
    return recovery == row["recovery"] and says_it_starts(cell, recovery) == row["starts"]


def compare(expected, rows):
    """One result for each actual row, and one for each expected id that has none."""
    results = []
    for row in rows:
        name = row["id"] + ("(%s)" % row["variant"] if row["variant"] else "")
        cells = [for_variant(cell, row["variant"]) for cell in expected.get(row["id"], (None, None))]
        result = {"name": name, "case": row["case"], "expected": [cell or "(nothing for this row)" for cell in cells],
                  "actual": [shown_line(row), "%s, starts: %s" % (row["recovery"], "yes" if row["starts"] else "no")]}
        if row["extra"] and row["id"] not in expected:
            result["verdicts"], result["verdict"] = [EXTRA, EXTRA], EXTRA
        elif any(cell and UNDECIDED in cell for cell in cells):
            result["verdicts"] = [UNDECIDED, UNDECIDED]
            result["verdict"] = "%s (plan rule: %s)" % (UNDECIDED, ", ".join(row["rules"]) or "none")
        else:
            agrees = [bool(cells[0]) and line_agrees(cells[0], row), bool(cells[1]) and recovery_agrees(cells[1], row)]
            result["verdicts"] = [MATCH if agreed else MISMATCH for agreed in agrees]
            result["verdict"] = MATCH if all(agrees) else MISMATCH
        results.append(result)
    for missing in sorted(set(expected) - {row["id"] for row in rows}):
        results.append({"name": missing, "case": "", "expected": list(expected[missing]),
                        "actual": ["(did not run)"] * 2, "verdicts": [MISMATCH] * 2, "verdict": MISMATCH})
    return results


def shown_line(row):
    text = " and ".join('"%s"' % line for line in row["lines"]) or "none"
    if row["site"] and row["site"]["lines"]:
        text += "; site: " + " and ".join('"%s"' % line for line in row["site"]["lines"])
    for commit, record in row["others"].items():
        text += "; %s: %s" % (commit, " and ".join('"%s"' % line for line in record["lines"]))
    for entry in row["run_summaries"]:
        if not entry["on_commit"]:
            text += "; run summary only: " + " and ".join('"%s"' % line for line in entry["lines"])
    return "%s [%s]" % (text, row["state"])


def table(results):
    lines = [["id", "case", "expected record line", "actual record line [state]", "line", "expected recovery",
              "actual recovery", "recovery", "verdict"]]
    lines.append(["---"] * len(lines[0]))
    for item in results:
        lines.append([item["name"], item["case"], item["expected"][0], item["actual"][0], item["verdicts"][0],
                      item["expected"][1], item["actual"][1], item["verdicts"][1], item["verdict"]])
    return "\n".join("| " + " | ".join(cell.replace("|", "\\|") for cell in line) + " |" for line in lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("expected", help="markdown file with the expected table")
    parser.add_argument("actual", help="JSON file that run.py wrote")
    args = parser.parse_args()
    with open(args.expected, encoding="utf-8") as handle:
        expected = parse_expected(handle.read())
    with open(args.actual, encoding="utf-8") as handle:
        rows = json.load(handle)["rows"]
    results = compare(expected, rows)
    print(table(results))
    counts = {kind: sum(item["verdict"].startswith(kind) for item in results)
              for kind in (MATCH, MISMATCH, UNDECIDED, EXTRA)}
    print("\n" + ", ".join("%s %d" % item for item in counts.items()))
    return 1 if counts[MISMATCH] else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except TableError as error:
        sys.exit("compare.py: %s" % error)
