"""The day's neuron budget of the Cloudflare account: 10,000 free neurons, reset at 00:00 UTC.

The account is on a paid plan, so Cloudflare never refuses a call for the budget: the stop is made here, before
a call is sent. To count too much stops a run early; to count too little spends money. So wherever a cost is
not known, it is counted at the most the call could cost.

The count is a ledger file outside every repository, <home>/.cache/openbook-translate/<account>/<day>.json,
shared by every process and every book of the machine. No env variable moves it or raises the limit. The day's
use is read from Cloudflare's own figure, and nothing runs where it cannot be read: the ledger adds this
machine's calls since the last reading, and keeps processes that run side by side to one count.

One thing raises the limit: a run card, which the launcher writes for the run its owner typed a limit for.
The card holds for that run alone and dies with it, so no later run inherits a limit nobody typed for it."""

import contextlib
import contextvars
import itertools
import json
import logging
import math
import os
import pwd
import re
import secrets
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

from . import cloudflare, text as texts
from .cloudflare import ProviderError, QuotaError, request_body

FREE_NEURONS = 10000
USD_PER_NEURON = 0.011 / 1000
FIGURE_GOOD_FOR = 5 * 60
FIGURE_TIME_LIMIT = 30
# A try that ends with no word of its cost counts at its whole ceiling, so each further try can take one more
# ceiling for no text: one more try after a 429, and no more.
TRIES = 2
# A hold covers one try, which ends within two minutes. An older one is of a process that is gone, whatever its
# process id says: the system hands the ids out again, and a run would wait for ever for a stranger.
HOLD_LASTS = 5 * 60
# Two clocks that differ by less are taken as one: around 00:00 UTC their days differ for a moment by right.
CLOCKS_AGREE = 5 * 60
# A launcher that was killed leaves its card, and it must not keep a raised limit open for whoever runs next. A
# task can run for half an hour, so the launcher writes its card again on a timer, each CARD_REFRESH seconds,
# and not once a round: else the card would die in the middle of a run that is its own.
CARD_LIVES = 2 * 60
CARD_REFRESH = 30
QUERY = ("query($a: String!, $s: Time!, $e: Time!) { viewer { accounts(filter: {accountTag: $a}) { "
         "aiInferenceAdaptiveGroups(limit: 100, filter: {datetime_geq: $s, datetime_leq: $e}) { "
         "sum { totalNeurons } count dimensions { modelId } } } } }")
_DAY_FILE = re.compile(r"\d{4}-\d\d-\d\d\.json")
_SESSION = re.compile(r"[A-Za-z0-9][\w.-]*")

log = logging.getLogger("lisan")
# The text a thread is drafting, as the key of what it still owes (Budget.text).
_TEXT = contextvars.ContextVar("lisan_text", default=None)


class StopError(Exception):
    """The run ends here, and nothing takes the work over."""


class BudgetError(StopError):
    """The day's budget is used up."""


class CountError(StopError):
    """The day's count is not known or cannot be trusted."""

    # True where the call was sent before the stop was found.
    sent = False


class NoCount(CountError):
    """Today's ledger holds no figure read from Cloudflare."""


def num(n):
    value = math.floor(n * 10 + 0.5) / 10
    return f"{value:,.1f}".removesuffix(".0")


def _round(n):
    return math.floor(n * 1000 + 0.5) / 1000


def iso(seconds):
    moment = datetime.fromtimestamp(seconds, timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def day_of(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).strftime("%Y-%m-%d")


def _moment(said):
    try:
        return datetime.fromisoformat(said).timestamp()
    except (TypeError, ValueError):
        return None


def cache_dir():
    """The home folder of the user's record, not of HOME: neither HOME nor an XDG name may point the count at
    an empty folder."""
    return Path(pwd.getpwuid(os.getuid()).pw_dir) / ".cache" / "openbook-translate"


def ledger_dir(account=None):
    """The folder of one account's ledger. The account is the one the requests go to (cloudflare.read_account),
    so the folder moves only together with the quota it counts."""
    return cache_dir() / cloudflare.read_account(account)


def is_alive(pid):
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _amount(n):
    return isinstance(n, (int, float)) and not isinstance(n, bool) and math.isfinite(n) and n >= 0


def _whole(n):
    return isinstance(n, int) and not isinstance(n, bool)


def _held(ledger, pick=lambda hold: True):
    return sum(hold["n"] for hold in ledger["holds"].values() if pick(hold))


def parse_limit(value):
    """The limit a person typed for one run, as the launcher reads it."""
    if value is None:
        return FREE_NEURONS
    if not re.fullmatch(r"[1-9][0-9]*", str(value)):
        raise ValueError(f'the limit of a run is a whole number above 0, not "{value}"')
    return int(value)


def raise_line(limit):
    if limit <= FREE_NEURONS:
        return None
    over = limit - FREE_NEURONS
    return (f"limit raised to {num(limit)} for this run: up to {num(over)} neurons above the free allowance are "
            f"paid for, about ${over * USD_PER_NEURON:.2f}")


def tokens_in(text):
    """A character outside ASCII is taken as a whole token: the rules sent with a call hold other scripts."""
    plain = sum(1 for char in text if char < "\x80")
    return texts.length(text) - plain + math.ceil(plain / 4)


def rates_of(model):
    if not model.neurons:
        raise CountError(f"{model.alias} has no rates in lisan/models.py: what a call costs is not known. "
                         "Add its rates to run it.")
    return model.neurons


def ceiling(model, body):
    """The most a call can cost. The output is read from the request itself, so a change of max_tokens moves the
    hold too."""
    rate_in, rate_out = rates_of(model)
    sent = "".join(message["content"] for message in body["messages"])
    return (tokens_in(sent) * rate_in + body["max_tokens"] * rate_out) / 1e6


def cost_of(model, usage, most):
    """What a call cost by Cloudflare's own word, or `most`, its ceiling, where that word says nothing: a
    `usage` with no figure in it, or with one that is no amount."""
    neurons, sent, got = usage.get("neurons"), usage.get("input"), usage.get("output")
    if neurons is not None:
        return neurons if _amount(neurons) else most
    if not (_amount(sent) and _amount(got)) or sent + got == 0:
        return most
    rate_in, rate_out = rates_of(model)
    return (sent * rate_in + got * rate_out) / 1e6


# The run card ---------------------------------------------------------------------------------------------------
#
# What a card defends against, and what not. The card is a file of the user, so any process of the same user can
# write one: no file can be closed to them, and the server that reads the card shares nothing else with the
# launcher. So a card is not proof of who typed a limit. Two things keep a wrong card short-lived:
# - The launcher keeps its card in memory and never reads it back to believe it. Every refresh writes its own
#   card again, and where the file names another run, process or limit, the launcher removes it and ends its run.
# - A card lives two minutes past its last refresh, and only while its process lives.
# A process that writes a card under a living launcher's process id on purpose holds the limit until that
# launcher's next refresh, 30 seconds at most. That is not defended against: such a process could as well send
# its own calls with the user's token.

ACCOUNT_IN_SHELL = (f"Set {cloudflare.ACCOUNT_VARIABLE} to the id of the Cloudflare account, in the shell the "
                    "Winslow server is started from, beside the token")


class CardError(StopError):
    """The card on disk is not the launcher's own any more."""


def _card_file(session, dir):
    if not _SESSION.fullmatch(str(session)):
        raise ValueError(f'"{session}" cannot name a run card')
    # Not under an account's folder: a card belongs to a run of one checkout, and a run whose source is an
    # agent has a card and needs no account.
    return Path(dir if dir is not None else cache_dir()) / "runs" / f"{session}.json"


def _write_card(file, card):
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_name(f"{file.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(card) + "\n", encoding="utf-8")
    os.replace(tmp, file)


def _read_card(file):
    try:
        card = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return card if isinstance(card, dict) else None


def write_card(session, limit=None, *, dir=None, now=time.time):
    """The card of one run of the launcher, which keeps what this returns. `limit` is what its owner typed for
    this run, or None. The process id is always the caller's own: nobody writes a card for another process."""
    if limit is not None and not (_whole(limit) and limit > 0):
        raise ValueError(f'the limit of a run is a whole number above 0, not "{limit}"')
    file = _card_file(session, dir)
    # the cards of launchers that were killed: dead for long, and nothing else removes them
    for old in file.parent.glob("*.json"):
        seen = _moment((_read_card(old) or {}).get("seen"))
        if seen is None or now() - seen > 86400:
            old.unlink(missing_ok=True)
    card = {"run": secrets.token_hex(8), "pid": os.getpid(), "seen": iso(now()), "limit": limit}
    _write_card(file, card)
    return card


def refresh_card(session, card, *, dir=None, now=time.time):
    """Writes the launcher's own card again, with the time. `card` is what `write_card` returned, kept in the
    launcher's memory: the file is never read back to be believed. Where the file names another run, process or
    limit, somebody else wrote it: it is removed, and the launcher ends its run."""
    file = _card_file(session, dir)
    found = _read_card(file) if file.exists() else None
    if file.exists() and any((found or {}).get(key) != card[key] for key in ("run", "pid", "limit")):
        file.unlink(missing_ok=True)
        raise CardError(f"stopped: the run card {file} was changed by another process. It is removed, and this "
                        "run ends.")
    card["seen"] = iso(now())
    _write_card(file, card)


def remove_card(session, *, dir=None):
    _card_file(session, dir).unlink(missing_ok=True)


def living_card(session, *, dir=None, now=time.time, alive=is_alive):
    """A card that cannot be read, or whose launcher is gone or silent, is no card: the limit is then the free
    allowance, which is the safe side."""
    if session is None:
        return None
    card = _read_card(_card_file(session, dir))
    if not card or not isinstance(card.get("run"), str) or not _whole(card.get("pid")):
        return None
    limit, seen = card.get("limit"), _moment(card.get("seen"))
    if limit is not None and not (_whole(limit) and limit > 0):
        return None
    if seen is None or not 0 <= now() - seen < CARD_LIVES or not alive(card["pid"]):
        return None
    return card


# The ledger -----------------------------------------------------------------------------------------------------

class Ticket:
    """A hold that is open in the ledger."""

    def __init__(self, need, settle):
        self.need, self.settle = need, settle


class Budget:
    """`dir`, `token`, `send`, `now`, `wait` and `alive` are for tests, which give them in code: no env variable
    may. `session` names the run card that can raise the limit.

    The account's id is read here, once: the ledger's folder, the query of the day's figure and the address
    of each request of the run (lisan.draft) come from this one value. Without one the budget still names its
    run card, which a run with an agent as its source needs; whatever reaches for the ledger then stops."""

    def __init__(self, *, session=None, account=None, dir=None, token=None, send=requests.post, now=time.time,
                 wait=time.sleep, lock_wait=10, alive=is_alive, warn=log.warning):
        self.session, self._cards = session, dir
        try:
            self.account, self.no_account = cloudflare.read_account(account), None
        except ProviderError as error:
            self.account, self.no_account = None, f"stopped: {error}. No call is made. {ACCOUNT_IN_SHELL}"
        self._dir = Path(dir) if dir is not None else (ledger_dir(self.account) if self.account else None)
        self._token, self.send, self.now, self.wait = token, send, now, wait
        self.lock_wait, self.alive, self.warn = lock_wait, alive, warn
        self._sequence = itertools.count(1)
        self._tally, self._owed = threading.Lock(), {}

    @property
    def dir(self):
        if self._dir is None:
            raise CountError(self.no_account)
        return self._dir

    def _card(self):
        return living_card(self.session, dir=self._cards, now=self.now, alive=self.alive)

    @property
    def limit(self):
        card = self._card()
        return card["limit"] if card and card["limit"] else FREE_NEURONS

    @property
    def run_id(self):
        card = self._card()
        return card["run"] if card else None

    def _file_of(self, seconds):
        return self.dir / f"{day_of(seconds)}.json"

    def living(self, hold):
        at = _moment(hold.get("at"))
        return at is not None and self.now() - at < HOLD_LASTS and self.alive(hold["pid"])

    def today(self):
        """Time does not go back: with a count of a later day in the folder, the clock is wrong or was, and a
        day that is over would be opened again with whatever was left of it."""
        file = self._file_of(self.now())
        names = [p.name for p in self.dir.iterdir()] if self.dir.is_dir() else []
        later = max((name for name in names if _DAY_FILE.fullmatch(name) and name > file.name), default=None)
        if later:
            raise CountError(
                f"stopped: the ledger holds a count for {later[:10]}, and this machine's clock says today is "
                f"{day_of(self.now())} UTC: time does not go back. No call is made. Set the clock right; if it "
                f"is right, remove {self.dir / later}")
        return file

    def read(self):
        ledger = self._load(self.today())
        taken = _moment(ledger["figure"].get("at")) if ledger and isinstance(ledger.get("figure"), dict) else None
        if taken is not None and taken > self.now():
            raise CountError(
                f"stopped: the ledger's count was taken at {ledger['figure']['at']}, and this machine's clock "
                f"says it is {iso(self.now())}: time does not go back. No call is made. Set the clock right.")
        return ledger

    def _clock_fault(self, theirs, spent=True):
        now = self.now()
        if not theirs or day_of(theirs) == day_of(now) or abs(theirs - now) < CLOCKS_AGREE:
            return None
        where = (f" What the call cost is recorded under Cloudflare's day, {day_of(theirs)}." if spent
                 else " No call was made.")
        return CountError(
            f"stopped: this machine's clock says {iso(now)} and Cloudflare's says {iso(theirs)}: the days "
            f"differ, so the day's count cannot be trusted.{where} Set the clock right and run again.")

    def _load(self, file):
        if not file.exists():
            return None
        try:
            ledger = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            ledger = None
        sound = (
            isinstance(ledger, dict) and ledger.get("day") == file.stem
            and _amount(ledger.get("spent")) and _amount(ledger.get("outside"))
            and isinstance(ledger.get("holds"), dict)
            and all(isinstance(hold, dict) and _amount(hold.get("n")) and _whole(hold.get("pid"))
                    for hold in ledger["holds"].values()))
        if not sound:
            raise CountError(
                f"stopped: the ledger {file} cannot be read as the count of its day. It is not taken as empty: "
                "mend it, or remove it, and the next run reads the day's figure from Cloudflare again.")
        return ledger

    def _locked(self, file, change):
        """Nobody takes over a lock: two processes that both judged it old would both get in, and one hold
        would be lost."""
        self.dir.mkdir(parents=True, exist_ok=True)
        lock, until = f"{file}.lock", time.monotonic() + self.lock_wait
        while True:
            try:
                handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                break
            except FileExistsError:
                pass
            if time.monotonic() >= until:
                raise CountError(
                    f"stopped: the ledger's lock {lock} was not free in {num(self.lock_wait)} seconds. It is "
                    "held for milliseconds only: remove the file if no translation is running.")
            time.sleep(0.02)

        def save(ledger):
            tmp = f"{file}.{os.getpid()}.tmp"
            Path(tmp).write_text(json.dumps(ledger, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, file)

        try:
            return change(self._load(file), save)
        finally:
            os.close(handle)
            os.unlink(lock)

    @staticmethod
    def _fresh(file):
        return {"day": file.stem, "spent": 0, "outside": 0, "figure": None, "holds": {}}

    @staticmethod
    def _no_count():
        return NoCount("stopped: the ledger has no count for today: the day's figure has not been read from "
                       "Cloudflare. No call is made without it.")

    @staticmethod
    def _counted(ledger):
        """A file of today with no figure is no count. The record of a call whose cost went to Cloudflare's day
        makes such a file, and it knows nothing of what else was used that day."""
        return bool(ledger) and isinstance(ledger.get("figure"), dict)

    def _used_up(self, ledger, need, what=None):
        used = ledger["spent"] + ledger["outside"] + _held(ledger)
        much = "no text was started" if need is None else f"and the next {what} can cost up to {num(need)}"
        return BudgetError(f"stopped: today's neuron budget is used up: {num(used)} of {num(self.limit)} used, "
                           f"{much}. Nothing else takes over. Texts already written are kept.")

    def _read_figure(self):
        if not self.account:
            raise CountError(self.no_account)
        token = cloudflare.read_token(self._token)
        now, started = self.now(), time.monotonic()
        response = self.send(
            f"{cloudflare.API}/graphql", headers={"Authorization": f"Bearer {token}"}, timeout=FIGURE_TIME_LIMIT,
            json={"query": QUERY, "variables": {"a": self.account, "s": f"{day_of(now)}T00:00:00Z", "e": iso(now)}})
        # The limit of `requests` is for the time between two bytes.
        if time.monotonic() - started > FIGURE_TIME_LIMIT:
            raise RuntimeError(f"no answer in {FIGURE_TIME_LIMIT} seconds")
        fault = self._clock_fault(cloudflare.date_of(response), spent=False)
        if fault:
            raise fault
        body = cloudflare.body_of(response) or {}
        if body.get("errors"):
            raise RuntimeError("; ".join(str(e.get("message") if isinstance(e, dict) else e) for e in body["errors"]))
        try:
            rows = body["data"]["viewer"]["accounts"][0]["aiInferenceAdaptiveGroups"]
        except (KeyError, IndexError, TypeError):
            rows = None
        if not 200 <= response.status_code < 300 or not isinstance(rows, list):
            raise RuntimeError(f"HTTP {response.status_code} with no figure")
        return sum(((row or {}).get("sum") or {}).get("totalNeurons") or 0 for row in rows)

    def ready(self):
        """Reads the day's figure from Cloudflare where the ledger's is over five minutes old. No paid call."""
        ledger, file = self.read(), self._file_of(self.now())
        taken = _moment(ledger["figure"].get("at")) if ledger and isinstance(ledger.get("figure"), dict) else None
        if taken is not None and self.now() - taken < FIGURE_GOOD_FOR:
            return
        try:
            figure = self._read_figure()
        except CountError:
            raise
        except Exception as error:
            # The cause is dropped with the traceback: a library's error can hold the request, and so the token.
            said = cloudflare.safe(error, self._token)
            raise CountError(
                f"stopped: Cloudflare's usage figure for today cannot be read ({said}), so what is left of the "
                "day's allowance is not known. No call is made without it. The token needs the account "
                'permission "Account Analytics: Read" beside "Workers AI: Read".') from None

        def state(ledger, save):
            ledger = ledger or self._fresh(file)
            # The figure holds this machine's own calls too, settled or still held, so those are taken off. It
            # never lowers: Cloudflare's figure lags, and a lower one is an older one.
            ledger["outside"] = max(ledger["outside"], _round(figure - ledger["spent"] - _held(ledger)))
            ledger["figure"] = {"n": figure, "at": iso(self.now())}
            save(ledger)

        self._locked(file, state)

    def state(self):
        ledger = self.read()
        if not ledger:
            return None
        holds = _held(ledger)
        used = ledger["spent"] + ledger["outside"] + holds
        limit = self.limit
        return {**ledger, "held": holds, "used": used, "left": limit - used, "limit": limit,
                "file": str(self._file_of(self.now()))}

    def _fits(self, ledger, need):
        """"wait" is when only holds of living processes are in the way: they shrink to their true cost when
        settled."""
        base, limit = ledger["spent"] + ledger["outside"], self.limit
        if base + _held(ledger, lambda hold: not self.living(hold)) + need > limit:
            return "no"
        return "yes" if base + _held(ledger) + need <= limit else "wait"

    def _waiting(self, ledger, need, told):
        # Said once for each wait: a run that stands still with no line looks like one that hangs.
        if not told:
            ids = ", ".join(id for id, hold in ledger["holds"].items() if self.living(hold))
            self.warn(f"waiting: {num(need)} neurons do not fit beside the holds of calls still on their way "
                      f"({ids}). Asking again each second.")
        self.wait(1)

    def check(self):
        ledger = self.read()
        if not self._counted(ledger):
            raise self._no_count()
        if ledger["spent"] + ledger["outside"] + _held(ledger, lambda hold: not self.living(hold)) >= self.limit:
            raise self._used_up(ledger, None)

    def _owed_by_others(self):
        mine = _TEXT.get()
        with self._tally:
            return sum(owed for key, owed in self._owed.items() if key is not mine)

    def room(self, need):
        """Asks whether `need` fits beside what the texts on their way still owe, and holds nothing."""
        told = False
        while True:
            ledger = self.read()
            if not self._counted(ledger):
                raise self._no_count()
            fit = self._fits(ledger, need + self._owed_by_others())
            if fit == "yes":
                return
            if fit == "no":
                raise self._used_up(ledger, need, "text")
            self._waiting(ledger, need, told)
            told = True

    @contextlib.contextmanager
    def text(self, most):
        """A text starts only when all of it fits: `most` is the sum of the ceilings of its planned calls.

        The ledger knows the one call each text has on its way, not the calls it still owes. So with texts
        drafted side by side, each could pass alone and all of them start, to be stopped half way with their
        calls paid for nothing. Here each started text keeps what it still owes in a tally, and a new text, or a
        call another text did not plan, must fit beside it. The tally is of this process: texts of two
        processes are kept apart by their holds alone."""
        key, told = object(), False
        while True:
            ledger = self.read()
            if not self._counted(ledger):
                raise self._no_count()
            with self._tally:
                # The stop is said only where the text does not fit by itself. What the texts on their way
                # still owe is their ceilings, and a text costs less than its ceiling: so a text that fits
                # the day and not beside them waits until they have ended, as it waits for a hold. A stop said
                # for the tally would be one the gates of a run do not see: they read the ledger, would let
                # the draft run again, and it would stop again with room left.
                fit = self._fits(ledger, most)
                if fit == "yes" and self._fits(ledger, most + sum(self._owed.values())) != "yes":
                    fit = "wait"
                if fit == "yes":
                    self._owed[key] = most
            if fit == "yes":
                break
            if fit == "no":
                raise self._used_up(ledger, most, "text")
            self._waiting(ledger, most, told)
            told = True
        mine = _TEXT.set(key)
        try:
            yield
        finally:
            _TEXT.reset(mine)
            with self._tally:
                self._owed.pop(key, None)

    def hold(self, need, planned=True):
        """`planned` is False for a try sent again: the text's tally gave that call up once already."""
        told = False
        while True:
            # The file of the day the call is sent in: it is settled there too, also when the answer comes after
            # 00:00. The random part keeps the id apart from that of a killed process whose process id came
            # round again.
            file = self.today()
            id = f"{os.getpid()}-{next(self._sequence)}-{secrets.token_hex(3)}"

            def take(ledger, save):
                if not self._counted(ledger):
                    raise self._no_count()
                fit = self._fits(ledger, need + self._owed_by_others())
                if fit == "no":
                    raise self._used_up(ledger, need, "call")
                if fit == "yes":
                    ledger["holds"][id] = {"n": need, "pid": os.getpid(), "at": iso(self.now())}
                    save(ledger)
                    # from here the ledger counts this call, so its text owes it no longer
                    mine = _TEXT.get()
                    with self._tally:
                        if planned and mine in self._owed:
                            self._owed[mine] = max(0, self._owed[mine] - need)
                return fit, ledger

            fit, ledger = self._locked(file, take)
            if fit == "yes":
                return Ticket(need, lambda cost, theirs=None: self._settle(file, id, cost, theirs))
            self._waiting(ledger, need, told)
            told = True

    def _settle(self, file, id, cost, theirs):
        """`theirs` is Cloudflare's clock, given where its day is not this machine's. The cost then goes to its
        day, which is the day Cloudflare bills it in."""
        to = self._file_of(theirs) if theirs else file

        def add(ledger):
            ledger["spent"] = _round(ledger["spent"] + cost)

        def close(ledger, save):
            if not ledger or id not in ledger["holds"]:
                return False
            del ledger["holds"][id]
            if to == file:
                add(ledger)
            save(ledger)
            return True

        def record(ledger, save):
            ledger = ledger or self._fresh(to)
            add(ledger)
            save(ledger)

        if self._locked(file, close) and to != file:
            self._locked(to, record)

    def quota_reached(self):
        """Cloudflare itself refused a call because the day's allowance is used up. The ledger then says the
        same: whoever reads it after this run, a gate or a launcher, must find the day used up, and not room
        that Cloudflare no longer gives."""
        file = self.today()

        def mark(ledger, save):
            if self._counted(ledger):
                ledger["outside"] = max(ledger["outside"], _round(self.limit - ledger["spent"] - _held(ledger)))
                save(ledger)

        self._locked(file, mark)

    def wrap(self, run):
        """The one guarded call: a first call and any call sent again go through it. Each try takes a hold of
        its own, so no try is covered by the hold of another."""

        def call(model, input):
            need = ceiling(model, request_body(model, input))
            for attempt in itertools.count(1):
                try:
                    ticket = self.hold(need, attempt == 1)
                except NoCount:
                    # The day turned at 00:00 UTC while a text was on its way: the new day's figure is read, and
                    # the text goes on in the new day. Its calls so far are paid, and a stop here would lose them.
                    self.ready()
                    ticket = self.hold(need, attempt == 1)
                answer = failed = clock = None
                # Every hold of a server has the server's process id, which lives for days: one left open would
                # be waited for by every later call. So it is settled whatever happens here, at the ceiling
                # where nothing better is known.
                cost, theirs = need, None
                try:
                    try:
                        answer = run(model, input)
                    except Exception as error:
                        failed = error
                    said = failed if failed is not None else answer
                    usage, date = getattr(said, "usage", None), getattr(said, "date", None)
                    # Free only where Cloudflare refused the request itself.
                    refused = isinstance(failed, (ProviderError, QuotaError)) and not failed.unknown
                    cost = cost_of(model, usage, need) if usage is not None else 0 if refused else need
                    clock = self._clock_fault(date)
                    theirs = date if clock else None
                finally:
                    ticket.settle(cost, theirs)
                if cost > need:
                    self.warn(f"warning: a call of {model.alias} cost {num(cost)}, more than the {num(need)} "
                              "held for it")
                if clock:
                    clock.sent = True
                    raise clock
                if failed is None:
                    return answer
                if getattr(failed, "again", None) is None or attempt == TRIES:
                    raise failed
                self.wait(failed.again)

        return call


def describe(budget):
    state = budget.state()
    if not state:
        return "The ledger has no count for today: no run has read the day's figure from Cloudflare yet."
    figure = state.get("figure")
    read = f", read from Cloudflare as {num(figure['n'])} in all at {figure['at']}" if figure else ""
    left = f"{num(state['left'])} left" if state["left"] > 0 else "nothing left"
    holds = [f"  {id}: {num(hold['n'])} since {hold.get('at')}, its process "
             f"{'lives' if budget.living(hold) else 'is gone: counted until the day ends'}"
             for id, hold in state["holds"].items()]
    return "\n".join([
        f"{state['day']} UTC, {state['file']}",
        f"spent by this machine: {num(state['spent'])}",
        f"used outside its count: {num(state['outside'])}{read}",
        f"held by calls on their way: {num(state['held'])}",
        *holds,
        f"used: {num(state['used'])} of {num(state['limit'])}, {left}",
    ])
