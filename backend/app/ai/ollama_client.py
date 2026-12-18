import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:1.7b")
OLLAMA_TIMEOUT = int(os.getenv("OLLAMA_TIMEOUT", "120"))

DEFAULT_MAX_TOKENS = 256
MAX_GENERATION_TOKENS = 512


def generate_response(
    prompt: str,
    *,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    system_prompt: str | None = None,
    response_schema: dict[str, object] | None = None,
) -> str:
    """Generate a response using the configured Ollama model."""

    if isinstance(max_tokens, bool) or not isinstance(max_tokens, int):
        raise TypeError("Maximum tokens must be an integer.")

    if not 1 <= max_tokens <= MAX_GENERATION_TOKENS:
        raise ValueError(
            f"Maximum tokens must be between 1 and " f"{MAX_GENERATION_TOKENS}."
        )

    payload: dict[str, object] = {
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "think": False,
        "options": {
            "temperature": 0.2,
            "num_predict": max_tokens,
        },
    }

    if system_prompt is not None:
        payload["system"] = system_prompt

    if response_schema is not None:
        payload["format"] = response_schema

    request = Request(
        url=f"{OLLAMA_URL}/api/generate",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urlopen(request, timeout=OLLAMA_TIMEOUT) as response:
            result = json.load(response)

    except HTTPError as exc:
        raise RuntimeError(f"Ollama returned HTTP error {exc.code}.") from exc

    except TimeoutError as exc:
        raise RuntimeError("Ollama response timed out.") from exc

    except URLError as exc:
        raise RuntimeError("Unable to connect to the Ollama server.") from exc

    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise RuntimeError("Ollama returned invalid JSON.") from exc

    if not isinstance(result, dict):
        # Keep external service errors consistent.
        raise RuntimeError("Ollama returned an invalid response.")  # noqa: TRY004

    generated_text = result.get("response")

    if not isinstance(generated_text, str) or not generated_text.strip():
        raise RuntimeError("Ollama returned an invalid or empty response.")

    if result.get("done_reason") == "length":
        raise RuntimeError("Ollama response was truncated.")

    return generated_text
