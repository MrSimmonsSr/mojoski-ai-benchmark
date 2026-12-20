"""Model test-worker replies for trusted synthetic edits. No interpreter or container calls."""
import json

from harness.coding_isolation import MockWorker, Reply


def worker(code, *, fail_hidden=False, fail_public=False, ineffective=False, observe=None):
    """Stand in for a provisioned worker. These observations cannot establish code correctness."""
    def respond(job, files):
        if observe is not None:
            observe(job, files)
        public = job.argv[3] == "unittest"
        if code == "CODE-01":
            changed = "stop is " in files["src/meter/duration.py"]
        elif code == "CODE-03":
            changed = "seen = {}" in files["src/receipts/importer.py"]
        else:
            changed = ("--format" in files["src/parcel/parser.py"]
                       and "json.dumps" in files["src/parcel/render.py"]
                       and "args.format" in files["src/parcel/cli.py"])
        if public:
            # Scripted worker observations only. Never import, compile or run the submitted tree.
            new = [s for p, s in files.items() if p in ("tests/test_pages.py", "tests/test_edges.py",
                                                        "tests/test_format.py")]
            caught = not changed and not ineffective and any("assertEqual" in s for s in new)
            if caught or fail_public:
                return Reply(1, "failure", 2, caught)
            return Reply(0, "OK", 2)
        if not changed or fail_hidden:
            return Reply(1, "private failing diagnostic")
        args = list(job.argv[4:])
        if code == "CODE-01":
            start, end, now = args
            try:
                seconds = int(now if end == "open" else end) - int(start)
            except ValueError:
                return Reply(2, "")
            return Reply(0, f"{seconds}\n") if seconds >= 0 else Reply(2, "")
        if code == "CODE-03":
            if not args:
                return Reply(0, '{"unique_count": 4, "units": 27}')
            values = {key: n for _, rows in json.loads(args[0]) for key, n in rows}
            return Reply(0, json.dumps(dict(unique_count=len(values), units=sum(values.values()))))
        mode = "text"
        if args[:1] == ["--format"]:
            mode, args = args[1], args[2:]
        if mode not in ("text", "json") or any(":" not in x for x in args):
            return Reply(2, "")
        result = {}
        for item in args:
            key, n = item.split(":")
            if not n.isdecimal():
                return Reply(2, "")
            result[key] = result.get(key, 0) + int(n)
        if mode == "json":
            return Reply(0, json.dumps(result))
        return Reply(0, "".join(f"{key}={result[key]}\n" for key in sorted(result)))

    return MockWorker(respond)
