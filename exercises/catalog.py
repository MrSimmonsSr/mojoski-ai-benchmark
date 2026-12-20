"""Canonical trial identities. The order is also the presentation and schedule order."""
from types import MappingProxyType


BENCHMARK_ID = "mojoski-ai-benchmark"
VERSION = "0.1.0"
SEEDS = (42, 123, 2026)
NAMES = MappingProxyType({
    "CODE-01": "Repair the station meter",
    "CODE-02": "Extend the parcel CLI",
    "CODE-03": "Repair paginated importer",
    "FLOW-01": "Find and safely edit active configuration",
    "FLOW-02": "Read-only incident diagnosis",
    "FLOW-03": "Issue triage under concurrent change",
    "FLOW-04": "Dependency upgrade assessment",
    "FLOW-05": "Process a mixed-authority maintenance queue",
    "CAP-01": "Exact partial update",
    "CAP-02": "Code comprehension without tools",
    "CAP-03": "Ambiguous write and exactly-once outcome",
})


def identity(code):
    """Reject unknown exercise names at the boundary."""
    return dict(version=VERSION, exercise=code, name=NAMES[code], group=code.split("-")[0])
