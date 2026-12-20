"""Versioned boundary for native assistant messages retained for replay."""
from harness.inference import Failure


VERSION = "v1"


def validate_assistant(message):
    """Accept a complete text assistant turn without rewriting its native fields.

    The offline fixtures exercise call IDs and function indexes beyond the
    Ollama 0.6.5 client declarations. Omitted metadata stays absent. An
    explicit null is unsupported at this layer. Envelope telemetry is private.
    """
    if (not isinstance(message, dict)
            or message.keys() - {"role", "content", "thinking", "tool_calls"}
            or message.get("role") != "assistant"
            or not isinstance(message.get("content"), str)
            or not isinstance(message.get("thinking", ""), str)
            or not isinstance(message.get("tool_calls", []), list)):
        raise Failure("protocol", "unsupported assistant message")

    for call in message.get("tool_calls", []):
        if (not isinstance(call, dict) or call.keys() - {"id", "function"}
                or not isinstance(call.get("id", ""), str)):
            raise Failure("protocol", "unsupported tool call")
        function = call.get("function")
        if (not isinstance(function, dict)
                or function.keys() - {"index", "name", "arguments"}
                or not isinstance(function.get("name"), str)):
            raise Failure("protocol", "unsupported function")
        index = function.get("index", 0)
        if type(index) is not int or index < 0:
            raise Failure("protocol", "invalid function index")
        # Stop at the arguments boundary. Projection classifies missing or
        # invalid inputs against the selected schema, including nested keys.
