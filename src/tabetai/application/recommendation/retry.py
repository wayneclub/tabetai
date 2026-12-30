"""Retry transient failures without replaying refusals."""

import time

# Recommendation lookups may be retried on transient failures, but never
# endlessly: at most 3 attempts in total (first try + up to 2 retries).
# After the 3rd failure the caller reports the failure reason to the user
# instead of trying again. 401/403/429 are a hard stop (rate limiting /
# blocked) and are never retried; neither are validation errors.
MAX_RECOMMEND_ATTEMPTS = 3
_RETRYABLE_HTTP = {408, 425, 500, 502, 503, 504}


class RecommendFailed(Exception):
    """Recommendation failed; ``payload`` is the CLI error JSON body."""

    def __init__(self, payload):
        super().__init__(payload["error"])
        self.payload = payload


def _is_retryable(exc):
    code = getattr(exc, "code", None)  # HTTPError, or a provider's own API error
    if code is not None:
        return code in _RETRYABLE_HTTP
    return isinstance(exc, OSError)  # network error / timeout / reset


def recommend_with_retry(run, *, max_attempts=MAX_RECOMMEND_ATTEMPTS, sleep=time.sleep):
    """Run one recommendation lookup with a hard cap of 3 attempts.

    Transient failures (network errors, timeouts, HTTP 408/425/5xx) are
    retried with a short backoff; anything else fails immediately. On
    final failure raises RecommendFailed carrying the attempt count and
    every failure reason, so the agent can tell the user why it failed
    rather than retrying forever.
    """
    max_attempts = max(1, min(int(max_attempts), MAX_RECOMMEND_ATTEMPTS))
    errors = []
    for attempt in range(1, max_attempts + 1):
        try:
            return run()
        except Exception as exc:
            errors.append(str(exc) or exc.__class__.__name__)
            if attempt >= max_attempts or not _is_retryable(exc):
                told = getattr(exc, "payload", None) or {}
                raise RecommendFailed(
                    {
                        **{key: told[key] for key in ("provider", "reason", "choices", "next_step") if told.get(key)},
                        "error": errors[-1],
                        "failure_reason": errors[-1],
                        "attempts": attempt,
                        "max_attempts": max_attempts,
                        "retry_exhausted": attempt >= max_attempts and _is_retryable(exc),
                        "errors": errors,
                    }
                ) from exc
            sleep(float(attempt))  # 1s, then 2s backoff
