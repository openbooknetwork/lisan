"""The call to Cloudflare Workers AI. It makes one try: the going again is in lisan.budget, where each try
takes a hold of its own.

The token needs the account permissions "Workers AI: Read" and, for the day's figure, "Account Analytics:
Read". It is read from the environment at the moment of a call and kept nowhere. The account's id is read from
the environment too, and no code holds one."""

import math
import os
import random
import re
import time
from dataclasses import dataclass
from email.utils import parsedate_to_datetime

import requests

from . import text as texts

# The account's id comes from this variable alone, Cloudflare's own name for it. CF_ACCOUNT_ID is not read.
#
# The day's ledger is kept by account. What must never happen is a count that points at an empty folder while
# the same account is spent. So a run reads the id once (lisan.budget.Budget), and the address of each request,
# the query of the day's figure and the ledger's folder all come from that one value: they can only move
# together. Another id is another quota with another ledger, never the same account with an empty one.
ACCOUNT_VARIABLE = "CLOUDFLARE_ACCOUNT_ID"
_ACCOUNT = re.compile(r"[0-9a-f]{32}")
API = "https://api.cloudflare.com/client/v4"
TOKEN_VARIABLE = "CLOUDFLARE_TRANSLATION_TOKEN"
# Workers AI's own code for the day's free neurons used up.
QUOTA = 3036
TIME_LIMIT = 120
LONGEST_WAIT = 60


class ProviderError(Exception):
    """An error that says what the budget must count.

    `usage`: an answer was thrown away, and this is what it cost. `unknown`: the try reached Cloudflare, or may
    have, and nothing says what it cost, so it counts at its ceiling. Neither: Cloudflare refused the request
    itself, which is free. `again` is the seconds to wait before one more try, after a 429 alone. `date` is
    Cloudflare's clock, which the budget holds this machine's against."""

    def __init__(self, message, *, usage=None, unknown=False, again=None, date=None):
        super().__init__(message)
        self.usage, self.unknown, self.again, self.date = usage, unknown, again, date


class QuotaError(Exception):
    """The day's free allowance is used up. Nothing tries again and nothing stands in for it: the run stops."""

    def __init__(self, message, *, date=None):
        super().__init__(message)
        self.date = date
        self.usage, self.unknown, self.again = None, False, None


@dataclass(frozen=True)
class Answer:
    text: str
    usage: dict | None
    date: float | None


def read_token(given=None):
    """The token of a call: `given` in a test, else the variable's value with the white space around it cut off.

    One that holds white space, a control character or a character outside ASCII is refused here, with a
    message that does not quote it: `requests` refuses such a header too, and its error prints the header."""
    token = given if given is not None else (os.environ.get(TOKEN_VARIABLE) or "").strip()
    if not token:
        raise ProviderError(f"{TOKEN_VARIABLE} is not set")
    if not all("!" <= char <= "~" for char in token):
        raise ProviderError(f"{TOKEN_VARIABLE} holds a space, a line break or another character no token has: "
                            "set it again")
    return token


def read_account(given=None):
    """The account's id of a call: `given` in a test or from the run's budget, else the variable's value with
    the white space around it cut off. It is no secret, so a wrong value is shown. Nothing was sent when this
    raises, so it costs nothing."""
    account = given if given is not None else (os.environ.get(ACCOUNT_VARIABLE) or "").strip()
    if not account:
        raise ProviderError(f"{ACCOUNT_VARIABLE} is not set")
    if not _ACCOUNT.fullmatch(account.lower()):
        raise ProviderError(f"{ACCOUNT_VARIABLE} is no id of a Cloudflare account, which is 32 characters of "
                            f"0-9 and a-f: it holds {account[:40]!r}")
    return account.lower()


def env_without_token():
    """The environment of a program this package starts, kitap and Node: this process's own without the token.
    kitap's build runs the book's engine and its packages, which is code nobody here wrote."""
    return {name: value for name, value in os.environ.items() if name != TOKEN_VARIABLE}


def safe(said, token=None):
    """A text of the HTTP layer with the token taken out: the one given, and the variable's own. No such text
    goes into an error, a log line or the record without passing here, since a library's message may quote the
    request, and so the token."""
    said, held = str(said), os.environ.get(TOKEN_VARIABLE) or ""
    for secret in sorted({token or "", (token or "").strip(), held, held.strip()}, key=len, reverse=True):
        if secret:
            said = said.replace(secret, "<the token>")
    return said


def request_body(model, input):
    """`input` is `{"text", "system"}`. max_tokens is what the budget holds for the call, so it is kept near
    what a text takes: no recorded page took more than 2.5 tokens for a character of English."""
    return {
        "messages": [{"role": "system", "content": input["system"]}, {"role": "user", "content": input["text"]}],
        "max_tokens": max(512, texts.length(input["text"]) * 3),
        "temperature": 0.2,
        **model.params,
    }


def date_of(response):
    try:
        return parsedate_to_datetime(response.headers.get("date") or "").timestamp()
    except (TypeError, ValueError, AttributeError):
        return None


def body_of(response):
    try:
        body = response.json()
    except Exception:
        return None
    return body if isinstance(body, dict) else None


def _said(error):
    return f"{error.get('code')}: {error.get('message')}" if isinstance(error, dict) else str(error)


def run(model, input, token=None, send=requests.post, *, account=None, clock=time.monotonic):
    """One request, one answer. `token` and `send` are for tests, which give both in code. `account` is the id
    the run's budget read, so the request goes to the account whose ledger counts it."""
    account = read_account(account)
    token = read_token(token)
    started = clock()
    try:
        response = send(f"{API}/accounts/{account}/ai/run/{model.id}", json=request_body(model, input),
                        headers={"Authorization": f"Bearer {token}"}, timeout=TIME_LIMIT)
    except requests.Timeout:
        raise ProviderError(f"{model.id}: no answer in two minutes", unknown=True) from None
    except Exception as error:
        # The cause is dropped with the traceback: a library's error can hold the request, and so the token.
        raise ProviderError(f"{model.id}: {type(error).__name__}: {safe(error, token)}", unknown=True) from None
    date = date_of(response)
    # The limit of `requests` is for the time between two bytes, so an answer that drips in can take any time.
    if clock() - started > TIME_LIMIT:
        raise ProviderError(f"{model.id}: no answer in two minutes", unknown=True, date=date)
    status, body = response.status_code, body_of(response)
    ok = 200 <= status < 300
    errors = (body or {}).get("errors") or []
    said = "; ".join(map(_said, errors)) or f"HTTP {status}{'' if body else ' with a body that could not be read'}"
    said = safe(said, token)
    if any(isinstance(e, dict) and e.get("code") == QUOTA for e in errors) or "daily free allocation" in said.lower():
        raise QuotaError(said, date=date)
    if ok and body and body.get("success"):
        result = body.get("result") or {}
        choice = (result.get("choices") or [{}])[0] or {}
        answer = result.get("response")
        if answer is None:
            answer = (choice.get("message") or {}).get("content")
        used = result.get("usage")
        # As Cloudflare gave them, a missing one too: the budget takes a usage that says nothing for unknown.
        usage = {"input": used.get("prompt_tokens"), "output": used.get("completion_tokens"),
                 "neurons": used.get("neurons")} if isinstance(used, dict) else None
        billed = {"usage": usage, "date": date} if usage else {"unknown": True, "date": date}
        # A model that reasons first can spend every token before it answers.
        if choice.get("finish_reason") == "length":
            raise ProviderError(f"{model.id}: the answer was cut off at max_tokens", **billed)
        if not isinstance(answer, str) or not texts.trim(answer):
            raise ProviderError(f"{model.id}: an empty answer", **billed)
        return Answer(answer, usage, date)
    if status == 429:
        raise ProviderError(f"{model.id}: {said}", unknown=True, date=date,
                            again=_backoff(response.headers.get("retry-after")))
    # Only a refusal of the request itself is free for sure. A 5xx, or a 200 whose body was lost or says it
    # failed, can come after the model ran.
    raise ProviderError(f"{model.id}: {said}", unknown=not 400 <= status < 500, date=date)


def _backoff(retry_after):
    try:
        asked = float(retry_after)
    except (TypeError, ValueError):
        asked = math.nan
    if not math.isfinite(asked) or asked < 0:
        return 2 + random.random() / 2
    # A longer wait would hold a thread of the server and the story's lock for as long as Cloudflare names. Such
    # a 429 is a failed try, as a 5xx is.
    return asked if asked <= LONGEST_WAIT else None
