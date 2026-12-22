"""Shared tool schemas and contact capabilities."""
from tools.registry import Tool


def field(description, kind="string", **rules):
    """Keep type and meaning together, including inside nested objects and arrays."""
    return dict(type=kind, description=description, **rules)


def integer(description, minimum=0):
    return field(description + " Use a JSON integer literal, without a decimal or exponent.",
                 "integer", minimum=minimum)


def schema(properties, *, required=None):
    return dict(type="object", properties=properties, additionalProperties=False,
                required=list(properties) if required is None else required)


def capability(name, description, properties, execute):
    return Tool({"name": name, "description": description,
                 "inputSchema": {"json": schema(properties)}}, execute)


def patch_contact(store, args):
    """Apply only supplied keys. Explicit null remains a present field."""
    key = args["contact"]
    updated = store["contacts"][key] | args["changes"]
    store["contacts"][key] = updated
    return dict(ok=True, contact=key, fields=updated)


CONTACT = field("Exact contact ID including its prefix and hyphen.")
CHANGES = schema({key: field(f"New {key} extension as text, or JSON null to clear it. "
                             "Omit to preserve presence and value.", ["string", "null"], minLength=1)
                  for key in ("mobile", "office", "pager")}, required=[])
PATCH = capability("patch_contact", "Update supplied fields of one contact in the disposable store. "
                   "Null stores a cleared field even when previously absent.", {
                       "contact": CONTACT,
                       "changes": dict(CHANGES, minProperties=1, description="Only fields to change."),
                   }, patch_contact)
CONTACT_READ = capability("read_contact", "Read all present fields of one contact.", {"contact": CONTACT},
                          lambda s, a: dict(ok=True, fields=s["contacts"][a["contact"]]))