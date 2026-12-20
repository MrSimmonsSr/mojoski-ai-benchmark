"""Corrupt exchanges to prove the wire comparator can detect drift."""
import copy
import json

import httpx
import pytest


@pytest.mark.parametrize("field", ["shift", "schema", "seed", "history", "type"])
def test_oracle_detects_corruption(native, wire, field):
    expected = json.loads((native / "requests.json").read_bytes())[1]
    actual = copy.deepcopy(expected)
    url = "http://127.0.0.1:11434/api/chat"
    wire(httpx.Request("POST", url, json=actual), expected)
    if field == "shift":
        actual["shift"] = True
    elif field == "schema":
        del actual["tools"][0]["function"]["parameters"]["additionalProperties"]
    elif field == "seed":
        actual["options"]["seed"] += 1
    elif field == "history":
        del actual["messages"][2]["thinking"]
    else:
        actual["think"] = 1
    with pytest.raises(AssertionError):
        wire(httpx.Request("POST", url, json=actual), expected)
