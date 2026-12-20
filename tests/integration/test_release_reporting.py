"""Reporting controls for sealed observations followed by unconfirmed release."""
import csv
import json

import pytest

from harness import results
from tests.integration.test_benchmark import TAG, cli
from tests.integration.test_development import rehearsal
from tests.integration.test_unified import service


def fail_release(fake, monkeypatch, block):
    """Expose a competing chat during the selected block's post-unload poll."""
    read = fake.read

    def interleave():
        delta = read()
        if len(fake.releases) == block and 'GET "/api/ps"' in delta:
            delta += '[GIN] mock | 200 | 8ms | 127.0.0.1 | POST "/api/chat"\n'
        return delta

    monkeypatch.setattr(fake, "read", interleave)


def test_late_stop_preserves_prior_inference_block(service, monkeypatch, capsys):
    invoke, fake, root = service
    fail_release(fake, monkeypatch, 2)
    assert invoke("run", "--model", TAG, "--suite", "inference",
                  "--exercise", "INF-01", "--exercise", "INF-02") == 1
    path, = root.glob("2*")
    view = results.load(path)
    assert view["state"]["status"] == "stopped"
    first, last = view["direct"]
    assert first["comparison_eligible"] and not last["comparison_eligible"]
    assert last["comparison_reason"] == "release unconfirmed"
    assert first["seal"] and last["seal"] and first["status"] == last["status"] == "MEASURED"
    assert first["answer"] == last["answer"] == "direct private answer"
    assert json.loads((path / "inference.json").read_bytes()) == [first, last]
    with (path / "inference.csv").open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert [r["comparison_eligible"] for r in rows] == ["True", "False"]
    assert rows[1]["comparison_reason"] == last["comparison_reason"]
    assert float(rows[1]["generation_tps"]) == last["generation_tps"] == 10
    summary = (path / "summary.md").read_text(encoding="utf8")
    assert "10.000" in next(line for line in summary.splitlines() if line.startswith("|INF-01"))
    assert "withheld|withheld" in next(line for line in summary.splitlines() if line.startswith("|INF-02"))
    assert "timing provisional until release" in capsys.readouterr().out
    assert invoke("status", "--latest") == 0
    for report in (summary, capsys.readouterr().out):
        assert "2 sealed, 1 eligible for timing comparisons" in report
        assert "unconfirmed release" in report


def test_cognitive_rate_exclusion_and_threshold(service, monkeypatch):
    invoke, fake, root = service
    fail_release(fake, monkeypatch, 1)
    assert invoke("run", "--model", TAG, "--suite", "cognitive", "--exercise", "COG-01") == 1
    path, = root.glob("2*")
    row, = results.load(path)["direct"]
    assert row["passed"] and not row["comparison_eligible"]
    assert "mean generation" not in (path / "summary.md").read_text(encoding="utf8")
    # Construct report inputs only. No new tasks or decisions enter the run.
    rows = [dict(row, exercise=code, category=task[0]) for code, task in results.COGNITIVE.items()]
    summary = "\n".join(results.direct_summary(rows))
    assert "Seed 42 (provisional) weighted 100%, threshold met True" in summary
    assert "mean generation" not in summary
    for item in rows:
        item.update(release_verified=True, comparison_eligible=True, comparison_reason="")
    summary = "\n".join(results.direct_summary(rows))
    assert "Seed 42 weighted 100%, threshold met True" in summary
    assert "mean generation 10.00 tokens/s" in summary


@pytest.mark.parametrize("released", [True, False])
def test_agentic_speed_requires_release(cli, monkeypatch, released, capsys):
    invoke, fake, root = cli
    if not released:
        fail_release(fake, monkeypatch, 1)
    assert invoke("run", "--model", TAG, "--exercise", "CAP-01", "--seed", "42") == (0 if released else 1)
    path, = root.glob("2*")
    summary = (path / "summary.md").read_text(encoding="utf8")
    assert ("Generation tokens/s over measured responses" in summary) == released
    assert "1/1 confirmed successes" in summary
    assert ("(provisional)" in summary) != released
    capsys.readouterr()
    assert invoke("status", "--latest") == 0
    assert ("Comparative speed withheld" in summary) != released
    assert ("Timing is unsuitable for comparison" in capsys.readouterr().out) != released
