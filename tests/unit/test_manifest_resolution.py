"""Exercise local Ollama layouts without relying on an operator's model store."""
from pathlib import Path
import json
import stat
from types import SimpleNamespace

import httpx
import pytest

from harness import audit, artifacts, models
from harness.inference import Failure, canonical


@pytest.fixture
def install(tmp_path, monkeypatch):
    """Write an independent store layout with a nested distribution like Ollama's."""
    monkeypatch.setenv("OLLAMA_MODELS", str(tmp_path))
    blobs = tmp_path / "blobs"
    blobs.mkdir()

    def layer(kind, data):
        key = audit.digest(data)
        (blobs / ("sha256-" + key)).write_bytes(data)
        return dict(mediaType=kind, digest="sha256:" + key, size=len(data))

    def write(relative, **fields):
        path = tmp_path / "manifests" / relative
        path.parent.mkdir(parents=True)
        weights = layer("application/vnd.ollama.image.model", b"weights")
        original = dict(config=layer("config", b"{}"), layers=[weights], **fields)
        payload = canonical(original)
        nested = layer("application/vnd.docker.distribution.manifest.v2+json", payload)
        path.write_bytes(canonical(dict(original, layers=[weights, nested])))
        return path, audit.digest(payload), blobs / ("sha256-" + audit.digest(b"weights"))

    return write


@pytest.mark.parametrize("tag,relative", [
    ("alpha:1", "registry.ollama.ai/library/alpha/1"),
    ("team/alpha:1", "registry.ollama.ai/team/alpha/1"),
    ("models.example/Team/Model.2:Q4_K_M", "models.example/Team/Model.2/Q4_K_M"),
    ("private/team/alpha:1", "private/team/alpha/1"),
])
def test_preview_and_execution_select_same_artifacts(install, tag, relative):
    path, expected, weights = install(relative)
    for verify in (False, True):
        assert artifacts.installed_artifact(tag, expected, verify=verify) == (
            path, audit.digest(path.read_bytes()), audit.digest(weights.read_bytes()), None)


@pytest.mark.parametrize("tag", [
    "../x:1", "host/team/../x:1", "/team/x:1", "host//x:1", "a/b/c/d:1",
    "host/team/x:..", "host/team/x:1.", "host/team./x:1", "host/team/NUL.gguf:1",
    "aux/team/x:1", "x:com1", "x:1:stream", r"C:\path\x:1", "https://host/team/x:1",
    "host/team/x:cloud", "host/team/x:7b-cloud", "x:" + "a" * 81,
])
def test_invalid_identity_before_store_access(monkeypatch, tag):
    monkeypatch.setattr(artifacts, "_store_file", lambda path: pytest.fail("store accessed"))
    with pytest.raises(Failure, match="invalid local identity"):
        artifacts.installed_artifact(tag, "a" * 64)


def test_no_fallback_to_prefixed_host(install):
    _, expected, _ = install("registry.ollama.ai/models.example/team/x/v")
    with pytest.raises(Failure, match="missing local artifact"):
        artifacts.installed_artifact("models.example/team/x:v", expected)


def test_nested_identity_and_blob_checks(install):
    _, expected, weights = install("host/team/x/v")
    tag = "host/team/x:v"
    with pytest.raises(Failure, match="local tag drift"):
        artifacts.installed_artifact(tag, "0" * 64, verify=False)
    weights.write_bytes(b"changed")
    with pytest.raises(Failure, match="artifact changed"):
        artifacts.installed_artifact(tag, expected)
    weights.write_bytes(b"short")
    with pytest.raises(Failure, match="missing local artifact"):
        artifacts.installed_artifact(tag, expected, verify=False)
    weights.unlink()
    with pytest.raises(Failure, match="missing local artifact"):
        artifacts.installed_artifact(tag, expected, verify=False)


@pytest.mark.parametrize("fields", [dict(remote_host="remote"), dict(remote_model="remote"),
                                    dict(runner="other")])
def test_reject_remote_or_unsupported_distribution(install, fields):
    _, expected, _ = install("host/team/x/v", **fields)
    with pytest.raises(Failure, match="local model distribution|unsupported local runner"):
        artifacts.installed_artifact("host/team/x:v", expected, verify=False)


@pytest.mark.parametrize("target", ["host", "manifest", "blob"])
def test_reparse_points_are_rejected(install, monkeypatch, target):
    # Simulate Windows reparse metadata without requiring symlink privileges.
    path, expected, weights = install("host/team/x/v")
    redirected = dict(host=path.parents[2], manifest=path, blob=weights)[target]
    original = Path.lstat

    def metadata(item):
        info = original(item)
        if item == redirected:
            return SimpleNamespace(st_mode=info.st_mode,
                                   st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        return info

    monkeypatch.setattr(Path, "lstat", metadata)
    with pytest.raises(Failure, match="redirected local artifact"):
        artifacts.installed_artifact("host/team/x:v", expected, verify=False)


@pytest.mark.parametrize("alias", ["Alpha:1", "library/alpha:1", "registry.ollama.ai/library/alpha:1"])
def test_ambiguous_inventory_before_lookup(monkeypatch, alias):
    def metadata(request):
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "test"})
        assert request.url.path == "/api/tags"
        return httpx.Response(200, json={"models": [{"name": "alpha:1"}, {"name": alias}]})

    client = httpx.Client
    monkeypatch.setattr(models.lifecycle, "listener", lambda: 1)
    monkeypatch.setattr(httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(metadata), **kw))
    with pytest.raises(ValueError, match="ambiguous tag"):
        models.discover(["alpha:1"], {}, {"alpha:1": {}})


@pytest.mark.parametrize("fault", ["remote tag", "remote show", "changed listener", "redirect", "timeout"])
def test_local_discovery_fails_closed(monkeypatch, fault):
    """Only local metadata may be requested, with no retry or redirect."""
    tag = "team/local:1"
    seen = []

    def respond(request):
        seen.append((request.method, str(request.url)))
        if request.url.path == "/api/version":
            return httpx.Response(200, json={"version": "test"})
        if request.url.path == "/api/tags":
            row = dict(name=tag, digest="a" * 64)
            if fault == "remote tag":
                row["remote_host"] = "example.invalid"
            return httpx.Response(200, json={"models": [row]})
        assert request.url.path == "/api/show" and json.loads(request.content) == {"model": tag}
        if fault == "redirect":
            return httpx.Response(307, headers={"Location": "https://example.invalid"})
        if fault == "timeout":
            raise httpx.ReadTimeout("synthetic timeout")
        return httpx.Response(200, json={"remote_model": "other"} if fault == "remote show" else {})

    client = httpx.Client
    owners = iter([1, 2])
    monkeypatch.setattr(models.lifecycle, "listener", owners.__next__)
    monkeypatch.setattr(httpx, "Client", lambda **kw: client(transport=httpx.MockTransport(respond), **kw))
    monkeypatch.setattr(artifacts, "installed_artifact", lambda *a, **kw: (None, "w", "m", None))
    errors = {"remote tag": ValueError, "remote show": Failure, "changed listener": ValueError,
              "redirect": httpx.HTTPStatusError, "timeout": httpx.ReadTimeout}
    with pytest.raises(errors[fault]):
        models.discover([tag], {}, {tag: {}})
    expected = [("GET", "http://127.0.0.1:11434/api/version"), ("GET", "http://127.0.0.1:11434/api/tags")]
    if fault != "remote tag":
        expected.append(("POST", "http://127.0.0.1:11434/api/show"))
    assert seen == expected
