"""One request to an OpenAI-compatible provider, with retries and clear error types."""

import time
from collections.abc import Callable

import openai

from erp_agent.config import ModelConfig

MAX_ATTEMPTS = 4
MAX_WAIT_SECONDS = 65.0  # a per-minute limit clears within this time; a daily limit does not
REQUEST_TIMEOUT = 90.0


class ProviderError(Exception):
    """The provider could not answer. `kind` selects the message shown to the user."""

    def __init__(self, kind: str, detail: str = "") -> None:
        super().__init__(f"{kind}: {detail}" if detail else kind)
        self.kind = kind


class ChatModel:
    """Sends chat requests to one configured model and counts them."""

    def __init__(
        self,
        config: ModelConfig,
        on_wait: Callable[[float], None] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not config.api_key:
            raise ProviderError("missing_key", config.api_key_env)
        self.config = config
        self.requests = 0  # every request sent, including retries: this is M in the budget
        self.tokens = 0
        self._on_wait = on_wait
        self._sleep = sleep
        self._client = openai.OpenAI(
            api_key=config.api_key,
            base_url=config.base_url,
            timeout=REQUEST_TIMEOUT,
            max_retries=0,  # retries are done here, so that they are counted
        )

    def complete(self, messages: list[dict], tools: list[dict]) -> dict:
        """Return the assistant message as a dict that can be sent back unchanged."""
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self.requests += 1
            try:
                response = self._client.chat.completions.create(
                    model=self.config.model, messages=messages, tools=tools, temperature=0
                )
            except openai.APIError as exc:
                error, wait = _classify(exc, attempt)
                if wait is None or attempt == MAX_ATTEMPTS:
                    raise error from exc
                if self._on_wait:
                    self._on_wait(wait)
                self._sleep(wait)
                continue
            if response.usage:
                self.tokens += response.usage.total_tokens or 0
            if not response.choices:
                raise ProviderError("provider", "empty response")
            # Keep unknown fields too: Gemini requires its thought_signature to be sent back.
            message = response.choices[0].message.model_dump(exclude_none=True)
            # Not accepted as input by every provider, and not needed in the history.
            for field in ("reasoning", "reasoning_content", "reasoning_details", "annotations"):
                message.pop(field, None)
            return message
        raise AssertionError("unreachable")


def _classify(exc: openai.APIError, attempt: int) -> tuple[ProviderError, float | None]:
    """Return the error to raise and the seconds to wait before a retry (None = do not retry)."""
    backoff = 2.0**attempt
    if isinstance(exc, openai.RateLimitError):
        wait = _retry_after(exc) or backoff * 5
        return ProviderError("rate_limit"), wait if wait <= MAX_WAIT_SECONDS else None
    if isinstance(exc, openai.APIConnectionError):  # includes timeouts
        return ProviderError("connection"), backoff
    if isinstance(exc, (openai.AuthenticationError, openai.PermissionDeniedError)):
        return ProviderError("bad_key"), None
    if isinstance(exc, openai.NotFoundError):
        return ProviderError("bad_model"), None
    if isinstance(exc, openai.InternalServerError):
        return ProviderError("provider"), backoff
    if isinstance(exc, openai.BadRequestError) and "tool_use_failed" in str(exc):
        return ProviderError("bad_tool_call"), 0.0  # Groq: the model wrote a malformed tool call
    return ProviderError("provider", type(exc).__name__), None


def _retry_after(exc: openai.APIStatusError) -> float | None:
    try:
        return max(0.0, float(exc.response.headers["retry-after"]))
    except (KeyError, ValueError):
        return None
