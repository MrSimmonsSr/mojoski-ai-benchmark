"""Read local model metadata and resolve bounded native request options."""
import math
import ntpath
import re

import httpx

from . import artifacts, lifecycle
from .inference import Failure
from .ollama_adapter import decode

ORIGIN = "http://127.0.0.1:11434/api/"
INFERENCE_GENERATION_LIMIT = 2048

# Upper bounds enforce supported per-send options within exercise resource ceilings.
LIMITS = dict(num_ctx=(int, 1, 65536), num_predict=(int, 1, 32768),
              temperature=(float, 0, 2), top_p=(float, 0, 1), top_k=(int, 0, 2**31-1),
              presence_penalty=(float, -2, 2), repeat_penalty=(float, 0, 2))
TAG = re.compile(r"(?:(?:(?P<host>\w[\w.-]{0,254})/)?(?P<namespace>\w[\w-]{0,79})/)?"
                 r"(?P<model>\w[\w.-]{0,79}):(?P<tag>\w[\w.-]{0,79})", re.ASCII)


def local_entry(row):
    """Reject remote aliases even when the tag matches the local inventory."""
    if not isinstance(row, dict) or row.get("remote_host") or row.get("remote_model"):
        raise Failure("identity", "missing or remote model metadata")


def manifest_parts(tag):
    """Expand Ollama's omitted host and namespace only for local Windows lookup."""
    match = TAG.fullmatch(tag) if isinstance(tag, str) else None
    if not match or tag.lower().endswith((":cloud", "-cloud")):
        return None
    # Ollama parses from the right. A single prefix always names a namespace.
    host, namespace, model, version = match.groups()
    parts = (host or "registry.ollama.ai", namespace or "library", model, version)
    if any(ntpath.isreserved(part) for part in parts):
        return None
    return parts


def value(key, raw):
    """Parse a supported native option; reject invalid, non-finite or out-of-range values."""
    if key == "think":
        if str(raw).lower() in ("true", "false"):
            return str(raw).lower() == "true"
        raise ValueError("think must be true or false")
    if key not in LIMITS:
        raise ValueError(f"unsupported model option {key}")
    kind, low, high = LIMITS[key]
    try:
        number = kind(str(raw))
        if math.isfinite(number) and low <= number <= high:
            return number
    except (ValueError, OverflowError):
        pass
    raise ValueError(f"{key} requires {kind.__name__} in [{low}, {high}]")


def configured(show):
    """Read explicit supported options; leave templates, stop strings and other settings to Ollama."""
    params = show.get("parameters") or {}
    if isinstance(params, str):
        params = (line.split(None, 1) for line in params.splitlines())
    else:
        if not isinstance(params, dict):
            raise ValueError("unsupported installed parameter format")
        params = params.items()
    result = {}
    for pair in params:
        if len(pair) == 2 and pair[0] in (*LIMITS, "think"):
            key, raw = pair
            if key in result:
                raise ValueError(f"duplicate installed option {key}")
            result[key] = raw
    return result


def suite_settings(profile, suite):
    """Preserve resolved native options; only the inference output workload is fixed."""
    values, sources = profile["settings"].copy(), profile["sources"].copy()
    # The output limit defines the bounded inference workload, not a sampling
    # preference. Capability is not a thinking setting; omit undeclared options.
    if suite == "inference" and sources.get("num_predict") not in ("model", "global"):
        values["num_predict"], sources["num_predict"] = INFERENCE_GENERATION_LIMIT, "workload"
    if values["num_predict"] > values["num_ctx"]:
        raise ValueError("set --num-predict no higher than --num-ctx")
    return values, sources


def resolve(row, show, common, scoped, *, inference_only=False):
    """Resolve each option once, keeping effective values separate from their origins."""
    tag = row["name"]
    local_entry(show)
    if (show.get("digest", row["digest"]) != row["digest"]
            or any(show.get(k, tag) != tag for k in ("model", "name"))):
        raise ValueError(f"{tag} changed during discovery")
    info = show.get("model_info") or {}
    capacity = info.get(str(info.get("general.architecture")) + ".context_length")
    caps = show.get("capabilities") or []
    if caps and "completion" not in caps:
        raise ValueError(f"{tag} does not advertise completion")
    settings, sources = {}, {}
    for source, options in (("fallback", dict(num_ctx=65536, num_predict=32768)),
                            ("installed", configured(show)), ("global", common), ("model", scoped)):
        for key, raw in options.items():
            settings[key], sources[key] = raw, source
    settings = {k: value(k, v) for k, v in settings.items()}
    profile = dict(digest=row["digest"], capabilities=caps, capacity=capacity,
                   settings=settings, sources=sources)
    effective, _ = suite_settings(profile, "inference" if inference_only else "agentic")
    if effective.get("think") and "thinking" not in caps:
        raise ValueError(f"{tag} does not advertise thinking")
    if capacity is not None and (type(capacity) is not int or capacity < 1):
        raise ValueError("invalid advertised context capacity")
    if capacity and settings["num_ctx"] > capacity:
        raise ValueError(f"{tag} advertises at most {capacity} tokens. Set --num-ctx and --num-predict")
    return profile


def discover(tags, common, scoped, *, inference_only=False):
    """Only tags, version and show before the lifecycle monitor takes ownership."""
    for tag in tags:
        if not manifest_parts(tag):
            raise ValueError(f"Invalid model name {tag!r}. Use the exact local name:tag from "
                             "mojoski-ai models")
    owner = lifecycle.listener()
    with httpx.Client(base_url=ORIGIN, trust_env=False, timeout=15) as client:
        def metadata(route, tag=None):
            response = client.post(route, json={"model": tag}) if tag else client.get(route)
            response.raise_for_status()
            return decode(response.content)

        version = metadata("version")["version"]
        installed = {}
        identities = set()
        for row in metadata("tags")["models"]:
            tag = row["name"]
            parts = manifest_parts(tag)
            if row.get("remote_host") or row.get("remote_model") or not parts:
                continue
            # Different display names can alias the same case-insensitive store path.
            identity = tuple(part.lower() for part in parts)
            if identity in identities or row.get("model", tag) != tag:
                raise ValueError(f"ambiguous tag {tag}")
            identities.add(identity)
            installed[tag] = row
        missing = [tag for tag in tags if tag not in installed]
        if missing:
            raise ValueError(f"Not installed locally: {', '.join(missing)}. "
                             f"Installed local tags: {', '.join(sorted(installed)) or '(none)'}")
        if not tags:
            print("\nINSTALLED LOCAL MODELS\n" + "-" * 72)
            if not installed:
                print("  No local Ollama models found.")
            for tag, row in installed.items():
                quant = (row.get("details") or {}).get("quantization_level") or "unknown"
                print(f"\n  {tag}")
                print(f"    Quantization: {quant}")
                print(f"    Size:         {row.get('size', 'unknown')} bytes")
                print(f"    Digest:       {row['digest']}")
            print("\nUse the exact model tag with --model.")
        result = {}
        for tag in tags:
            row = installed[tag]
            # Bind the installed distribution before consulting its configured settings.
            _, wrapper, artifact, draft = artifacts.installed_artifact(tag, row["digest"], verify=False)
            profile = resolve(row, metadata("show", tag), common, scoped[tag], inference_only=inference_only)
            result[tag] = dict(profile, wrapper=wrapper, artifact=artifact, draft=draft, ollama=version)
        if lifecycle.listener() != owner:
            raise ValueError("local Ollama service changed during discovery")
        return result
