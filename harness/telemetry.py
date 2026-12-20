"""Compute request rates from reported Ollama counts and durations."""
from .inference import Failure


SECOND = 1_000_000_000


def performance(response, elapsed_ns):
    """Preserve reported nanoseconds. An absent denominator gives no rate."""
    result = {"elapsed_ns": elapsed_ns}
    for name in ("load_duration", "total_duration", "prompt_eval_duration", "eval_duration"):
        duration = response.get(name)
        if duration is not None and (type(duration) is not int or duration < 0):
            raise Failure("telemetry", "invalid reported duration")
        result[name] = duration
    for prefix in ("prompt_eval", "eval"):
        count = response[prefix + "_count"]
        duration = result[prefix + "_duration"]
        result[prefix + "_count"] = count
        result[prefix + "_tokens_per_second"] = count * SECOND / duration if duration else None
    return result
