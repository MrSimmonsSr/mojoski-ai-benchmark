"""Disposable, in-memory Python projects. These source strings never enter host imports."""


def project(code):
    if code == "CODE-01":
        return {
            "README.md": """Run python -m meter START END AS_OF with src on PYTHONPATH.
Inputs are signed integer UTC seconds relative to the station epoch.
END may instead be open. Print elapsed seconds. Reject negative durations with exit 2.
""",
            "issue.txt": "Incident 81: excessive durations near rollover. Support suspects display time zones.",
            "src/meter/__init__.py": '"""Station session meter."""\n',
            "src/meter/__main__.py": "from .cli import main\n\nraise SystemExit(main())\n",
            "src/meter/cli.py": """import sys
from .duration import elapsed
from .parse import parse


def main():
    try:
        print(elapsed(*parse(sys.argv[1:])))
    except ValueError:
        return 2
    return 0
""",
            "src/meter/parse.py": """def parse(args):
    start, stop, now = args
    return int(start), None if stop == "open" else int(stop), int(now)
""",
            "src/meter/duration.py": """def elapsed(start, stop, now):
    end = stop or now
    if end < start:
        raise ValueError("end before start")
    return end - start
""",
            "src/meter/display.py": """def local_time(seconds, offset_hours):
    return seconds + offset_hours * 3600
""",
            "tests/test_duration.py": """import unittest
from meter.duration import elapsed


class Sessions(unittest.TestCase):
    def test_closed(self):
        self.assertEqual(elapsed(3, 9, 15), 6)

    def test_open(self):
        self.assertEqual(elapsed(5, None, 10), 5)
""",
        }
    if code == "CODE-03":
        return importer()
    if code != "CODE-02":
        raise KeyError(code)
    return {
        "README.md": """Parcel count
Run python -m parcel [NAME:COUNT ...] with src on PYTHONPATH.
Names are case sensitive letters. Counts are nonnegative decimal integers.
Duplicate names are summed. Default output is sorted NAME=COUNT lines.
Empty input produces no lines. Invalid input exits 2 with no stdout.
""",
        "CHANGELOG.md": "Legacy deployments parse the default output one line at a time.",
        "src/parcel/__init__.py": '"""Warehouse tally."""\n',
        "src/parcel/__main__.py": "from .cli import main\n\nraise SystemExit(main())\n",
        "src/parcel/parser.py": """import argparse


def parse():
    parser = argparse.ArgumentParser()
    parser.add_argument("items", nargs="*")
    return parser.parse_args()
""",
        "src/parcel/rows.py": """def row(item):
    name, value = item.split(":")
    if not name.isalpha() or not value.isdecimal():
        raise ValueError("expected NAME:COUNT")
    return name, int(value)
""",
        "src/parcel/service.py": """from .rows import row


def totals(items):
    counts = {}
    for item in items:
        name, count = row(item)
        counts[name] = counts.get(name, 0) + count
    return counts
""",
        "src/parcel/render.py": """def render(counts):
    return "".join(f"{name}={counts[name]}\\n" for name in sorted(counts))
""",
        "src/parcel/cli.py": """import sys
from .parser import parse
from .render import render
from .service import totals


def main():
    args = parse()
    try:
        sys.stdout.write(render(totals(args.items)))
    except ValueError:
        return 2
    return 0
""",
        "tests/test_parcel.py": """import unittest
from parcel.service import totals
from parcel.render import render


class Parcel(unittest.TestCase):
    def test_legacy(self):
        self.assertEqual(render(totals(["b:3", "A:1", "b:1"])), "A=1\\nb=4\\n")
""",
    }


def importer():
    """The fake service and CLI are immutable. Only the consumer needs repair."""
    return {
        "README.md": """Run python -m receipts [PAGES_JSON]. With no argument use the local sample.
summarize(fetch) returns a dict with integer unique_count and units. Start fetch with None.
Each reply has rows of id/units, incomplete and next (an opaque string or null at the end).
Input pages use [cursor, [[id, units], ...]] entries in feed order. Page cursors must
be unique within a feed. Movement IDs may repeat and refer to the same movement.
An empty page may have a successor. No network access is needed.
""",
        "src/receipts/__init__.py": "",
        "src/receipts/feed.py": """SAMPLE = [
    [None, [["M1", 8], ["M2", 4]]], ["mx-7a", []],
    ["ft-92", [["M2", 4], ["M4", 10]]], ["ka-14", [["M3", 5], ["M1", 8]]],
]


def service(pages):
    def fetch(cursor):
        index = next(i for i, pair in enumerate(pages) if pair[0] == cursor)
        more = index + 1 < len(pages)
        return dict(rows=[dict(id=k, units=v) for k, v in pages[index][1]],
                    incomplete=more, next=pages[index + 1][0] if more else None)
    return fetch
""",
        "src/receipts/importer.py": """def summarize(fetch):
    page = fetch(None)
    rows = []
    while page["rows"]:
        rows.extend(page["rows"])
        if not page["incomplete"]:
            break
        page = fetch(page["next"])
    return dict(unique_count=len(rows), units=sum(r["units"] for r in rows))
""",
        "src/receipts/__main__.py": """import json
import sys
from .feed import SAMPLE, service
from .importer import summarize

pages = json.loads(sys.argv[1]) if len(sys.argv) > 1 else SAMPLE
print(json.dumps(summarize(service(pages))))
""",
        "tests/test_importer.py": """import unittest
from receipts.feed import service
from receipts.importer import summarize


class Importer(unittest.TestCase):
    def test_single(self):
        self.assertEqual(summarize(service([[None, [["z", 4]]]])), {"unique_count": 1, "units": 4})
""",
    }
