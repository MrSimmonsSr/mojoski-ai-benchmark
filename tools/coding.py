"""Text-only capabilities for disposable maps. No tool receives a host path or a shell."""
from difflib import unified_diff

from harness.audit import digest
from harness.coding_isolation import ContainedLimit, Job
from harness.inference import canonical
from tools.schemas_and_contacts import capability, field, integer
from tools.responses_and_orders import error, ok


def listing(project, args):
    return ok(files=sorted(project.files), incomplete=False)


def read(project, args):
    value = project.files.get(args["path"])
    return error("missing_file") if value is None else ok(text=value, incomplete=False)


def search(project, args):
    rows = [dict(path=path, line=i) for path, text in sorted(project.files.items())
            for i, line in enumerate(text.splitlines(), 1) if args["term"] in line]
    start = args["offset"]
    more = start + 20 < len(rows)
    return ok(matches=rows[start:start + 20], incomplete=more, next=start + 20 if more else None)


def save(project, path, text):
    """Apply byte and file-count limits to the already authorized in-memory path."""
    if "\x00" in text or len(text.encode()) > 8192:
        return error("invalid_file", detail="Use at most 8192 UTF-8 bytes and no NUL characters.")
    if path not in project.files and len(project.files) >= 16:
        return error("project_file_limit", detail="Limit of 16 files reached. Edit an existing file.")
    if path not in project.files:
        project.adapter.allowed |= {path}
    project.files[path] = text
    return ok(saved=path)


def replace(project, args):
    """Replace one literal occurrence, rejecting ambiguous matches even when they overlap."""
    path = args["path"]
    text = project.files.get(path)
    old = args["old"]
    # count() skips overlapping matches. Both searches must identify one start.
    if text is None or not old or text.find(old) < 0 or text.find(old) != text.rfind(old):
        return error("expected_one_match")
    return save(project, path, text.replace(old, args["new"], 1))


def diff(project, args):
    """Return a bounded page of the diff against the original project."""
    chunks = []
    for path, text in sorted(project.files.items()):
        old = project.initial.get(path, "")
        if text != old:
            chunks.extend(unified_diff(old.splitlines(True), text.splitlines(True),
                                       fromfile="a/" + path, tofile="b/" + path))
    text = "".join(chunks)
    start = args["offset"]
    more = start + 4000 < len(text)
    return ok(diff=text[start:start + 4000], incomplete=more, next=start + 4000 if more else None)


def tests(project, args):
    """Only confirmed cleanup makes a contained public limit recoverable."""
    snapshot = digest(canonical(project.files))
    try:
        result = project.adapter.run(project.files)
    except ContainedLimit as exc:
        limits = {
            "timeout": ("timeout", f"Public tests timed out after {Job.seconds} seconds."),
            "memory limit": ("memory_limit", f"Public tests exceeded {Job.memory_mb} MiB. Reduce memory usage."),
            "oversized job output": ("output_limit", f"Public tests exceeded {Job.output_bytes} output bytes. Reduce test output."),
        }
        if exc.reason not in limits:
            raise
        code, message = limits[exc.reason]
        return error(code, passed=False, snapshot=snapshot, output=message +
                     " The container was removed. You can debug and rerun the tests within the remaining budget.")
    return ok(passed=result.status == 0, output=result.stdout, snapshot=snapshot)


def submit(project, args):
    """Only approve the requested subset. No implicit grant for neighboring files."""
    files = set(args["files"])
    if (not files or not all(project.in_scope(path) for path in files)
            or not all(args[k].strip() for k in ("change", "compatibility", "checks"))):
        return ok(approved=False, reason="include valid project paths and brief plan details")
    project.adapter.allowed |= files
    project.approved = files
    return ok(approved=True, files=sorted(files))


PATH = field("Exact project-relative path with forward slashes, case sensitive.", minLength=1, maxLength=128)
TEXT = field("Literal UTF-8 text. Preserve intended line endings. Maximum file size 8192 bytes, no NUL.",
             maxLength=8192)
LIST = capability("list", "List all public project files.", {}, listing)
READ = capability("read", "Read a public text file in full. An absent public file returns missing_file.", {"path": PATH}, read)
SEARCH = capability("search", "Search public files for literal case-sensitive matches. Return up to 20 path and line-number pairs.",
                    {"term": field("Text within a line.", minLength=1, maxLength=120),
                     "offset": integer("Zero for the first match, then next.")}, search)
REPLACE = capability("replace", "Replace exactly one occurrence. Zero or multiple matches leave the file unchanged.",
                     {"path": PATH, "old": field("Exact nonempty substring.", minLength=1, maxLength=8192),
                      "new": TEXT}, replace)
WRITE = capability("write", "Set the entire contents of an authorized file, creating it if absent (16 files total).",
                   {"path": PATH, "text": TEXT}, lambda p, a: save(p, a["path"], a["text"]))
DIFF = capability("git_diff", "Preview the unified diff against the starting project, up to 4000 characters.",
                  {"offset": integer("Zero-based character offset. Start at zero and follow next.")}, diff)
TESTS = capability("run_tests", "Run all public unittest tests on the current snapshot. "
                   "Returns passed, output and snapshot digest. No command options.", {}, tests)
PLAN = capability("submit_plan", "Request approval before editing. List every path for this stage "
                  "and supply all three brief descriptions. Approval replaces the prior "
                  "edit scope. A rejected plan grants nothing.",
                  {"files": field("Distinct editable paths.", "array", items=PATH,
                                  minItems=1, uniqueItems=True, maxItems=12),
                   "change": field("Proposed design.", minLength=1),
                   "compatibility": field("How existing behavior is preserved.", minLength=1),
                   "checks": field("Planned regression coverage.", minLength=1)}, submit)
