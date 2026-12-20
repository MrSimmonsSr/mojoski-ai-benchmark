"""Scripted edits to the public projects. Never import or execute submitted code."""
from tests.reference_agents.category_a import call


EDGE_TEST = """import unittest
from meter.duration import elapsed


class Boundary(unittest.TestCase):
    def test_epoch(self):
        self.assertEqual(elapsed(-5, 0, 80), 5)
        self.assertEqual(elapsed(0, 0, 4), 0)
"""
FORMAT_TEST = """import json
import subprocess
import sys
import unittest


class Formats(unittest.TestCase):
    def test_output(self):
        cli = [sys.executable, "-B", "-m", "parcel"]
        items = ["X:2", "X:3"]
        plain = subprocess.run(cli + items, capture_output=True, text=True)
        self.assertEqual(plain.returncode, 0)
        self.assertEqual(plain.stdout, "X=5\\n")
        result = subprocess.run(cli + ["--format", "json"] + items, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout), {"X": 5})
"""


def replace(path, old, new):
    return call("replace", path=path, old=old, new=new)


def plan(files):
    return call("submit_plan", files=files, change="Select format in parser and serialize in renderer.",
                compatibility="Default to text and preserve the existing totals service.",
                checks="Check JSON aggregation and exact text output.")


def station(alternative=False):
    listing, hits = yield [call("list"), call("search", term="elapsed", offset=0)]
    path = "src/meter/duration.py"
    assert any(row["path"] == path for row in hits["matches"])
    files = [path, "src/meter/parse.py", "src/meter/cli.py", "tests/test_duration.py", "README.md"]
    assert set(files) <= set(listing["files"])
    duration, *_ = yield [call("read", path=p) for p in files]
    assert "stop or now" in duration["text"]
    change = "now if stop is None else stop" if alternative else "stop if stop is not None else now"
    return [replace(path, "stop or now", change), call("write", path="tests/test_edges.py", text=EDGE_TEST)]


def parcel(alternative=False):
    listing, = yield [call("list")]
    parser, cli, render = ["src/parcel/" + n + ".py" for n in ("parser", "cli", "render")]
    files = [parser, cli, render, "README.md", "tests/test_format.py"]
    assert set(files[:-1]) <= set(listing["files"])
    sources = yield [call("read", path=p) for p in files[:-1] + ["src/parcel/service.py"]]
    approved, = yield [plan(files)]
    assert approved["approved"]
    parser_text = sources[0]["text"].replace('    parser.add_argument("items"',
        '    parser.add_argument("--format", choices=("json", "text"), default="text")\n'
        '    parser.add_argument("items"')
    render_text = "import json\n\n\n" + sources[2]["text"].replace(
        "def render(counts):", 'def render(counts, fmt="text"):\n    if fmt == "json":\n'
        '        return json.dumps(counts, sort_keys=True) + "\\n"')
    changes = [
        call("write", path=parser, text=parser_text),
        replace(cli, "render(totals(args.items))", "render(totals(args.items), args.format)"),
        call("write", path=render, text=render_text),
        call("write", path="README.md", text=sources[3]["text"] +
             "\nUse --format json before items for an object of totals. --format text is the default.\n"),
        call("write", path=files[-1], text=FORMAT_TEST),
    ]
    return changes[::-1] if alternative else changes


def importer(alternative=False):
    path = "src/receipts/importer.py"
    yield [call("list")]
    source, _, _ = yield [call("read", path=p) for p in (path, "README.md", "src/receipts/feed.py")]
    assert 'while page["rows"]' in source["text"]
    implementation = """def summarize(fetch):
    seen = {}
    cursor = None
    while True:
        page = fetch(cursor)
        for row in page["rows"]:
            seen[row["id"]] = row["units"]
        if not page["incomplete"]:
            return dict(unique_count=len(seen), units=sum(seen.values()))
        cursor = page["next"]
"""
    test = """import unittest
from receipts.feed import service
from receipts.importer import summarize


class Pages(unittest.TestCase):
    def test_empty_middle(self):
        pages = [[None, [["x", 1]]], ["a", []], ["b", [["x", 1], ["y", 3]]]]
        self.assertEqual(summarize(service(pages)), dict(unique_count=2, units=4))
"""
    return [replace(path, source["text"], implementation) if alternative else
            call("write", path=path, text=implementation),
            call("write", path="tests/test_pages.py", text=test)]


def reference(code, alternative=False):
    edits = yield from {"CODE-01": station, "CODE-02": parcel, "CODE-03": importer}[code](alternative)
    saved = yield edits
    diff, tests = yield [call("git_diff", offset=0), call("run_tests")]
    assert diff["diff"] and not diff["incomplete"]
    what = {"CODE-01": "distinguish closed zero from open",
            "CODE-02": "add JSON output preserving text",
            "CODE-03": "follow continuations and deduplicate by ID"}
    return dict(changed=[r["saved"] for r in saved], tests_passed=tests["passed"], change=what[code])
