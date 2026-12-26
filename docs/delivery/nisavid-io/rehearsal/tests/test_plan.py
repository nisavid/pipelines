"""Evidence for: the plan's start conditions and their copy in the site's agent docs text are the same list."""

import os
import re
import unittest

PLAN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "plan.md")
LIST = "### Start conditions"
COPY = "Before starting one, check all of these start conditions"


class StartConditionsTest(unittest.TestCase):
    def conditions(self, lines, marker):
        """The first numbered list after the one line that starts with the marker."""
        found = [number for number, line in enumerate(lines) if line.startswith(marker)]
        self.assertEqual(len(found), 1, "lines that start with %r" % marker)
        items = []
        for line in lines[found[0] + 1:]:
            if re.match(r"\d+\. ", line):
                items.append(line)
            elif items:
                break
        self.assertEqual([item.split(".")[0] for item in items], list("1234567"), "the list after %r" % marker)
        return items

    def test_the_copy_in_the_agent_docs_text_equals_the_plans_list(self):
        with open(PLAN, encoding="utf-8", newline="") as handle:
            lines = handle.read().split("\n")
        self.assertEqual(self.conditions(lines, LIST), self.conditions(lines, COPY))


if __name__ == "__main__":
    unittest.main()
