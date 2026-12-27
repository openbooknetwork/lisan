"""The record of what a model wrote: <home>/i18n/machine/<lang>.yaml, one line for each text.

A text with a line here is not yet reviewed. That is the whole use of the file: nothing may stamp such a text
before a reviewer read it, and git never holds the file. The line also keeps what the checks found, so the
reviewer knows which blocks to read first.

Each line is a YAML list item that holds one JSON object, written with one `os.write` on a file opened to
append: threads and processes that write side by side never cut each other's lines."""

import hashlib
import json
import os
import threading
from pathlib import Path

_writing = threading.Lock()


def file_of(home, lang):
    return Path(home) / "i18n" / "machine" / f"{lang}.yaml"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def add(home, lang, line):
    file = file_of(home, lang)
    file.parent.mkdir(parents=True, exist_ok=True)
    data = f"- {json.dumps(line, ensure_ascii=False)}\n".encode()
    with _writing:
        handle = os.open(file, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(handle, data)
        finally:
            os.close(handle)


def lines(home, lang):
    file = file_of(home, lang)
    if not file.exists():
        return []
    out = []
    for at, line in enumerate(file.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            found = json.loads(line.removeprefix("- "))
        except ValueError:
            # Not skipped: a line that is lost would let its text pass as reviewed.
            raise ValueError(f"{file}: line {at} cannot be read") from None
        if not isinstance(found, dict) or not isinstance(found.get("text"), str):
            raise ValueError(f"{file}: line {at} names no text")
        out.append(found)
    return out


def begin(home, lang):
    """Makes the record of a language, empty, before its first text is drafted. From then on the disk says
    that the language was given to a model, also where a stop came before any text was written."""
    file = file_of(home, lang)
    file.parent.mkdir(parents=True, exist_ok=True)
    os.close(os.open(file, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644))


def begun(home, lang):
    return file_of(home, lang).exists()


def drafts(home, lang):
    """{text id: the line of its draft}. The last line counts: a process that died between a line and its file
    leaves a line with no text, and the text is drafted again.

    A `withdrawn` line takes back the line before it: the draft it named was never written, since a text stood
    in its place by then. Without it the record would name a model as the writer of somebody else's text."""
    out = {}
    for line in lines(home, lang):
        if "failed" in line:
            continue
        if "withdrawn" in line:
            out.pop(line["text"], None)
        else:
            out[line["text"]] = line
    return out


def failed(home, lang, run):
    """{text id: reason} of the texts whose last try failed and that are not sent again now. `run` is the id of
    the living run card, or None where no card lives.

    A failed call is sent again only by another run of a launcher: each try that reaches Cloudflare can cost a
    whole ceiling for no text, and a launcher runs a failed task in every round. So a text that failed in the
    run of the living card is held, and with no living card every failed text is held: nobody then knows that
    this is another run, and that is the safe side."""
    last = {line["text"]: line for line in lines(home, lang)}
    return {id: line["failed"] for id, line in last.items() if "failed" in line and (not run or line.get("run") == run)}


def failed_before(home, lang):
    """{text id: reason} of every text whose last try failed, in whatever run."""
    return failed(home, lang, None)


def changed(texts, lang, stamps):
    """The texts drafted from an English that has changed since, as (again, edited).

    `again`: the file still is what the model wrote, so it is drafted again. `edited`: somebody changed it, so
    it is kept, and the reviewer is told. `stamps(text)` gives kitap's stamp of each block."""
    again, edited, read = [], [], {}
    for text in texts:
        if text.home not in read:
            read[text.home] = drafts(text.home, lang)
        line, target = read[text.home].get(text.id), text.target(lang)
        if not line or not target.exists() or line.get("english") == stamps(text.source.read_text(encoding="utf-8")):
            continue
        (again if sha(target.read_bytes()) == line.get("sha") else edited).append(text)
    return again, edited
