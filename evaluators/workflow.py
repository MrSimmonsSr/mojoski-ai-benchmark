"""Checks ordered before/after each native tool batch."""
import json
import re


def rounds(events):
    """Yield one completed tool batch per native assistant response.

    The adapter assigns the permit index and ordinal independently of native IDs.
    A completed session delivered each batch before the next main inference.
    Summaries may leave gaps in indices but cannot supply a tool observation.
    """
    index, batch, ordinal_expected = -1, [], 0
    for event in events:
        if event.stage == "execute" and event.result is not None:
            use = json.loads(event.use)
            match = re.fullmatch(r"call_([0-9]+)_([0-9]+)", use["toolUseId"])
            if not match:
                raise ValueError("missing host tool round")
            turn, ordinal = map(int, match.groups())
            if turn != index:
                if turn < index:
                    raise ValueError("out-of-order tool round")
                if batch:
                    yield batch
                index, batch, ordinal_expected = turn, [], 0
            if ordinal != ordinal_expected:
                raise ValueError("incomplete tool round")
            # Retrieval occupies an ordinal but never supplies domain evidence.
            ordinal_expected += 1
            if use["name"] != "retrieve_context":
                batch.append((use["name"], use["input"], json.loads(event.result)))
    if batch:
        yield batch


def actions(events):
    """Flatten only for checks that do not depend on when the candidate learned a fact."""
    for batch in rounds(events):
        yield from batch


