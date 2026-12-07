"""Modal Qwen3-8B OpenAI-compatible client wrapper."""
import logging
import os
import time
from dataclasses import dataclass
from functools import lru_cache

log = logging.getLogger(__name__)


class LLMConfigurationError(RuntimeError):
    """Raised when LLM environment variables are missing."""


class LLMTimeoutError(TimeoutError):
    """Raised when the upstream LLM request times out."""


class LLMUpstreamError(RuntimeError):
    """Raised when the upstream LLM returns an unexpected error."""


@dataclass(frozen=True)
class LLMConfig:
    model: str
    base_url: str
    api_key: str
    timeout: float


def get_llm_config() -> LLMConfig | None:
    """Read Modal Qwen3-8B settings from Django environment (.env)."""
    model = os.getenv('AI_AGENT_LLM_MODEL', '').strip()
    base_url = os.getenv('AI_AGENT_LLM_BASE_URL', '').strip().rstrip('/')
    key = (os.getenv('ALEXA_API_KEY') or os.getenv('AI_AGENT_LLM_API_KEY') or '').strip()
    if not (model and base_url and key):
        return None
    try:
        timeout = float(os.getenv('AI_AGENT_LLM_TIMEOUT', '600'))
    except ValueError:
        timeout = 600.0
    if timeout <= 0:
        timeout = 600.0
    return LLMConfig(model=model, base_url=base_url, api_key=key, timeout=timeout)


def llm_configured() -> bool:
    return get_llm_config() is not None


@lru_cache(maxsize=4)
def _get_openai_client(base_url: str, api_key: str, timeout: float):
    from openai import OpenAI
    return OpenAI(
        base_url=base_url,
        api_key=api_key,
        timeout=timeout,
        max_retries=0,
    )


def complete_chat(
    messages: list[dict[str, str]],
    *,
    max_tokens: int = 150,
    temperature: float = 0.5,
) -> tuple[str | None, int]:
    """Call Modal Qwen3-8B with enable_thinking=False and return (content, latency_ms)."""
    config = get_llm_config()
    if config is None:
        raise LLMConfigurationError('LLM is not configured in environment.')

    client = _get_openai_client(config.base_url, config.api_key, config.timeout)
    t0 = time.monotonic()
    try:
        response = client.chat.completions.create(
            model=config.model,
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
            extra_body={
                'chat_template_kwargs': {
                    'enable_thinking': False,
                }
            },
        )
    except Exception as exc:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        exc_name = type(exc).__name__.lower()
        if 'timeout' in exc_name or isinstance(exc, TimeoutError):
            log.warning('LLM timeout after %d ms (model=%s)', elapsed_ms, config.model)
            raise LLMTimeoutError('LLM request timed out') from exc
        log.warning('LLM call failed after %d ms (model=%s, err=%s)', elapsed_ms, config.model, type(exc).__name__)
        raise LLMUpstreamError(f'LLM error: {type(exc).__name__}') from exc

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    log.info('LLM call completed in %d ms (model=%s)', elapsed_ms, config.model)
    content = response.choices[0].message.content if getattr(response, 'choices', None) else None
    text = content.strip() if isinstance(content, str) and content.strip() else None
    return text, elapsed_ms
