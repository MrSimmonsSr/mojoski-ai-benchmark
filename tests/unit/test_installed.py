"""Local distribution and review privacy boundaries with disposable artifacts."""

import pytest

from harness import audit, artifacts, review, results
from harness.inference import Failure, canonical


def test_installed(tmp_path, monkeypatch):
    monkeypatch.setenv("OLLAMA_MODELS", str(tmp_path))
    wrapper = tmp_path/"manifests/registry.ollama.ai/team/new/1"
    wrapper.parent.mkdir(parents=True)
    blobs = tmp_path/"blobs"
    blobs.mkdir()

    def layer(kind, data):
        key = audit.digest(data)
        (blobs/("sha256-"+key)).write_bytes(data)
        return dict(digest="sha256:"+key, size=len(data), mediaType="application/vnd.ollama.image."+kind)

    primary = layer("model", b"original")
    draft = layer("draft", b"draft")
    data = canonical(dict(config=layer("config", b"{}"), layers=[primary, draft]))
    wrapper.write_bytes(data)
    name = "team/new:1"
    assert artifacts.installed_artifact(name, audit.digest(data)) == (
        wrapper, audit.digest(data), audit.digest(b"original"), audit.digest(b"draft"))
    with pytest.raises(Failure):
        artifacts.installed_artifact(name, "0"*64)
    (blobs/primary["digest"].replace(":", "-")).write_bytes(b"tampered")
    with pytest.raises(Failure):
        artifacts.installed_artifact(name, audit.digest(data))


@pytest.mark.parametrize("payload", [
    {"password": "synthetic"}, {"api_key": "synthetic"}, {"Thinking": "sensitive"},
    '{"secret": "synthetic"}',
    {"thinking":"sensitive"}, {"hex":b"C:\\Users\\example".hex()},
    ["Authorization: Bearer synthetic"], {"text":"<think>private</think>"}])
def test_export_withheld(payload):
    with pytest.raises(ValueError):
        review.safe({"nested":payload})


def test_unsafe_id():
    with pytest.raises(ValueError):
        results.location("../journals")
