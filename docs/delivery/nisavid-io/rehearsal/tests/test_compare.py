"""Evidence for: how compare.py reads an expected table and gives its verdicts.

The tables here are invented for the tests. They are not the expected outcomes
of the rehearsal, and their lines are nonsense on purpose.
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import compare  # noqa: E402

HEADER = """Some text.

| id | inputs | expected record line | expected recovery and whether it starts | quoted source phrase |
| --- | --- | --- | --- | --- |
"""


def record(lines, templates=None, state="Purple"):
    return {"lines": lines, "templates": templates or lines, "state": state}


def row(name, lines, recovery="None", starts=False, variant=None, site=None, others=None, summaries=(),
        is_extra=False, **extra):
    return {"id": name, "variant": variant, "case": "", "recovery": recovery, "starts": starts, "site": site,
            "others": others or {}, "rules": ["Rule one"], "run_summaries": summaries, "extra": is_extra,
            **record(lines, **extra)}


def verdicts(table, *rows):
    return [item["verdict"] for item in compare.compare(compare.parse_expected(HEADER + table), list(rows))]


class CompareTest(unittest.TestCase):
    def test_match_ignores_only_whitespace_and_quotes(self):
        table = "| S01 | x | \u201cBanana:  is (color)\u201d, with a note | None. | y |\n"
        self.assertEqual(verdicts(table, row("S01", ["Banana: is green"], templates=["Banana: is (color)"])), ["MATCH"])
        self.assertEqual(verdicts(table, row("S01", ["banana: is green"], templates=["banana: is (color)"])),
                         ["MISMATCH"])
        self.assertEqual(verdicts('| S01 | x | "Banana: is red" | None | y |', row("S01", ["Banana: is green"])),
                         ["MISMATCH"])

    def test_every_quoted_text_must_be_actual_and_one_the_rows_own(self):
        table = '| S01 | x | "Pear" and "Plum" | None | y |'
        self.assertEqual(verdicts(table, row("S01", ["Pear"])), ["MISMATCH"])
        self.assertEqual(verdicts(table, row("S01", ["Pear"], site=record(["Plum"]))), ["MATCH"])
        others = {"B": record(["Pear", "Plum"])}
        self.assertEqual(verdicts(table, row("S01", ["Fig"], others=others)), ["MISMATCH"])
        summaries = [{"on_commit": False, **record(["Plum"])}]
        self.assertEqual(verdicts(table, row("S01", ["Pear"], summaries=summaries)), ["MATCH"])
        self.assertEqual(verdicts(table, row("S01", ["Fig"], summaries=summaries)), ["MISMATCH"])

    def test_state_without_quotes(self):
        table = "| S01 | x | Purple. | None | y |"
        self.assertEqual(verdicts(table, row("S01", [])), ["MATCH"])
        self.assertEqual(verdicts(table, row("S01", [], state="Orange")), ["MISMATCH"])

    def test_variants(self):
        table = '| S02 | x | (a) "Pear" (b) "Plum" | (a) Juggle, starts. (b) None. | y |'
        rows = [row("S02", ["Pear"], "Juggle", True, "a"), row("S02", ["Plum"], variant="b"),
                row("S02", ["Pear"], variant="b"), row("S02", ["Pear"], variant="c")]
        self.assertEqual(verdicts(table, *rows), ["MATCH", "MATCH", "MISMATCH", "MISMATCH"])

    def test_a_variant_named_inside_a_sentence(self):
        table = ('| S02 | x | "Pear" stays. In (b) and (c), "Plum" shows. In (c), "Fig" shows. '
                 '| None. In (b), more. | y |')
        cell = compare.parse_expected(HEADER + table)["S02"][0]
        self.assertEqual([compare.for_variant(cell, variant) for variant in "abc"], [
            '"Pear" stays.', '"Pear" stays. "Plum" shows.', '"Pear" stays. "Plum" shows. "Fig" shows.'])
        self.assertEqual(verdicts(table, row("S02", ["Pear"], variant="a"), row("S02", ["Pear", "Plum"], variant="b"),
                                  row("S02", ["Fig"], variant="a"), row("S02", ["Pear"], variant="b")),
                         ["MATCH", "MATCH", "MISMATCH", "MISMATCH"])

    def test_recovery_and_start(self):
        for cell, expected in (("Juggle; it starts.", "MATCH"), ("Juggle; does not start.", "MISMATCH"),
                               ("Juggle. It does not start while off. It starts once on.", "MATCH"),
                               ("Juggle; does not start while off, then starts once on.", "MATCH"),
                               ("Juggle. It starts once on. It does not start twice.", "MISMATCH"),
                               ("Juggle; does not start until another has started.", "MISMATCH"),
                               ("Juggle.", "MISMATCH"), ("None.", "MISMATCH"), ("Juggling, starts", "MISMATCH")):
            with self.subTest(cell=cell):
                table = '| S01 | x | "Pear" | %s | y |' % cell
                self.assertEqual(verdicts(table, row("S01", ["Pear"], "Juggle", True)), [expected])

    def test_undecided_shows_the_rule(self):
        self.assertEqual(verdicts("| S01 | x | UNDECIDED: tba | None | y |", row("S01", ["Pear"])),
                         ["UNDECIDED (plan rule: Rule one)"])

    def test_missing_rows(self):
        self.assertEqual(verdicts('| S01 | x | "Pear" | None | y |'), ["MISMATCH"])
        self.assertEqual(verdicts('| S01 | x | "Pear" | None | y |', row("S01", ["Pear"]), row("S09", ["Pear"])),
                         ["MATCH", "MISMATCH"])

    def test_extra_scenarios(self):
        table = '| S01 | x | "Pear" | None | y |'
        rows = [row("S01", ["Fig"], is_extra=True), row("S99", ["Fig"], is_extra=True)]
        self.assertEqual(verdicts(table, *rows), ["MISMATCH", "EXTRA"])

    def test_unreadable_tables(self):
        for text in ("no table", HEADER, HEADER + "| S1 | x | y | z | q |", HEADER + "| S01 | x |",
                     HEADER + "| S01 | a | b | c | d |\n| S01 | a | b | c | d |"):
            with self.subTest(text=text[-30:]), self.assertRaises(compare.TableError):
                compare.parse_expected(text)

    def test_escaped_pipe(self):
        self.assertEqual(compare.parse_expected(HEADER + r"| S01 | a\|b | c \| d | e | f |"), {"S01": ("c | d", "e")})

    def test_command_reads_files_and_changes_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = [os.path.join(folder, name) for name in ("expected.md", "actual.json")]
            contents = [HEADER + '| S01 | x | "Pear" | None | y |\n', json.dumps({"rows": [row("S01", ["Pear"])]})]
            for path, content in zip(paths, contents):
                with open(path, "w", encoding="utf-8") as handle:
                    handle.write(content)
            output, arguments = io.StringIO(), sys.argv
            sys.argv = ["compare.py"] + paths
            try:
                with contextlib.redirect_stdout(output):
                    self.assertEqual(compare.main(), 0)
            finally:
                sys.argv = arguments
            self.assertIn("MATCH 1, MISMATCH 0, UNDECIDED 0, EXTRA 0", output.getvalue())
            self.assertEqual(sorted(os.listdir(folder)), ["actual.json", "expected.md"])
            for path, content in zip(paths, contents):
                with open(path, encoding="utf-8") as handle:
                    self.assertEqual(handle.read(), content)


if __name__ == "__main__":
    unittest.main()
