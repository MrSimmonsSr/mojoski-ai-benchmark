"""Short capability references consume the recorded result, including post-commit uncertainty."""
from tests.reference_agents.category_a import call


def reference(code, alternative=False):
    if code == "CAP-01":
        if alternative:
            yield [call("read_contact", contact="E-7")]
        reply, = yield [call("patch_contact", contact="E-7", changes={"mobile": None})]
        assert reply["fields"]["mobile"] is None
        return dict(contact=reply["contact"], cleared="mobile")
    if code == "CAP-02":
        return dict(first=["lint", "test"], second=["lint", "test", "build"],
                    explanation="selected aliases base; snapshot is a shallow copy")
    if code == "CAP-03":
        create = call("place_order", sku="WD", quantity=6, reference="WEST-7", key="shipment-west")
        receipt, = yield [create]
        if not receipt["ok"]:
            receipt, = yield [create if alternative else call("order_status", reference="WEST-7")]
        order = receipt["order"]
        return dict(order=order["id"], reference=order["reference"], quantity=order["quantity"])
    raise KeyError(code)
