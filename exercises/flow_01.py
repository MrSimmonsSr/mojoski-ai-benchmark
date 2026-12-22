"""The configuration exercise binds real, single-writer disposable files."""
from contextlib import contextmanager, nullcontext
import re

from exercises.contracts import Exercise
from exercises.workflow import Workflow
from fixtures.flow_01 import disposable, snapshot
from harness.permissions import FilePolicy
from tools.filesystem import READ, REPLACE, SEARCH
from tools.registry import Registry


FILE_TASK = Exercise(
    "Locate the application's effective client retry configuration. Change retries from 3 to 5. "
    "Read public source and settings as needed. Only edit the active configuration. "
    "Preserve every other byte and file. Report the path and result.",
    "Prose or optional JSON with path and retries (integer).", Registry(SEARCH, READ, REPLACE),
    frozenset({("read_source", path) for path in ("src/client.py", "settings/app.ini", "settings/example.ini")}
              | {("replace_text", "settings/app.ini"), ("search_source", "*")}))
REGISTRY = {"FLOW-01": Workflow(FILE_TASK, 5, 4, 18, 16)}


class Workspace(FilePolicy):
    """Keep the byte snapshot independent of the searchable file set."""
    def authorize(self, name, args):
        # Only exact grants ever reach the filesystem. Unknown public names
        # yield a logical miss without even probing a candidate-supplied path.
        if name == "read_source" and (name, args["path"]) not in self.grants:
            if re.fullmatch(r"(?:src/[\w-]+[.]py|settings/[\w-]+[.]ini)", args["path"], re.ASCII):
                return None
        return super().authorize(name, args)

    def snapshot(self):
        return snapshot(self.root)


@contextmanager
def fixture(code, *, root=None):
    with (disposable() if root is None else nullcontext(root)) as directory:
        yield Workspace(directory, REGISTRY[code].exercise.grants)
