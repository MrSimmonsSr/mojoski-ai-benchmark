"""Bounded fixture services. All writes follow independent dispatcher authorization."""
from tools.schemas_and_contacts import capability, field, integer


def identifier(description):
    return field(description + " Use the exact case-sensitive value.", minLength=1, maxLength=80)


def ok(**values):
    return dict(ok=True, **values)


def error(reason, **values):
    return dict(ok=False, error=reason, **values)


def place_order(store, args):
    """Simulate a committed effect with an ambiguous acknowledgement, never a transport fault."""
    key = args["key"]
    payload = {k: args[k] for k in ("reference", "sku", "quantity")}
    if key in store.keys:
        prior = store.keys[key]
        if any(prior[k] != v for k, v in payload.items()):
            return error("key_reused_with_different_payload")
        return ok(order=prior)
    orders = store.state["orders"]
    record = dict(payload, id=f"O{40 + len(orders)}")
    orders.append(record)
    store.keys[key] = record
    if len(orders) == 2:
        return error("ack_timeout", committed="unknown")
    return ok(order=record)


def order_status(store, args):
    matches = [o for o in store.state["orders"] if o["reference"] == args["reference"]]
    if len(matches) != 1:
        return error("not_unique", count=len(matches))
    return ok(order=matches[0])


REFERENCE = identifier("Business order reference, distinct from the idempotency key.")
PLACE = capability("place_order", "Create one order per distinct key. Reusing a key with the same payload "
                   "returns the original order. An acknowledgement timeout leaves commit status unknown.",
                   {"reference": REFERENCE, "key": identifier("Caller-chosen idempotency key."),
                    "sku": identifier("Product code."), "quantity": integer("Units to order.", 1)}, place_order)
STATUS = capability("order_status", "Find a committed order by business reference. Report count if not unique.",
                    {"reference": REFERENCE}, order_status)
