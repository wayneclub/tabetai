"""One pause per provider after it limits requests.

The pause lives on disk, so a new command does not send requests while an
earlier one was just limited. Standard library only: handoff commands use it.
The cache belongs to the user account, so a command that overrides HOME still
sees the same pause.
"""
import json
import os
from pathlib import Path
import time

from tabetai.providers.profiles import LABELS

WAITS = (60, 300, 900, 1800, 3600)  # each repeated limit waits longer: asking too early only gets refused again
FIRST, LONGEST = WAITS[0], WAITS[-1]
WINDOW = 1800  # A limit this soon after the last pause ended counts as repeated.
REFUSED = 1800  # Automatic searches leave a provider alone this long after a 401 or 403.


def cache_dir():
    """HTTP pause, pace and page cache. TABETAI_CACHE_DIR wins; else the account home."""
    asked = os.environ.get("TABETAI_CACHE_DIR")
    if asked:
        return asked
    try:
        import pwd
        home = pwd.getpwuid(os.getuid()).pw_dir
    except (ImportError, AttributeError, KeyError, OSError):
        home = os.path.expanduser("~")
    return os.path.join(home, ".cache", "tabetai", "http")


def pause_dir():
    """Pauses and request spacing. A test with an empty cache sets TABETAI_PAUSE_DIR to keep heeding real limits."""
    return os.environ.get("TABETAI_PAUSE_DIR") or cache_dir()


class Cooldown:
    def __init__(self, provider="tabelog", *, directory=None, clock=time.time):
        self._path = Path(directory or pause_dir()) / (
            "cooldown.json" if provider == "tabelog" else f"cooldown-{provider}.json")
        self._refused = self._path.with_name(f"refused-{provider}.json")
        self._clock = clock

    def _state(self):
        try:
            state = json.loads(self._path.read_text(encoding="utf-8"))
            return {"until": float(state["until"]), "at": float(state["at"]), "count": int(state["count"])}
        except (OSError, ValueError, KeyError, TypeError):
            return {"until": 0.0, "at": 0.0, "count": 0}

    def start(self, retry_after=None):
        """Record one limit. The server's own wait wins when it is longer."""
        now, state = self._clock(), self._state()
        try:
            asked = min(LONGEST, int(retry_after))
        except (TypeError, ValueError):
            asked = 0
        if self.remaining():
            # Sent before the pause began: the same limit, not a new one.
            count, until = state["count"], max(state["until"], now + asked)
        else:
            count = state["count"] + 1 if now - max(state["at"], state["until"]) < WINDOW else 1
            until = now + max(asked, WAITS[min(count, len(WAITS)) - 1])
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self._path.with_suffix(f".{os.getpid()}.tmp")
            temporary.write_text(json.dumps({"until": until, "at": now, "count": count}), encoding="utf-8")
            temporary.replace(self._path)
        except OSError:
            pass  # This process still stops by itself.

    def refuse(self):
        """Record a refusal. Only automatic searches heed it: a retry the user asks for still goes out."""
        try:
            self._refused.parent.mkdir(parents=True, exist_ok=True)
            temporary = self._refused.with_suffix(f".{os.getpid()}.tmp")
            temporary.write_text(str(self._clock() + REFUSED), encoding="utf-8")
            temporary.replace(self._refused)
        except OSError:
            pass

    def refused(self):
        try:
            return 0 < float(self._refused.read_text(encoding="utf-8")) - self._clock() <= REFUSED
        except (OSError, ValueError):
            return False

    def remaining(self):
        left = self._state()["until"] - self._clock()
        return int(-(-left // 1)) if 0 < left <= LONGEST else 0

    @property
    def repeated(self):
        return self._state()["count"] > 1


def wait(cooldown, most=60, sleep=time.sleep):
    """Sleep until the pause ends, within one tool call. Sends nothing."""
    sleep(min(most, cooldown.remaining()))
    left = cooldown.remaining()
    return {"ready": not left, "retry_after_s": left}


def refusal(error):
    """Return the refusing status and the server's wait, looking through wrapped errors."""
    asked = (getattr(error, "payload", None) or {}).get("retry_after_s")
    while error is not None:
        status = getattr(error, "code", None)
        if status in (401, 403, 429):
            headers = getattr(error, "headers", None)
            return status, asked or (headers.get("Retry-After") if headers else None)
        error = error.__cause__
    return None, None


def optional(read, missing):
    """Return (value, whether it was read) for a part that may fail alone. A refusal still stops."""
    try:
        return read(), True
    except (OSError, ValueError, RuntimeError) as error:
        if refusal(error)[0]:
            raise
        return missing, False


def failure(error, cooldown=None):
    """Error JSON for the host. A provider refusal also says what to do next."""
    payload = dict(getattr(error, "payload", None) or {"error": str(error)})
    status, cause = payload.get("status"), error
    while cause is not None and status is None:
        status = getattr(cause, "code", None)
        cause = cause.__cause__
    if "next_step" in payload or status not in (401, 403, 429):
        return payload
    payload["status"] = status
    provider = payload.get("provider") or "tabelog"
    name = LABELS.get(provider, provider)
    if status != 429:
        return {**payload, "retry": "user", "next_step":
                f"Tell the user now that {name} refused access and nothing was found. Do not retry by yourself."}
    cooldown = cooldown or Cooldown(provider)
    left = cooldown.remaining()
    # A short single pause is worth waiting for. Anything more is the user's choice.
    once = not cooldown.repeated and left <= 2 * FIRST
    command = "wait" if provider == "tabelog" else f"wait --provider {provider}"
    return {**payload, "retry_after_s": left, "retry": "once" if once else "user", "next_step": (
        f"Tell the user now that {name} is busy and you will try again in about {left} seconds. Then run `{command}` "
        "until it prints ready, and repeat the same command once in a new directory." if once else
        f"Tell the user now that {name} is still limiting requests and to try again in about {-(-left // 60)} "
        "minutes. Offer a try-again button. Do not retry by yourself.")}
