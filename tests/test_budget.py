"""The budget's rows of the parity checklist (B1 to B39, and W5). Every budget here has a ledger in a temporary
folder and a `send` of the test's own: none reads the real ledger, the token or the network."""

import inspect
import json
import os
import pwd
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
import requests

from helpers import (DAY, GEMMA, INPUT, MOST, T0, Reply, card, failing, figure, from_list, good, http_date,
                     ledger_of, no_send, not_authorized, open_budget, stated, with_figure)
from lisan import budget, cloudflare
from lisan.__main__ import main
from lisan.budget import BudgetError, CountError
from lisan.cloudflare import ProviderError, QuotaError
from lisan.models import resolve

ACCOUNT = "0123456789abcdef0123456789abcdef"

GONE = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, text=True)
GONE = int(GONE.stdout)


def rounded(n):
    return round(n * 1000) / 1000


def guarded(opened, *replies, seen=None):
    """One call through the guard, answered from the list."""
    send = from_list(list(replies), seen)
    return opened.wrap(lambda model, input: cloudflare.run(model, input, "test", send))(GEMMA, INPUT)


def failing_with(opened, error):
    def run(model, input):
        raise error
    with pytest.raises(type(error)):
        opened.wrap(run)(GEMMA, INPUT)


def test_B1_B2_the_ledger_moves_only_together_with_the_account(monkeypatch, tmp_path):
    """HOME, XDG, CF_ACCOUNT_ID and the other names move nothing. The one variable that names the account
    moves the request's address, the query of the day's figure and the ledger's folder together: another id
    is another quota with another ledger, never the same account with an empty one."""
    before = budget.ledger_dir()
    for name in ("HOME", "XDG_CACHE_HOME", "TRANSLATE_BUDGET_DIR", "LISAN_BUDGET_DIR", "LISAN_LEDGER"):
        monkeypatch.setenv(name, str(tmp_path))
    for name in ("CF_ACCOUNT_ID", "CLOUDFLARE_TRANSLATION_ACCOUNT", "CLOUDFLARE_ACCOUNT", "LISAN_ACCOUNT"):
        monkeypatch.setenv(name, "f" * 32)
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    assert budget.ledger_dir() == before == home / ".cache" / "openbook-translate" / ACCOUNT
    assert budget.Budget().dir == before and budget.Budget().account == ACCOUNT
    # outside every repository: no checkout lies under the cache folder of the home
    assert Path(__file__).resolve().parents[1] not in before.parents
    # the account's own variable, with white space around it and in capitals
    other = "ab" * 16
    monkeypatch.setenv(cloudflare.ACCOUNT_VARIABLE, f"  {other.upper()}\n")
    seen = []

    def send(url, **more):
        seen.append((url, more.get("json")))
        raise RuntimeError("no network in a test")

    one = budget.Budget(token="t", send=send)
    assert one.account == other and one.dir == home / ".cache" / "openbook-translate" / other
    # the id is read once: a change of the variable after that moves nothing of this run
    monkeypatch.setenv(cloudflare.ACCOUNT_VARIABLE, "cd" * 16)
    with pytest.raises(RuntimeError):
        one._read_figure()
    assert seen[0][1]["variables"]["a"] == other and one.dir.name == other
    with pytest.raises(cloudflare.ProviderError):
        cloudflare.run(GEMMA, INPUT, "t", send, account=one.account)
    assert seen[1][0] == f"https://api.cloudflare.com/client/v4/accounts/{other}/ai/run/{GEMMA.id}"


@pytest.mark.parametrize("value, said", [
    (None, "CLOUDFLARE_ACCOUNT_ID is not set"), ("  ", "CLOUDFLARE_ACCOUNT_ID is not set"),
    ("someoneelse", "is no id of a Cloudflare account"), ("g" * 32, "is no id of a Cloudflare account"),
    ("a" * 31, "is no id of a Cloudflare account")])
def test_a_missing_or_wrong_account_ends_before_any_request(monkeypatch, value, said):
    """No request is sent, so it costs nothing; no other name stands in for the variable."""
    monkeypatch.delenv(cloudflare.ACCOUNT_VARIABLE, raising=False)
    monkeypatch.setenv("CF_ACCOUNT_ID", "f" * 32)
    if value is not None:
        monkeypatch.setenv(cloudflare.ACCOUNT_VARIABLE, value)

    def send(url, **more):
        raise AssertionError("a request was sent")

    with pytest.raises(cloudflare.ProviderError, match=said) as error:
        cloudflare.run(GEMMA, INPUT, "a-secret-token", send)
    assert "a-secret-token" not in str(error.value) and not error.value.unknown and error.value.usage is None
    one = budget.Budget(token="a-secret-token", send=send)
    assert one.account is None
    for reach in (lambda: one.dir, one.read, one._read_figure):
        with pytest.raises(budget.CountError, match=said) as error:
            reach()
        assert "a-secret-token" not in str(error.value)
    # the run card needs no account: a run with an agent as its source has one
    assert one.run_id is None and one.limit == budget.FREE_NEURONS


def test_the_run_card_is_kept_outside_the_accounts_folder(monkeypatch):
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    assert budget._card_file("a-story-1234abcd", None) == (
        home / ".cache" / "openbook-translate" / "runs" / "a-story-1234abcd.json")


def test_B3_a_missing_ledger_is_never_nothing_used(tmp_path):
    blind = open_budget(tmp_path, send=lambda url, **kw: not_authorized())
    for refused in (blind.ready, lambda: blind.room(1), lambda: blind.hold(1), blind.check):
        with pytest.raises(CountError):
            refused()
    assert list(tmp_path.glob("*.json")) == []
    assert blind.state() is None
    opened = stated(tmp_path, 31566)
    assert opened.state()["outside"] == 31566
    with pytest.raises(BudgetError):
        opened.check()


def test_B4_the_figure_never_lowers(tmp_path):
    clock, asked, replies = [T0], [], []
    opened = open_budget(tmp_path, now=lambda: clock[0], send=from_list(replies, asked))
    replies.append(figure(0))
    opened.ready()
    assert opened.state()["outside"] == 0
    opened.hold(200).settle(200)
    still_open = opened.hold(50)
    opened.ready()
    assert len(asked) == 1

    clock[0] += 6 * 60
    replies.append(figure(950))
    opened.ready()
    # the figure holds this machine's 200 and its hold of 50 too
    assert opened.state()["outside"] == 700
    clock[0] += 6 * 60
    replies.append(figure(600))
    opened.ready()
    assert opened.state()["outside"] == 700
    still_open.settle(10)
    assert opened.state()["used"] == 910

    assert len(asked) == 3
    for request in asked:
        assert request["url"] == "https://api.cloudflare.com/client/v4/graphql"
        assert request["json"]["variables"]["s"] == "2026-12-24T00:00:00Z"
        assert request["json"]["variables"]["a"] == ACCOUNT
    # a second budget within the five minutes reads no figure
    open_budget(tmp_path, now=lambda: clock[0] + 60).ready()


def test_B5_a_figure_that_cannot_be_read_stops(tmp_path):
    def lost(url, **kwargs):
        raise requests.ConnectionError("getaddrinfo ENOTFOUND")

    empty = Reply(200, {"data": {"viewer": {"accounts": []}}})
    for at, (reason, options) in enumerate([
        ("not authorized for that account", {"send": lambda url, **kw: not_authorized()}),
        ("CLOUDFLARE_TRANSLATION_TOKEN is not set", {"token": None}),
        ("getaddrinfo", {"send": lost}),
        ("HTTP 500 with no figure", {"send": lambda url, **kw: Reply(500)}),
        ("HTTP 200 with no figure", {"send": lambda url, **kw: empty}),
    ]):
        dir = tmp_path / str(at)
        dir.mkdir()
        with pytest.raises(CountError) as caught:
            open_budget(dir, **options).ready()
        said = str(caught.value)
        assert reason in said and "Account Analytics: Read" in said
        # it offers no flag and no other way on
        assert "--" not in said
        assert list(dir.iterdir()) == []


def test_B7_the_limit(tmp_path):
    assert budget.parse_limit(None) == 10000
    assert budget.parse_limit("15000") == 15000
    for bad in ("0", "-5", "1.5", "many", "", "1e5", " 20000"):
        with pytest.raises(ValueError, match="whole number above 0"):
            budget.parse_limit(bad)
    for bad in (0, -5, 1.5, "20000", True):
        with pytest.raises(ValueError, match="whole number above 0"):
            budget.write_card("run", bad, dir=tmp_path)
    assert stated(tmp_path, 0).limit == 10000


def test_B8_B1_the_package_reads_two_env_variables_the_token_and_the_account():
    """The rule itself, and not a list of names a test thought of: the only reads of the environment in the
    package are in lisan/cloudflare.py. Two read the token, and one the account's id. The fourth takes the
    token out, for the environment of kitap and Node."""
    package = Path(budget.__file__).parent
    reads = [(file.name, line.strip()) for file in sorted(package.glob("*.py"))
             for line in file.read_text().splitlines()
             if re.search(r"\benviron\b|\bgetenv\b|\bexpanduser\b|\bPath\.home\b|\bexpandvars\b", line)
             and not line.lstrip().startswith("#") and "environment" not in line]
    assert [name for name, _ in reads] == ["cloudflare.py"] * 4, reads
    without = "return {name: value for name, value in os.environ.items() if name != TOKEN_VARIABLE}"
    assert sorted("os.environ.get(TOKEN_VARIABLE)" in line or line == without for _, line in reads) == [False, True,
                                                                                                         True, True]
    assert sum("os.environ.get(ACCOUNT_VARIABLE)" in line for _, line in reads) == 1
    assert cloudflare.ACCOUNT_VARIABLE == "CLOUDFLARE_ACCOUNT_ID"
    assert [line for _, line in reads].count(without) == 1, reads


def test_B8_no_env_variable_raises_the_limit(monkeypatch, tmp_path):
    for name in ("SPEND_UP_TO", "FREE_NEURONS", "LEDGER_ONLY", "LISAN_LIMIT", "LISAN_SPEND_UP_TO", "LISAN_SESSION"):
        monkeypatch.setenv(name, "50000")
    assert budget.parse_limit(None) == 10000
    opened = stated(tmp_path, 10000)
    assert opened.limit == 10000
    with pytest.raises(BudgetError, match="10,000 of 10,000 used"):
        opened.check()


def test_B9_the_raise_line():
    assert budget.raise_line(10000) is None
    assert budget.raise_line(500) is None
    assert budget.raise_line(15000) == ("limit raised to 15,000 for this run: up to 5,000 neurons above the free "
                                        "allowance are paid for, about $0.06")
    assert "about $0.24" in budget.raise_line(32000)


def test_B11_the_ceiling_of_a_call_and_what_it_cost():
    assert budget.tokens_in("abcdefgh") == 2
    assert budget.tokens_in("abcde") == 2
    assert budget.tokens_in("ağaç") == 3
    body = budget.request_body(GEMMA, {"text": "x" * 400, "system": "y" * 400})
    assert body["max_tokens"] == 1200
    assert budget.request_body(GEMMA, {"text": "short", "system": "s"})["max_tokens"] == 512
    assert budget.ceiling(GEMMA, body) == (200 * 9091 + 1200 * 27273) / 1e6
    # read from the request itself: a change of max_tokens moves the hold too
    assert budget.ceiling(GEMMA, {**body, "max_tokens": 2400}) == (200 * 9091 + 2400 * 27273) / 1e6
    assert budget.cost_of(GEMMA, {"input": 1000, "output": 1000, "neurons": 7.5}, 99) == 7.5
    assert budget.cost_of(GEMMA, {"input": 1000, "output": 1000, "neurons": None}, 99) == (9091 + 27273) / 1000
    assert budget.cost_of(GEMMA, {"input": 0, "output": 0, "neurons": 0}, 99) == 0
    with pytest.raises(CountError, match="no rates"):
        budget.rates_of(resolve("eurollm"))
    with pytest.raises(CountError, match="no rates"):
        budget.ceiling(resolve("eurollm"), body)


def test_8_5_a_length_is_counted_in_utf16_units_so_no_ceiling_is_lower_than_before():
    assert budget.tokens_in("😀") == 2
    assert budget.request_body(GEMMA, {"text": "😀" * 200, "system": ""})["max_tokens"] == 1200


def test_B12_a_hold_is_replaced_by_the_true_cost(tmp_path):
    # every hold is taken as one of a dead process here: a hold of a living one would be waited for
    opened = stated(tmp_path, 9900, alive=lambda pid: False)
    first = opened.hold(80)
    assert opened.state()["used"] == 9980
    with pytest.raises(BudgetError):
        opened.hold(30)
    first.settle(50)
    first.settle(50)
    assert (opened.state()["spent"], opened.state()["held"]) == (50, 0)
    opened.hold(30)
    assert opened.state()["used"] == 9980
    with pytest.raises(BudgetError, match="the next text can cost up to 30"):
        opened.room(30)
    opened.room(20)


def test_B12_a_hold_before_every_try(tmp_path):
    opened, held = stated(tmp_path, 0), []

    def run(model, input):
        held.append(opened.state()["held"])
        return cloudflare.Answer("Merhaba.", {"input": 1, "output": 1, "neurons": 3}, None)

    opened.wrap(run)(GEMMA, INPUT)
    assert held == [MOST]
    assert (opened.state()["held"], opened.state()["spent"]) == (0, 3)


def test_B13_a_call_at_its_ceiling_never_passes_the_limit(tmp_path):
    opened = stated(tmp_path, 0, session=card(tmp_path, 100))
    calls = []

    def run(model, input):
        calls.append(1)
        return cloudflare.Answer("Merhaba.", {"input": 0, "output": 0, "neurons": MOST}, None)

    call = opened.wrap(run)
    with pytest.raises(BudgetError) as refused:
        for _ in range(20):
            call(GEMMA, INPUT)
    assert len(calls) == int(100 // MOST)
    assert opened.state()["spent"] <= 100 and opened.state()["held"] == 0
    assert str(refused.value) == (f"stopped: today's neuron budget is used up: {budget.num(len(calls) * MOST)} of 100 "
                                  f"used, and the next call can cost up to {budget.num(MOST)}. Nothing else takes "
                                  "over. Texts already written are kept.")


def test_B14_an_error_is_counted_by_what_is_known(tmp_path):
    opened = stated(tmp_path, 0)
    # a refused request, a 4xx other than 429, is free
    failing_with(opened, ProviderError("an error answer"))
    assert opened.state()["spent"] == 0
    failing_with(opened, ProviderError("cut off", usage={"input": 0, "output": 0, "neurons": 3}))
    assert opened.state()["spent"] == 3
    failing_with(opened, ProviderError("no answer", unknown=True))
    assert opened.state()["spent"] == rounded(3 + MOST)
    failing_with(opened, TypeError("a fault of the code after the call left"))
    assert opened.state()["spent"] == rounded(3 + 2 * MOST)
    assert opened.state()["held"] == 0
    with pytest.raises(ProviderError, match="10000"):
        guarded(opened, failing(401, 10000, "auth"))
    assert opened.state()["spent"] == rounded(3 + 2 * MOST)


def test_B14_a_hold_is_settled_whatever_ends_the_call(tmp_path):
    # Every hold of a server has the server's process id: one left open would be waited for by each later call.
    opened = stated(tmp_path, 0)

    def run(model, input):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        opened.wrap(run)(GEMMA, INPUT)
    assert (opened.state()["held"], opened.state()["spent"]) == (0, rounded(MOST))


def test_B15_an_unreadable_body_counts_at_the_ceiling(tmp_path):
    opened = stated(tmp_path, 0)
    with pytest.raises(ProviderError) as lost:
        guarded(opened, Reply(200, lost=True))
    assert lost.value.unknown
    assert (opened.state()["spent"], opened.state()["held"]) == (rounded(MOST), 0)


def test_B16_a_5xx_and_a_429(tmp_path):
    def busy():
        return failing(429, 3040, "busy", {"retry-after": "1"})

    opened, seen = stated(tmp_path / "a", 0), []
    with pytest.raises(ProviderError, match="HTTP 504"):
        guarded(opened, *[failing(504)] * 5, seen=seen)
    assert len(seen) == 1
    assert opened.state()["spent"] == rounded(MOST)

    waits = []
    opened, seen = stated(tmp_path / "b", 0, wait=waits.append), []
    assert guarded(opened, busy(), good(4), seen=seen).text == "Merhaba."
    assert len(seen) == 2 and waits == [1]
    assert opened.state()["spent"] == rounded(MOST + 4)

    opened, seen = stated(tmp_path / "c", 0), []
    with pytest.raises(ProviderError, match="3040"):
        guarded(opened, busy(), busy(), busy(), good(4), seen=seen)
    assert len(seen) == 2
    assert opened.state()["spent"] == rounded(2 * MOST)

    # the second try does not ride on the first one's hold: with room for one ceiling only, it is refused
    opened, seen = stated(tmp_path / "d", 0, session=card(tmp_path / "d", int(MOST * 1.5))), []
    with pytest.raises(BudgetError):
        guarded(opened, busy(), good(4), seen=seen)
    assert len(seen) == 1 and opened.state()["held"] == 0


def test_B17_not_sent_again_after_a_network_failure(tmp_path):
    opened, seen = stated(tmp_path, 0), []
    with pytest.raises(ProviderError, match="socket hang up"):
        guarded(opened, requests.ConnectionError("socket hang up"), good(), seen=seen)
    assert len(seen) == 1
    assert (opened.state()["spent"], opened.state()["held"]) == (rounded(MOST), 0)


def test_B18_a_living_hold_is_waited_for(tmp_path):
    stated(tmp_path, 9900)
    theirs = open_budget(tmp_path).hold(80)
    waits, told = [], []

    def wait(seconds):
        waits.append(seconds)
        if len(waits) == 3:
            theirs.settle(20)

    opened = open_budget(tmp_path, warn=told.append, wait=wait)
    opened.hold(50)
    assert waits == [1, 1, 1]
    assert len(told) == 1
    assert told[0].startswith("waiting: 50 neurons do not fit beside the holds of calls still on their way (")
    assert opened.state()["used"] == 9970


def test_B18_a_dead_hold_is_not_waited_for(tmp_path):
    def no_wait(seconds):
        raise AssertionError("it waited for a dead process")

    stated(tmp_path, 9900).hold(80)
    after = open_budget(tmp_path, alive=lambda pid: False, wait=no_wait)
    with pytest.raises(BudgetError):
        after.hold(50)
    after.hold(20)
    with pytest.raises(BudgetError):
        after.check()


def test_B19_an_old_hold_is_not_waited_for(tmp_path):
    def no_wait(seconds):
        raise AssertionError("it waited for a hold six hours old")

    opened = stated(tmp_path, 9900, wait=no_wait)
    file = Path(opened.state()["file"])
    ledger = json.loads(file.read_text())
    # its process id lives again: it is this process
    ledger["holds"]["77-1"] = {"n": 80, "pid": os.getpid(), "at": budget.iso(T0 - 6 * 3600)}
    file.write_text(json.dumps(ledger))
    opened.check()
    with pytest.raises(BudgetError):
        opened.hold(50)
    with pytest.raises(BudgetError):
        opened.room(50)
    opened.hold(20)


def test_B20_a_hold_of_a_gone_process_counts(tmp_path):
    opened = stated(tmp_path, 9000)
    file = Path(opened.state()["file"])
    ledger = json.loads(file.read_text())
    ledger["holds"][f"{GONE}-1"] = {"n": 1000, "pid": GONE, "at": budget.iso(T0)}
    file.write_text(json.dumps(ledger))
    assert opened.state()["used"] == 10000
    with pytest.raises(BudgetError, match="no text was started"):
        opened.check()


def test_B22_a_hold_is_settled_in_its_own_day(tmp_path):
    clock = [T0 + 11 * 3600 + 59 * 60 + 30]
    stated(tmp_path, 0, now=lambda: clock[0])
    opened = open_budget(tmp_path, now=lambda: clock[0])
    ticket = opened.hold(40)
    clock[0] += 60
    ticket.settle(12)
    assert [file.name for file in tmp_path.iterdir()] == ["2026-12-24.json"]
    assert (ledger_of(tmp_path)["spent"], ledger_of(tmp_path)["holds"]) == (12, {})
    # the new day has no count yet
    assert opened.state() is None
    with pytest.raises(CountError):
        opened.hold(1)


def test_B23_time_does_not_go_back(tmp_path):
    stated(tmp_path, 2000, now=lambda: T0 - DAY)
    stated(tmp_path, 9000)
    back = open_budget(tmp_path, now=lambda: T0 - DAY)
    for refused in (back.ready, lambda: back.hold(1), lambda: back.room(1), back.check):
        with pytest.raises(CountError, match="holds a count for 2026-12-24, and this machine's clock says today is "
                                             "2026-12-23 UTC: time does not go back"):
            refused()
    hours = open_budget(tmp_path, now=lambda: T0 - 3 * 3600)
    with pytest.raises(CountError, match="count was taken at 2026-12-24T12:00:00.000Z, and this machine's clock says "
                                         "it is 2026-12-24T09:00:00.000Z"):
        hours.ready()
    with pytest.raises(CountError):
        hours.check()


def test_B24_B25_a_clock_a_day_off(tmp_path):
    ahead, date = T0 + DAY, {"date": http_date(T0)}
    dir = tmp_path / "a"
    opened, seen = stated(dir, 0, now=lambda: ahead), []
    with pytest.raises(CountError, match="clock says 2026-12-25T12:00:00.000Z and Cloudflare's says "
                                         "2026-12-24T12:00:00.000Z"):
        guarded(opened, good(26, date), good(26, date), seen=seen)
    assert len(seen) == 1
    # the cost goes to Cloudflare's day
    assert json.loads((dir / "2026-12-24.json").read_text())["spent"] == 26
    assert (opened.state()["spent"], opened.state()["held"]) == (0, 0)
    with pytest.raises(CountError, match="time does not go back"):
        open_budget(dir).ready()
    # the file that only this record made holds no figure: the day's use is still read from Cloudflare
    (dir / "2026-12-25.json").unlink()
    right = open_budget(dir, send=with_figure(526))
    right.ready()
    assert (right.state()["spent"], right.state()["used"]) == (26, 526)

    failed = stated(tmp_path / "b", 0, now=lambda: ahead)
    with pytest.raises(CountError, match="the days differ"):
        guarded(failed, failing(504, headers=date))
    assert failed.state()["spent"] == 0

    reads = open_budget(tmp_path / "c", now=lambda: ahead, send=lambda url, **kw: figure(0, date))
    with pytest.raises(CountError, match="the days differ.*No call was made"):
        reads.ready()
    assert not (tmp_path / "c").exists() or list((tmp_path / "c").iterdir()) == []

    # B25: around 00:00 UTC two right clocks name two days for a moment
    midnight = T0 + 12 * 3600 - 1
    near = stated(tmp_path / "d", 0, now=lambda: midnight)
    assert guarded(near, good(26, {"date": http_date(midnight + 3)})).text == "Merhaba."
    assert near.state()["spent"] == 26


def test_B26_nobody_takes_over_a_lock(tmp_path):
    opened = stated(tmp_path, 0, lock_wait=0.1)
    file = Path(opened.state()["file"])
    lock = Path(f"{file}.lock")
    lock.write_text("")
    os.utime(lock, (T0 - 3600, T0 - 3600))
    for each in (opened, open_budget(tmp_path, lock_wait=0.1)):
        with pytest.raises(CountError) as stuck:
            each.hold(1)
        assert str(lock) in str(stuck.value)
    assert lock.exists()
    assert opened.state()["held"] == 0
    assert budget.Budget(dir=tmp_path).lock_wait == 10


def test_B27_a_ledger_that_makes_no_sense(tmp_path):
    opened = stated(tmp_path, 31566)
    file = Path(opened.state()["file"])
    sound = json.loads(file.read_text())
    bad = [{"spent": -50000}, {"outside": -1}, {"spent": None}, {"outside": "many"}, {"spent": float("nan")},
           {"holds": {"1-1": {"pid": 1}}}, {"holds": {"1-1": {"n": 5}}}, {"holds": {"1-1": {"n": -5, "pid": 1}}},
           {"holds": [None]}, {"holds": {"1-1": None}}, {"day": "2026-12-23"}]
    for change in bad:
        file.write_text(json.dumps({**sound, **change}))
        with pytest.raises(CountError, match="cannot be read as the count of its day"):
            opened.check()
        with pytest.raises(CountError):
            opened.hold(100)
    # a file that is not JSON is not an empty ledger
    file.write_text('{ "day": "2026-12-24", "spent": 12')
    with pytest.raises(CountError, match="cannot be read as the count of its day"):
        opened.state()
    with pytest.raises(CountError):
        opened.ready()


def test_B28_eight_processes_on_one_ledger(tmp_path):
    stated(tmp_path, 0)
    card(tmp_path, 1000)
    code = f"""
import time
from lisan.budget import Budget, BudgetError
def no_send(url, **kwargs):
    raise SystemExit("no request here")
opened = Budget(dir={str(tmp_path)!r}, session="run", now=lambda: {T0}, warn=lambda line: None,
                wait=lambda seconds: time.sleep(0.005), send=no_send)
made = 0
for _ in range(40):
    try:
        ticket = opened.hold(10)
    except BudgetError:
        continue
    made += 1
    time.sleep(0.001)
    ticket.settle(10)
print(made)
"""
    env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    running = [subprocess.Popen([sys.executable, "-c", code], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True) for _ in range(8)]
    made = []
    for process in running:
        out, error = process.communicate(timeout=120)
        assert process.returncode == 0, error
        made.append(int(out))
    assert sum(made) == 100
    assert (ledger_of(tmp_path)["spent"], ledger_of(tmp_path)["holds"]) == (1000, {})
    assert [file.name for file in tmp_path.iterdir() if file.is_file() and file.suffix != ".json"] == []


def test_B28_threads_of_one_process_spend_the_limit_and_no_more(tmp_path):
    # a draft's texts run on threads of the server, which share one process id
    # threads that wait for each other's holds wait for real here: a short sleep, so none spins
    opened = stated(tmp_path, 0, session=card(tmp_path, 300), wait=lambda seconds: time.sleep(0.001))
    made = []

    def work():
        for _ in range(20):
            try:
                ticket = opened.hold(10)
            except BudgetError:
                continue
            made.append(1)
            ticket.settle(10)

    threads = [threading.Thread(target=work) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(made) == 30 and ledger_of(tmp_path)["spent"] == 300


def test_B29_two_budgets_keep_their_holds_apart(tmp_path):
    stated(tmp_path, 0)
    open_budget(tmp_path).hold(80)
    open_budget(tmp_path).hold(70)
    assert open_budget(tmp_path).state()["held"] == 150
    assert len(open_budget(tmp_path).state()["holds"]) == 2


def test_B30_a_call_above_its_hold_is_said(tmp_path):
    told = []
    opened = stated(tmp_path, 0, warn=told.append)
    guarded(opened, good(MOST + 20))
    assert told == [f"warning: a call of gemma-4 cost {budget.num(MOST + 20)}, more than the {budget.num(MOST)} held "
                    "for it"]
    guarded(opened, good(1))
    assert len(told) == 1


def test_B35_the_state_is_printed(tmp_path):
    lines = []
    assert main(["budget"], budget=open_budget(tmp_path), out=lines.append) == 0
    assert lines == ["The ledger has no count for today: no run has read the day's figure from Cloudflare yet."]
    opened = stated(tmp_path, 9000)
    opened.hold(40).settle(26)
    opened.hold(80)
    lines = []
    assert main(["budget"], budget=opened, out=lines.append) == 0
    said = lines[0].splitlines()
    assert said[0] == f"2026-12-24 UTC, {tmp_path / '2026-12-24.json'}"
    assert said[1:4] == ["spent by this machine: 26",
                         "used outside its count: 9,000, read from Cloudflare as 9,000 in all at "
                         "2026-12-24T12:00:00.000Z",
                         "held by calls on their way: 80"]
    assert said[4].endswith(": 80 since 2026-12-24T12:00:00.000Z, its process lives")
    assert said[5] == "used: 9,106 of 10,000, 894 left"


def test_B36_no_usage_counts_at_the_ceiling(tmp_path):
    opened = stated(tmp_path, 0)
    answer = guarded(opened, Reply(200, {"success": True, "result": {"response": "Merhaba."}}))
    assert (answer.text, answer.usage) == ("Merhaba.", None)
    assert opened.state()["spent"] == rounded(MOST)


@pytest.mark.parametrize("usage", [
    {}, {"neurons": None}, {"prompt_tokens": 0, "completion_tokens": 0}, {"neurons": -500}, {"neurons": -0.5},
    {"neurons": "7"}, {"neurons": True}, {"prompt_tokens": -3, "completion_tokens": 5},
    {"prompt_tokens": 120}, {"prompt_tokens": "120", "completion_tokens": "20"},
], ids=repr)
def test_B36_a_usage_that_says_nothing_counts_at_the_ceiling(tmp_path, usage):
    opened = stated(tmp_path, 0)
    guarded(opened, Reply(200, {"success": True, "result": {"response": "Merhaba.", "usage": usage}}))
    assert opened.state()["spent"] == rounded(MOST)


def test_B36_a_figure_that_is_no_amount_is_the_ceiling():
    for neurons in (float("nan"), float("inf"), -1, "7", True):
        assert budget.cost_of(GEMMA, {"neurons": neurons, "input": 10, "output": 10}, 99) == 99
    for usage in ({}, {"input": None, "output": None}, {"input": 0, "output": 0}, {"input": 5}):
        assert budget.cost_of(GEMMA, usage, 99) == 99


def test_B3_B24_a_ledger_with_no_figure_is_no_count(tmp_path):
    """A clock fault records its cost in Cloudflare's day and so makes that day's file, with no figure in it.
    When the clock is right again, that file is today's: it must not pass as a count read from Cloudflare."""
    clock = [T0 - DAY]
    opened = stated(tmp_path, 0, now=lambda: clock[0])
    with pytest.raises(CountError, match="clock"):
        guarded(opened, good(26, {"date": http_date(T0)}))
    clock[0] = T0
    today = json.loads((tmp_path / "2026-12-24.json").read_text())
    assert (today["figure"], today["spent"]) == (None, 26)
    for refused in (opened.check, lambda: opened.room(1), lambda: opened.hold(1)):
        with pytest.raises(CountError, match="the ledger has no count for today"):
            refused()
    with pytest.raises(CountError, match="has no count for today"):
        with opened.text(1):
            pass
    assert json.loads((tmp_path / "2026-12-24.json").read_text())["holds"] == {}
    # the figure is read, and then the file counts: what was recorded in it is kept
    open_budget(tmp_path, send=with_figure(500)).ready()
    opened.check()
    # Cloudflare's figure holds the 26 too, since it billed them in this day
    state = opened.state()
    assert (state["used"], state["spent"], state["outside"]) == (500, 26, 474)


def test_B21_room_waits_for_a_living_hold_and_does_not_take_it_for_room(tmp_path):
    for ask in ("room", "text", "hold"):
        dir = tmp_path / ask
        dir.mkdir()
        waited = []

        def wait(seconds, dir=dir):
            waited.append(seconds)
            assert len(waited) < 5
            other.settle(10)

        opened = stated(dir, 9900, wait=wait)
        other = open_budget(dir).hold(60)
        if ask == "room":
            opened.room(50)
        elif ask == "hold":
            opened.hold(50)
        else:
            with opened.text(50):
                pass
        assert waited == [1], ask


def test_B21_a_text_must_fit_beside_what_the_started_texts_still_owe(tmp_path):
    waits = []

    def wait(seconds):
        waits.append(seconds)
        time.sleep(0.005)

    opened = stated(tmp_path, 9900, wait=wait)
    asked, started, second = threading.Event(), threading.Event(), threading.Event()

    def first():
        with opened.text(60):
            opened.hold(20).settle(20)
            started.set()
            asked.wait(10)
            # its own calls still fit: what it owes is its own. Each costs less than its ceiling
            opened.hold(20).settle(10)
            opened.hold(20).settle(10)

    def next_text():
        with opened.text(50):
            second.set()

    thread, other = threading.Thread(target=first), threading.Thread(target=next_text)
    thread.start()
    assert started.wait(10)
    # 80 are left and the first text still owes 40: a call of 50 does not fit, and nothing asks room for it
    try:
        for refused in (lambda: opened.room(50), lambda: opened.hold(50)):
            with pytest.raises(BudgetError, match="can cost up to 50"):
                refused()
        opened.room(40)
        # A text of 50 fits the day and not beside the 40. It does not start, and it is no stop either: the
        # gates of a run read the ledger alone and would see room, so the draft would be run again to stop
        # again. It waits for the text on its way to end.
        other.start()
        assert not second.wait(0.2) and waits
    finally:
        asked.set()
        thread.join()
        other.join(10)
    assert second.is_set() and opened.state()["spent"] == 40
    # when the first text ended, it owes nothing
    opened.room(40)
    with opened.text(40):
        pass
    # a text that does not fit the day by itself is the stop, with nothing on its way
    with pytest.raises(BudgetError, match="can cost up to 90"):
        opened.text(90).__enter__()


def test_B22_a_text_on_its_way_when_the_day_turns_goes_on_in_the_new_day(tmp_path):
    clock, figures = [T0 + DAY / 2 - 10], []

    def send(url, **kwargs):
        figures.append(kwargs["json"]["variables"]["s"])
        return figure(100)

    opened = open_budget(tmp_path, now=lambda: clock[0], send=send)
    opened.ready()
    call = opened.wrap(lambda model, input: cloudflare.Answer("Merhaba.", {"neurons": 5}, None))
    with opened.text(3 * MOST):
        call(GEMMA, INPUT)
        clock[0] += 20
        call(GEMMA, INPUT)
    assert figures == ["2026-12-24T00:00:00Z", "2026-12-25T00:00:00Z"]
    old, new = (json.loads((tmp_path / f"2026-12-{day}.json").read_text()) for day in (24, 25))
    assert (old["spent"], new["spent"], new["outside"], new["holds"]) == (5, 5, 100, {})
    # where the new day's figure cannot be read, the stop says so
    clock[0] += DAY
    blind = open_budget(tmp_path, now=lambda: clock[0], send=lambda url, **kw: not_authorized())
    with pytest.raises(CountError, match="usage figure for today cannot be read"):
        blind.wrap(lambda model, input: pytest.fail("a call was sent"))(GEMMA, INPUT)


def test_B16_a_429_that_asks_for_a_long_wait_is_not_sent_again(tmp_path):
    waited = []
    opened = stated(tmp_path, 0, wait=waited.append)
    for asked in ("86400", "61"):
        with pytest.raises(ProviderError):
            guarded(opened, failing(429, 1, "slow down", {"retry-after": asked}))
    assert waited == []
    guarded(opened, failing(429, 1, "slow down", {"retry-after": "60"}), good())
    assert waited == [60]


def test_8_5_a_process_it_may_not_signal_is_alive(monkeypatch):
    def kill(error):
        def raising(pid, signal):
            assert signal == 0
            raise error
        return raising

    monkeypatch.setattr(budget.os, "kill", kill(PermissionError()))
    assert budget.is_alive(1) is True
    monkeypatch.setattr(budget.os, "kill", kill(ProcessLookupError()))
    assert budget.is_alive(1) is False
    assert budget.is_alive(0) is False and budget.is_alive(-1) is False


def test_B37_a_200_that_failed(tmp_path):
    opened = stated(tmp_path, 0)
    with pytest.raises(ProviderError, match="5000"):
        guarded(opened, failing(200, 5000))
    assert opened.state()["spent"] == rounded(MOST)


def test_B38_the_quota_error_is_free(tmp_path):
    opened, seen = stated(tmp_path, 0), []
    with pytest.raises(QuotaError, match="3036"):
        guarded(opened, failing(429, 3036, "used up"), good(), seen=seen)
    # it counts 0, and it is not sent again: the run stops
    assert len(seen) == 1
    assert (opened.state()["spent"], opened.state()["held"]) == (0, 0)
    assert not issubclass(QuotaError, ProviderError)


def test_B39_the_figure_has_a_time_limit(tmp_path, monkeypatch):
    seen = []
    open_budget(tmp_path / "a", send=from_list([figure(0)], seen)).ready()
    assert seen[0]["timeout"] == 30
    with pytest.raises(CountError, match="cannot be read"):
        open_budget(tmp_path / "b", send=from_list([requests.Timeout("read timed out")])).ready()
    # `requests` counts the time between two bytes, so the read holds a clock of its own
    ticks = iter([0, 31])
    monkeypatch.setattr(budget.time, "monotonic", lambda: next(ticks))
    with pytest.raises(CountError, match="no answer in 30 seconds"):
        open_budget(tmp_path / "c", send=from_list([figure(0)])).ready()
    assert not list((tmp_path / "c").glob("*.json"))


def test_W5_a_limit_lives_with_its_card(tmp_path):
    clock = [T0]
    opened = stated(tmp_path, 10500, session="run", now=lambda: clock[0], alive=lambda pid: pid != GONE)
    assert opened.limit == 10000 and opened.run_id is None
    with pytest.raises(BudgetError):
        opened.check()

    written = budget.write_card("run", 20000, dir=tmp_path, now=lambda: clock[0])
    assert json.loads((tmp_path / "runs" / "run.json").read_text()) == {
        "run": written["run"], "pid": os.getpid(), "seen": "2026-12-24T12:00:00.000Z", "limit": 20000}
    assert (opened.limit, opened.run_id) == (20000, written["run"])
    opened.check()
    assert opened.state()["left"] == 9500
    # another session, and a budget that names none, do not get it
    assert open_budget(tmp_path, session="other").limit == 10000
    assert open_budget(tmp_path).limit == 10000

    # the launcher is silent for two minutes: the card is dead
    clock[0] += 121
    assert (opened.limit, opened.run_id) == (10000, None)
    with pytest.raises(BudgetError, match="of 10,000 used"):
        opened.hold(1)
    budget.refresh_card("run", written, dir=tmp_path, now=lambda: clock[0])
    assert (opened.limit, opened.run_id) == (20000, written["run"])
    # a card that was removed is the launcher's own to write again
    budget.remove_card("run", dir=tmp_path)
    budget.refresh_card("run", written, dir=tmp_path, now=lambda: clock[0])
    assert opened.limit == 20000

    # its process is gone
    assert open_budget(tmp_path, session="run", now=lambda: clock[0], alive=lambda pid: False).limit == 10000
    # a card from the future, or one that cannot be read, is no card
    budget.write_card("run", 20000, dir=tmp_path, now=lambda: clock[0] + 600)
    assert opened.limit == 10000
    for broken in ('{"run": "x", "pid"', json.dumps({"run": "x", "pid": os.getpid(), "seen": budget.iso(clock[0]),
                                                     "limit": "20000"})):
        (tmp_path / "runs" / "run.json").write_text(broken)
        assert opened.limit == 10000

    # a card with no limit names the run and raises nothing
    plain = budget.write_card("run", None, dir=tmp_path, now=lambda: clock[0])
    assert (opened.limit, opened.run_id) == (10000, plain["run"])
    budget.remove_card("run", dir=tmp_path)
    assert opened.run_id is None
    for name in ("../elsewhere", ".", "..", ".hidden", "-x", "", "a/b"):
        with pytest.raises(ValueError):
            budget.write_card(name, 20000, dir=tmp_path)
    assert "pid" not in inspect.signature(budget.write_card).parameters


def test_W5_the_launcher_does_not_keep_a_card_it_did_not_write_alive(tmp_path):
    """Another process of the user can write the file. The launcher never reads it back to believe it: at its
    next refresh the card is removed and the launcher's run ends."""
    opened = stated(tmp_path, 10500, session="run")
    mine = budget.write_card("run", None, dir=tmp_path, now=lambda: T0)
    file = tmp_path / "runs" / "run.json"
    for forged in ({"limit": 500000}, {"run": "0123456789abcdef"}, {"pid": 1}, {"limit": 500000, "run": "x"}):
        file.write_text(json.dumps({**mine, **forged}))
        with pytest.raises(budget.CardError, match="was changed by another process") as stop:
            budget.refresh_card("run", mine, dir=tmp_path, now=lambda: T0 + 30)
        assert isinstance(stop.value, budget.StopError) and "--" not in str(stop.value)
        assert not file.exists() and (opened.limit, opened.run_id) == (10000, None)
        with pytest.raises(BudgetError):
            opened.check()
        # the launcher's own card is as it was typed
        assert mine["limit"] is None
    # a card that cannot be read is not the launcher's either
    file.write_text("{")
    with pytest.raises(budget.CardError):
        budget.refresh_card("run", mine, dir=tmp_path, now=lambda: T0 + 30)


def test_W5_cards_of_launchers_long_gone_are_removed(tmp_path):
    budget.write_card("old", 20000, dir=tmp_path, now=lambda: T0 - 2 * DAY)
    budget.write_card("other", None, dir=tmp_path, now=lambda: T0 - 60)
    budget.write_card("run", None, dir=tmp_path, now=lambda: T0)
    assert sorted(file.name for file in (tmp_path / "runs").iterdir()) == ["other.json", "run.json"]


def test_W5_the_cards_do_not_disturb_the_count(tmp_path):
    # the folder of the cards lies beside the days' files: it is no count of a later day
    opened = stated(tmp_path, 0, session=card(tmp_path, 20000))
    opened.ready()
    opened.hold(10).settle(10)
    assert opened.state()["spent"] == 10
