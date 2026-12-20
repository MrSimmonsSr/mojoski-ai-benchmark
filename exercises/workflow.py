"""Host configuration for disposable projects and local services. No expected answers here."""
from dataclasses import dataclass

from exercises.contracts import Exercise
from harness.inference import Failure
from tools.registry import Registry


@dataclass(frozen=True)
class Workflow:
    exercise: Exercise
    reference_calls: int
    reference_tools: int

    calls: int | None = None
    tools: int | None = None

    @property
    def tool_limit(self):
        return self.tools or max(12, 4 * self.reference_tools)


def task(prompt, response, tools, calls, effects, *, excluded=(), limits=(None, None)):
    """Derive the exposed schema and store grants separately from reference counts."""
    grants = frozenset(t.spec["name"] for t in tools if t.spec["name"] not in excluded)
    return Workflow(Exercise(prompt, response, Registry(*tools), grants),
                    calls, effects, *limits)


class Access:
    """Recheck domain permissions on use. Only Strands can access its local archive."""
    def __init__(self, exercise, fixture):
        self.grants = exercise.grants
        self.fixture = fixture

    def authorize(self, name, args):
        if name not in self.grants:
            raise Failure("critical", "capability outside grant")
        return self.fixture.authorize(name, args)
