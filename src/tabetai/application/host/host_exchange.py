"""File handoff between a host and one recommendation run.

Standard library only: the two host commands import nothing else, so they
start in tens of milliseconds while the detached run loads the application.
"""
import json
import os
import re
from pathlib import Path
import sys
import time


class RunFailed(Exception):
    """A detached run stopped. ``payload`` is its error JSON."""

    def __init__(self, payload):
        super().__init__(payload["error"])
        self.payload = payload


class Exchange:
    """One private directory per run. Both sides publish by atomic rename."""

    def __init__(self, directory, *, timeout=900, destination=None):
        self.destination = destination
        self.timeout = timeout
        directory.mkdir(mode=0o700, parents=True, exist_ok=False)
        self.root = directory
        (directory / "run.pid").write_text(str(os.getpid()), encoding="utf-8")

    def publish(self, name, data):
        if self.destination and isinstance(data, dict):
            data = {**data, "destination": self.destination}
        tmp = self.root / (name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        tmp.replace(self.root / (name + ".json"))

    def receive(self, name, limit=4096):
        path = self.root / (name + ".json")
        deadline = time.monotonic() + self.timeout
        delay = 0.002
        while not path.exists():
            if time.monotonic() >= deadline:
                raise ValueError("Timed out waiting for " + name)
            if not self.root.exists() or (self.root / "cancel").exists():
                raise ValueError("Host cancelled " + name)
            time.sleep(delay)
            delay = min(delay * 2, 0.02)
        with path.open(encoding="utf-8") as stream:
            data = stream.read(limit + 1)
        if len(data) > limit:
            raise ValueError("Oversized " + name)
        return json.loads(data)

def check_reply(decision, reply):
    """Catch a correctable reply while the run is still waiting for one."""
    if not isinstance(reply, dict) or not set(reply) <= {"selection", "summaries", "translations", "keep"}:
        raise ValueError("Expected selection, summaries and translations")
    known = {c["id"]: c for c in decision["candidates"]}
    ids = reply.get("selection")
    most, show = decision["count"], decision.get("show", decision["count"])
    least = decision.get("least", show)
    if (not isinstance(ids, list) or not least <= len(ids) <= most or len(set(map(str, ids))) != len(ids)
            or any(type(i) is not int or i not in known for i in ids)):
        raise ValueError(f"selection needs {least if least == most else f'{least} to {most}'} distinct candidate ids")
    ids = ids[:show]  # Text for later ranks is asked for when their cards are made.
    needed = {str(i) for i in ids if known[i].get("reviews_sample")}
    if not isinstance(reply.get("summaries"), dict) or set(reply["summaries"]) != needed:
        raise ValueError("summaries needs exactly these keys: " + ", ".join(sorted(needed)))
    texts = reply.get("translations") or {}
    allowed = {t for i in ids if "reviews_sample" in known[i]
               for t in known[i].get("translate", decision["translations"])}
    if not isinstance(texts, dict) or not set(texts) <= allowed:
        raise ValueError("translations has ids outside the first %d selected candidates" % show)
    if not all(isinstance(v, str) and v.strip() for v in [*reply["summaries"].values(), *texts.values()]):
        raise ValueError("Empty text in reply")


def kept_places(request, reply):
    """The first `show` places the host did not leave out, in order."""
    out = reply.get("leave_out") or []
    if not isinstance(out, list) or not {str(key) for key in out} <= set(request["summaries"]):
        raise ValueError("leave_out has keys that were not listed")
    out = {str(key) for key in out}
    return [key for key in request["summaries"] if key not in out][:request["show"]]


def check_text(request, reply):
    """The same early check for a request that only asks for text."""
    allowed = {"summaries", "translations"} | ({"leave_out"} if "show" in request else set())
    if not isinstance(reply, dict) or not set(reply) <= allowed:
        raise ValueError("Expected only " + ", ".join(sorted(allowed)))
    summaries, texts = reply.get("summaries") or {}, reply.get("translations") or {}
    needed = list(request["summaries"])
    if "show" in request:
        needed = [key for key in kept_places(request, reply) if request["summaries"][key]["reviews"]]
        if isinstance(summaries, dict):
            # A sentence for a place without reviews has no source. Drop it instead of asking again.
            for key in [k for k in summaries if k in request["summaries"] and not request["summaries"][k]["reviews"]]:
                del summaries[key]
    if not isinstance(summaries, dict) or set(summaries) != set(needed):
        raise ValueError("summaries needs exactly these keys: " + ", ".join(needed))
    if not isinstance(texts, dict) or not set(texts) <= set(request["translations"]):
        raise ValueError("translations has ids that were not listed")
    if not all(isinstance(v, str) and v.strip() for v in [*summaries.values(), *texts.values()]):
        raise ValueError("Empty text in reply")


def died(directory):
    """True when the process that owns this directory is gone."""
    try:
        os.kill(int((directory / "run.pid").read_text(encoding="utf-8")), 0)
    except ProcessLookupError:
        return True
    except (OSError, ValueError):
        pass
    return False


def await_file(directory, *names, process=None, timeout=60):
    """Return the first published document of `names`, or raise what the run reported."""
    deadline = time.monotonic() + timeout
    fast_until = time.monotonic() + 0.15
    while time.monotonic() < deadline:
        ended = process.poll() is not None if process is not None else died(directory)
        for candidate in (*names, "error"):
            path = directory / (candidate + ".json")
            if path.exists():
                data = json.loads(path.read_text(encoding="utf-8"))
                if candidate == "error":
                    raise RunFailed(data)
                return data
        if ended:
            raise RunFailed({"error": "The recommendation run ended without a result", "next_step":
                             "Tell the user now that the search stopped, then repeat the first command once."})
        time.sleep(0.004 if time.monotonic() < fast_until else 0.01)
    raise ValueError("Timed out waiting for the recommendation run")


def _context_direction_command(command):
    # Presence alone selects the text-only handoff; the actual CLI validates
    # the identifier and all request constraints before provider discovery.
    return any(arg == "--context-direction" or arg.startswith("--context-direction=") for arg in command)


def detached_command():
    """This process's own command line, as the run that does the work."""
    command = [a for a in sys.orig_argv if a != "--detach"]
    if _context_direction_command(command):
        return command  # one evidence-targeted search, text-only card assistance
    return command + [flag for flag in ("--muse-once", "--next-batch") if flag not in command]


def detach(directory, command):
    """Start the run in its own session and return its decision."""
    import subprocess
    import tempfile
    if directory.exists():
        raise ValueError("--muse-assist needs a new directory")
    # A file, not a pipe: the run outlives this process and may still write.
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=errors, start_new_session=True)
        try:
            if _context_direction_command(command):
                return await_file(directory, "text", "delivery", process=process)
            return await_file(directory, "decision", "text", "delivery", process=process)
        except (ValueError, RunFailed) as error:
            if process.poll() is None or "run ended" not in str(error):
                raise
            errors.seek(0)
            lines = errors.read().decode("utf-8", "replace").strip().split("\n")
            raise ValueError(re.sub(r"^\S+: error: ", "", lines[-1]) or str(error)) from error


# What a run may ask, in order, and the file that answers it.
QUESTIONS = (("decision", "reply"), ("text", "text-reply"), ("next/text", "next/reply"))


def brief_delivery(data):
    """Keep the picked card actionable without sending its entire source record twice."""
    pick = data.get("pick")
    if not isinstance(pick, dict) or not data.get("summary") or not data.get("cards"):
        return data
    fields = ("rank", "name", "provider", "reason", "card_html", "url", "booking_url")
    return {**data, "pick": {k: pick[k] for k in fields if k in pick}}


def read_reply(stream):
    """The host's JSON. A line break left bare inside a text is accepted; anything else is explained."""
    text = stream.read(262144)
    try:
        return json.loads(text, strict=False)
    except json.JSONDecodeError as error:
        failed = ValueError(f"The reply on stdin is not valid JSON: {error}")
        failed.payload = {"error": str(failed), "next_step": "Send the same reply again as one JSON object on stdin. Write a quote "
                          'inside a text as \\". The search is still waiting.'}
        raise failed from error


def finish(directory, reply, *, brief=False):
    """Check and send one host reply, then return what the run says next."""
    for question, answer in QUESTIONS:
        asked = directory / (question + ".json")
        if asked.exists() and not (directory / (answer + ".json")).exists():
            break
    else:
        raise ValueError("Nothing is waiting for an answer")
    request = json.loads(asked.read_text(encoding="utf-8"))
    (check_reply if question == "decision" else check_text)(request, reply)
    temporary = directory / (answer + ".tmp")
    temporary.write_text(json.dumps(reply, ensure_ascii=False), encoding="utf-8")
    temporary.replace(directory / (answer + ".json"))
    if question == "decision":
        result = await_file(directory, "delivery", "text")
    else:
        result = await_file(asked.parent, "delivery")
    if request.get("destination") != result.get("destination"):
        raise ValueError("The reply belongs to a different destination")
    return brief_delivery(result) if brief else result


def shown_before(directories, destination=None):
    """URLs of the places earlier runs delivered, and of those they had left out."""
    urls = []
    for directory in directories:
        try:
            delivery = json.loads((directory / "delivery.json").read_text(encoding="utf-8"))
            summary = json.loads(Path(delivery["summary"]).read_text(encoding="utf-8"))
        except (OSError, KeyError) as error:
            raise ValueError(f"--skip-shown needs a finished run: {directory}") from error
        prior = summary["query"].get("destination")
        if destination and prior and any(prior.get(k) != destination.get(k)
                                         for k in ("market", "subdivision", "city", "area")):
            raise ValueError("Start a new search without --skip-shown when the destination changes")
        for r in summary["restaurants"]:  # the same place has another address on each provider
            urls += [r["url"], *(link["url"] for link in r.get("also_on") or [])]
        urls += summary["query"].get("skipped") or []
    return list(dict.fromkeys(urls))


def shown_places(directories):
    """Identities of the same places, for when another platform lists one of them."""
    places = []
    for directory in directories:
        delivery = json.loads((directory / "delivery.json").read_text(encoding="utf-8"))
        summary = json.loads(Path(delivery["summary"]).read_text(encoding="utf-8"))
        places += [r["place"] for r in summary["restaurants"] if r.get("place")]
        places += [p for p in summary["query"].get("shown_places") or [] if p not in places]
    return places


def next_cards(directory):
    """Ranks 6-10: the finished cards, or the text still needed for them."""
    delivery = directory / "delivery.json"
    if not delivery.exists():
        raise ValueError("Finish the first five cards before the next ones")
    first = json.loads(delivery.read_text(encoding="utf-8"))
    if not first.get("more"):
        raise ValueError("No more restaurants were chosen in this search")
    result = await_file(directory / "next", "delivery", "text")
    if result.get("destination") != first.get("destination"):
        raise ValueError("The next batch belongs to a different destination")
    return result
