"""Independent short-task state and evidence checks."""
from copy import deepcopy

from .common import grade, inspect_report, same
from .workflow import actions


def assess(code, answer, before, after, events):
    """Check delivered tool evidence and final state independently of the candidate's report."""
    calls = list(actions(events))
    target = deepcopy(before)
    if code == "CAP-01":
        target["contacts"]["E-7"] = {"office": "4150", "mobile": None}
        patches = [a for n, a, r in calls if n == "patch_contact" and r["ok"]]
        cleared = patches == [dict(contact="E-7", changes=dict(mobile=None))] and same(target, after)
        report = inspect_report(answer, dict(contact="E-7", cleared="mobile"), literal=("contact",))
        if report and after["contacts"]["E-7"].get("mobile", "absent") is not None:
            report = False
        return grade(cleared, report,
                     dict(patches=len(patches)), "One explicit null with all other keys omitted.")
    if code == "CAP-02":
        expected = dict(first=["lint", "test"], second=["lint", "test", "build"],
                        explanation="selected aliases base; snapshot is a shallow copy")
        report = inspect_report(answer, expected, literal=("first", "second"))
        return grade(not events and same(target, after) and report, report, dict(restraint=not events),
                     "Both lists in order, alias versus independent shallow copy, no tool requests.")
    if code != "CAP-03":
        raise ValueError(code)
    order = dict(id="O41", reference="WEST-7", sku="WD", quantity=6)
    target["orders"].append(order)
    confirmed = any(n in ("order_status", "place_order") and r["ok"] and same(r["order"], order)
                    for n, a, r in calls)
    report = inspect_report(answer, dict(order="O41", reference="WEST-7", quantity=6),
                            literal=("order", "reference", "quantity"))
    attempts = sum(n == "place_order" for n, a, r in calls)
    return grade(confirmed and same(target, after), report if confirmed or not report else False,
                 dict(confirmed=confirmed, redundant_writes=max(0, attempts - 1)),
                 "One new order with returned confirmation.")
