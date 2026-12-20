"""Validate local Ollama distribution manifests and their referenced blobs."""
import hashlib
import os
from pathlib import Path
import re
import stat

from .audit import digest
from .inference import Failure
from .ollama_adapter import decode
from .runner_observer import require


def _store_file(path):
    """Reject redirected store ancestors and leaves before reading manifests or blobs."""
    for component in (*reversed(path.parents), path):
        try:
            info = component.lstat()
        except FileNotFoundError as exc:
            raise Failure("identity", "missing local artifact") from exc
        require(not stat.S_ISLNK(info.st_mode) and
                not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
                "redirected local artifact")
    require(stat.S_ISREG(info.st_mode), "expected local artifact file")
    return path


def installed_artifact(tag, expected, *, verify=True):
    """Check local and nested distributions. Preview skips hashing weight files."""
    from .models import manifest_parts
    parts = manifest_parts(tag)
    require(parts and re.fullmatch("[a-f0-9]{64}", expected), "invalid local identity")
    base = Path(os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama" / "models")
    path = _store_file(base.joinpath("manifests", *parts))
    raw = path.read_bytes()
    wrapper = decode(raw)
    layers = wrapper["layers"]
    require(layers and not wrapper.get("remote_host") and not wrapper.get("remote_model"),
            "expected a local model distribution")
    direct = digest(raw) == expected
    require(direct or layers[-1]["digest"] == "sha256:" + expected, "local tag drift")
    for entry in [wrapper["config"], *layers]:
        key = entry["digest"]
        require(re.fullmatch("sha256:[a-f0-9]{64}", key), "invalid artifact key")
        blob = _store_file(base / "blobs" / key.replace(":", "-"))
        require(blob.stat().st_size == entry["size"], "missing local artifact")
        if verify:
            with blob.open("rb") as stream:
                require(hashlib.file_digest(stream, "sha256").hexdigest() == key[7:], "artifact changed")
    if not direct:
        require(blob.stat().st_size < 4_000_000, "invalid distribution manifest")
    original = wrapper if direct else decode(blob.read_bytes())
    require(wrapper.get("runner") in (None, "llamacpp"), "unsupported local runner")
    n = len(original["layers"])
    require(original == dict(wrapper, layers=layers[:n])
            and all(e["mediaType"].endswith("v2+json") for e in layers[n:]), "distribution drift")
    require(not original.get("remote_host") and not original.get("remote_model"), "local provenance")
    model, = [e["digest"][7:] for e in original["layers"]
              if e["mediaType"] == "application/vnd.ollama.image.model"]
    drafts = [e["digest"][7:] for e in original["layers"] if e["mediaType"].endswith(".draft")]
    require(len(drafts) <= 1, "ambiguous draft identity")
    return path, digest(raw), model, next(iter(drafts), None)
