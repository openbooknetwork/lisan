"""Stand-ins the tests share: Cloudflare's answers, a ledger in a temporary folder, and a small cutter of blocks.

The cutter is the tests' own, so most tests need no Node. tests/test_kitap.py holds it against kitap's."""

import hashlib
import json
from datetime import datetime, timezone

import regex

from lisan import budget, text
from lisan.models import resolve
from lisan.unit import Text, Unit

T0 = datetime(2026, 12, 24, 12, tzinfo=timezone.utc).timestamp()
DAY = 86400
GEMMA = resolve("gemma-4")
INPUT = {"text": "Hello.", "system": "Translate."}
MOST = budget.ceiling(GEMMA, budget.request_body(GEMMA, INPUT))
_BLANK = regex.compile(rf"\n[{text.SPACE}]*\n")


def cut(md):
    return [block for block in map(text.trim, _BLANK.split(md)) if block]


class Cutter:
    cut = staticmethod(cut)

    @staticmethod
    def stamps(md):
        return [hashlib.sha256(text.one_line(block).encode()).hexdigest()[:8] for block in cut(md)]


class Reply:
    def __init__(self, status, body=None, headers=None, lost=False):
        self.status_code, self.body, self.headers, self.lost = status, body, headers or {}, lost

    def json(self):
        if self.lost:
            raise ValueError("terminated")
        return self.body


def figure(n, headers=None):
    # in two rows, as Cloudflare gives one for each model
    rows = [{"sum": {"totalNeurons": part}} for part in ((n - 1, 1) if n >= 1 else (n,))]
    accounts = [{"aiInferenceAdaptiveGroups": rows}]
    return Reply(200, {"data": {"viewer": {"accounts": accounts}}, "errors": None}, headers)


def not_authorized():
    return Reply(200, {"data": None, "errors": [{"message": "not authorized for that account"}]})


def good(neurons=26, headers=None, answer="Merhaba."):
    usage = {"prompt_tokens": 120, "completion_tokens": 20, "neurons": neurons}
    return Reply(200, {"success": True, "result": {"response": answer, "usage": usage}}, headers)


def failing(status, code=None, message="no", headers=None):
    body = {"success": False, "errors": [{"code": code, "message": message}]} if code else None
    return Reply(status, body, headers)


def no_send(url, **kwargs):
    raise AssertionError(f"a request the test did not expect: {url}")


def with_figure(n, rest=no_send):
    return lambda url, **kwargs: figure(n) if url.endswith("/graphql") else rest(url, **kwargs)


def from_list(replies, seen=None):
    """A send that answers from a list, and keeps what it was sent."""
    def send(url, **kwargs):
        if seen is not None:
            seen.append({"url": url, **kwargs})
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply
    return send


def http_date(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")


def patient(most=200):
    """A wait that takes no time, and fails where the guard would wait for ever: such a test must fail, not
    hang."""
    waited = []

    def wait(seconds):
        waited.append(seconds)
        assert len(waited) <= most, f"the guard waited {most} times and would wait for ever"
    return wait


def open_budget(dir, **options):
    options = {"token": "test", "now": lambda: T0, "send": no_send, "wait": patient(),
               "warn": lambda line: None, **options}
    return budget.Budget(dir=dir, **options)


def stated(dir, n, **options):
    """A budget whose ledger holds the day's figure, `n` used."""
    opened = open_budget(dir, **options)
    open_budget(dir, now=options.get("now", lambda: T0), send=with_figure(n)).ready()
    return opened


def card(dir, limit, session="run", now=lambda: T0):
    budget.write_card(session, limit, dir=dir, now=now)
    return session


def ledger_of(dir):
    return json.loads(sorted(dir.glob("*.json"))[-1].read_text())


class Pages(Unit):
    """A unit made in code: the texts of a folder, each `pages/<id>/text/en.md`."""

    name = "a-story"

    def __init__(self, root, pages, rules="", names=()):
        self.root, self.folder = root, root / "content" / "a-story"
        self._rules, self._names = rules, names
        for id, english in pages.items():
            file = self.folder / "pages" / id / "text" / "en.md"
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(english)

    def texts(self):
        sources = sorted(self.folder.glob("pages/*/text/en.md"))
        return [Text(file.parent.parent.name, file, self.folder) for file in sources]

    def rules(self, lang):
        return self._rules

    def names_in(self, text, lang):
        return [pair for pair in self._names if pair[0] in text]
