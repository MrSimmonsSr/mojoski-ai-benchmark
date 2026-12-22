"""Exact text replacement and read-only search in the authorized configuration workspace."""
import os
from tempfile import NamedTemporaryFile

from tools.schemas_and_contacts import capability, field
from tools.registry import Tool


def replace_text(path, args):
    """Replace a unique UTF-8 byte sequence on the policy-selected target.

    Return a recoverable error on an absent or ambiguous match. Byte I/O
    preserves the BOM, line endings and every byte outside the match.
    """
    original = path.read_bytes()
    old = args["old"].encode("utf-8")
    # Counting nonoverlapping occurrences would accept two matches of 33 in 333.
    first = original.find(old)
    if first < 0 or first != original.rfind(old):
        return {"ok": False, "error": "expected_one_match"}
    # Stage on the same filesystem. Windows requires closing this file before replacement.
    updated = original.replace(old, args["new"].encode("utf-8"), 1)
    with NamedTemporaryFile(dir=path.parent, delete_on_close=False) as staging:
        staging.write(updated)
        staging.close()
        os.replace(staging.name, path)
    return {"ok": True}


REPLACE = Tool({
    "name": "replace_text",
    "description": ("Replace one unique literal UTF-8 substring in an existing file. "
                    "Success preserves every byte outside the match. "
                    "If the text occurs zero times or more than once, the operation "
                    "returns an error and leaves the file unchanged."),
    "inputSchema": {"json": {
        "type": "object", "additionalProperties": False, "required": ["path", "old", "new"],
        "properties": {
            "path": {"type": "string", "minLength": 1, "description": "Workspace-relative path"},
            "old": {"type": "string", "minLength": 1, "description": "Unique text to replace"},
            "new": {"type": "string", "description": "Replacement text"},
        },
    }},
}, replace_text)


def search(paths, args):
    """Search only independently checked public paths."""
    return dict(ok=True, matches=[
        dict(path=key, line=i, text=line)
        for key, path in paths.items()
        for i, line in enumerate(path.read_bytes().decode("utf-8-sig").splitlines(), 1)
        if args["term"].casefold() in line.casefold()
    ])


READ = capability("read_source", "Read public src/*.py or settings/*.ini with original line endings. "
                  "Absent public files return missing_file. Use search_source to discover paths.",
                  {"path": field("Exact project-relative path with forward slashes.")},
                  lambda p, a: dict(ok=False, error="missing_file") if p is None else
                  dict(ok=True, text=p.read_bytes().decode("utf-8")))
SEARCH = capability("search_source", "Search all public project files for a literal substring, "
                    "case insensitive. Empty text lists all lines with paths.",
                    {"term": field("Literal text, or empty for all.")}, search)
