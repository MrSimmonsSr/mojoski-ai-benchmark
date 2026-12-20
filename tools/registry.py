"""One schema per tool, with independent validation at the dispatch boundary."""
from copy import deepcopy
from dataclasses import dataclass
from typing import Callable

from harness.inference import Failure
from tools.validation import validator_for


@dataclass(frozen=True)
class Tool:
    """Pair a model-visible schema with a host-only implementation."""
    spec: dict
    execute: Callable


class Registry:
    """Keep executable handlers separate from schema copies shared with Strands."""
    def __init__(self, *tools):
        self._tools = {}
        for tool in tools:
            spec = deepcopy(tool.spec)
            name = spec["name"]
            if name in self._tools:
                raise ValueError(f"Duplicate tool {name}")
            schema = spec["inputSchema"]["json"]
            validator = validator_for(schema)
            self._tools[name] = (spec, validator, tool.execute)

    @property
    def specs(self):
        """Return independent copies so SDK schema normalization cannot change validation."""
        return [deepcopy(spec) for spec, _, _ in self._tools.values()]

    def validate(self, name, args):
        """Validate decoded arguments and return the handler. Permission is checked separately."""
        if not isinstance(name, str) or name not in self._tools:
            raise Failure("invalid_tool", str(name))
        _, validator, execute = self._tools[name]
        if not isinstance(args, dict) or not validator.is_valid(args):
            raise Failure("invalid_arguments", name)
        return execute
