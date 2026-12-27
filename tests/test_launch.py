"""H2, the part of it that is lisan's: what a book's launcher calls. No start after a stop, the run card over
a long round, the token, `main`, and an option typed differently from the session's.

The launcher of a book is its own file, and its own test holds that it makes these calls (phase 2b)."""

import json
import os

import pytest

from book import STORY, TOKEN, Book
from helpers import T0
from lisan import budget, cloudflare, doors, launch
from lisan.budget import CARD_LIVES, CARD_REFRESH, CardError
from lisan.constraints import STOPPED


def test_H2_no_start_after_a_stop(tmp_path, monkeypatch):
    """A round checks, runs a draft that meets the stop, and would start agents from the check made before the
    run. Winslow's answers of that check still ask for agents: `before_agents` reads the disk, and says no."""
    book = Book(tmp_path, monkeypatch)
    book.room_for(tr=3, de=1)
    # tr is listed from an earlier run: so its strings ask for the translator as soon as it is drafted
    book.unit().list_language("tr")
    rounds = book.rounds("cloudflare", "tr", "de")
    rounds.recheck = False
    while "translate-pages-cloudflare-de" not in rounds.ran:
        started = rounds.round()
    stale = rounds.asking()
    assert stale == ["translate-strings-claude-tr"], "the check made before the run still asks for an agent"
    assert started == [] and rounds.said.startswith(f"{STOPPED}: today's neuron budget is used up")
    assert launch.before_agents(book.root, STORY, "cloudflare", ["tr", "de"]) == rounds.said
    # with an agent as the source nothing is asked of the ledger
    assert launch.before_agents(book.root, STORY, "claude", ["tr", "de"]) is None
    # a story that cannot be read is no leave to start
    assert launch.before_agents(book.root, "no-such-story", "cloudflare", ["tr"]).startswith(STOPPED)


def test_H2_before_agents_passes_while_the_run_goes_on(tmp_path, monkeypatch):
    book = Book(tmp_path, monkeypatch)
    rounds = book.rounds("cloudflare", "tr")
    assert launch.before_agents(book.root, STORY, "cloudflare", ["tr"]).startswith(
        f"{STOPPED}: the ledger has no count for today")
    rounds.round()
    assert launch.before_agents(book.root, STORY, "cloudflare", ["tr"]) is None
    rounds.go()
    assert launch.before_agents(book.root, STORY, "cloudflare", ["tr"]) is None


def test_H2_the_card_lives_over_a_round_longer_than_two_minutes(tmp_path):
    """A task of Winslow can run for half an hour. The card is written again each 30 seconds, so its limit
    holds for the whole run; a card written once a round would be dead after two minutes."""
    clock = [T0]
    card = launch.Card(tmp_path / "book", STORY, 10500, dir=tmp_path, now=lambda: clock[0]).open()
    name = doors.card_name(tmp_path / "book", STORY)
    file = tmp_path / "runs" / f"{name}.json"
    first = json.loads(file.read_text())
    assert first["limit"] == 10500 and first["pid"] == os.getpid()
    writes = 0
    for _ in range(40 * 60):
        clock[0] += 1
        card.tick()
        seen = json.loads(file.read_text())["seen"]
        writes += seen != first["seen"]
        first["seen"] = seen
        assert budget.living_card(name, dir=tmp_path, now=lambda: clock[0])["limit"] == 10500
    assert writes == 40 * 60 // CARD_REFRESH
    # without a refresh it is dead two minutes on, and the limit with it
    clock[0] += CARD_LIVES + 1
    assert budget.living_card(name, dir=tmp_path, now=lambda: clock[0]) is None
    card.close()
    assert not file.exists()


def test_H2_the_timer_keeps_the_card(tmp_path):
    clock = [T0]
    card = launch.Card(tmp_path / "book", STORY, None, dir=tmp_path, now=lambda: clock[0]).open().keep(every=0.01)
    file = tmp_path / "runs" / f"{doors.card_name(tmp_path / 'book', STORY)}.json"
    first = json.loads(file.read_text())["seen"]
    clock[0] += CARD_REFRESH
    for _ in range(500):
        if json.loads(file.read_text())["seen"] != first:
            break
        card._stop.wait(0.01)
    assert json.loads(file.read_text())["seen"] != first
    with launch.Card(tmp_path / "book", "another-story", dir=tmp_path) as other:
        assert other.card["limit"] is None
    card.close()
    assert list((tmp_path / "runs").glob("*.json")) == []


def test_H2_a_forged_card_ends_the_run(tmp_path, monkeypatch):
    """Somebody wrote a higher limit into the card's file. The launcher's card is in its memory: the next
    refresh removes the file, the launcher ends, and no agent starts."""
    book = Book(tmp_path, monkeypatch)
    rounds = book.rounds("cloudflare", "tr")
    rounds.round()
    file = book.ledger / "runs" / f"{doors.card_name(book.root, STORY)}.json"
    forged = {**json.loads(file.read_text()), "limit": 900000}
    file.write_text(json.dumps(forged))
    book.clock += CARD_REFRESH
    with pytest.raises(CardError, match="was changed by another process"):
        rounds.round()
    assert not file.exists()
    said = launch.before_agents(book.root, STORY, "cloudflare", ["tr"], card=rounds.card)
    assert said.startswith("stopped: the run card") and said == rounds.card.fault
    # also with an agent as the source: the launcher's run is over
    assert launch.before_agents(book.root, STORY, "claude", ["tr"], card=rounds.card) == said
    with pytest.raises(CardError):
        rounds.card.tick()
    file.write_text(json.dumps(forged))
    rounds.close()
    assert file.exists(), "after a fault the file is another process's, and stays"


def test_H2_the_token_never_reaches_an_agent():
    environ = {"PATH": "/bin", "HOME": "/home/x", cloudflare.TOKEN_VARIABLE: TOKEN}
    assert launch.refusal(environ) == launch.TOKEN_IN_SHELL
    assert launch.refusal({"PATH": "/bin"}) is None and launch.refusal({cloudflare.TOKEN_VARIABLE: ""}) is None
    assert launch.agent_env(environ) == {"PATH": "/bin", "HOME": "/home/x"}
    assert cloudflare.TOKEN_VARIABLE in environ, "the launcher's own environment is not changed"
    assert TOKEN not in launch.TOKEN_IN_SHELL


def test_H2_main_is_refused():
    assert launch.refusal({}, branch="main") == launch.ON_MAIN
    assert launch.refusal({}, branch="translate/a-story") is None
    # the token comes first: it is the graver of the two
    assert launch.refusal({cloudflare.TOKEN_VARIABLE: TOKEN}, branch="main") == launch.TOKEN_IN_SHELL


def test_H2_a_changed_option_is_refused():
    """A session keeps the options it was started with. A different word typed with `--session` would change
    nothing and say nothing, so the launcher ends with a line."""
    held = {"story": STORY, "source": "cloudflare", "languages": ["tr", "de"], "into_stamped": False}
    same = {"source": "cloudflare", "languages": ["tr", "de"], "into_stamped": False}
    assert launch.refusal(ENV, "a-branch", same, held) is None
    assert launch.refusal(ENV, "a-branch", {**same, "languages": "tr de"}, held) is None
    assert launch.refusal(ENV, "a-branch", same, None) is None, "a new session has no manifest yet"
    for name, value in (("source", "claude"), ("languages", ["tr"]), ("languages", ["de", "tr"]),
                        ("into_stamped", True)):
        line = launch.refusal(ENV, "a-branch", {**same, name: value}, held)
        assert line.startswith(f"{name} was typed as {value!r}") and "nothing is started" in line


def test_H2_a_timer_that_cannot_write_the_card_ends_the_run(tmp_path, monkeypatch):
    """Any error of a refresh, not only a card that was changed: a folder that cannot be written among them.
    The card is then dead two minutes later, so the launcher must know: the fault is kept, and `before_agents`
    gives it back."""
    clock = [T0]
    card = launch.Card(tmp_path / "book", STORY, 10500, dir=tmp_path, now=lambda: clock[0]).open()

    def refused(*args, **more):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(launch, "refresh_card", refused)
    card.keep(every=0.01)
    clock[0] += CARD_REFRESH
    for _ in range(500):
        if card.fault:
            break
        card._stop.wait(0.01)
    card._thread.join(timeout=5)
    assert not card._thread.is_alive()
    assert card.fault == ("stopped: the run card cannot be written again (PermissionError: [Errno 13] Permission "
                          "denied). This run ends.")
    assert launch.before_agents(tmp_path / "book", STORY, "claude", ["tr"], card=card) == card.fault
    with pytest.raises(CardError, match="cannot be written again"):
        card.tick()
    card.close()


def test_H2_an_option_the_manifest_does_not_hold_stands_at_its_default():
    """Winslow writes into a manifest only what a session was started with. A session started with no
    `into_stamped` holds no such key, and the flag typed later would change nothing and say nothing."""
    held = {"story": STORY, "source": "cloudflare", "languages": ["tr"]}
    typed = {"source": "cloudflare", "languages": ["tr"], "into_stamped": False}
    assert launch.refusal(ENV, "a-branch", typed, held) is None
    line = launch.refusal(ENV, "a-branch", {**typed, "into_stamped": True}, held)
    assert line == ("into_stamped was typed as True, and the session was started with None: a session keeps what "
                    "it started with, so nothing is started")
    assert launch.refusal(ENV, "a-branch", {"source": "cloudflare"}, {"story": STORY}).startswith("source was typed")


ENV = {cloudflare.ACCOUNT_VARIABLE: "0123456789abcdef0123456789abcdef"}


def test_a_launcher_with_cloudflare_as_its_source_needs_the_account_and_an_agent_needs_none():
    """The launcher reads the day's ledger of the account before it starts an agent. The id is no secret, so
    an agent keeps it; the token is taken out as before."""
    typed = {"source": "cloudflare", "languages": ["tr"]}
    assert launch.refusal({}, "a-branch", typed) == launch.NO_ACCOUNT
    assert launch.refusal({cloudflare.ACCOUNT_VARIABLE: " "}, "a-branch", typed) == launch.NO_ACCOUNT
    assert "CLOUDFLARE_ACCOUNT_ID is not in this shell" in launch.NO_ACCOUNT
    line = launch.refusal({cloudflare.ACCOUNT_VARIABLE: "someoneelse"}, "a-branch", typed)
    assert "is no id of a Cloudflare account" in line and "'someoneelse'" in line
    assert launch.refusal({"CF_ACCOUNT_ID": "f" * 32}, "a-branch", typed) == launch.NO_ACCOUNT
    assert launch.refusal(ENV, "a-branch", typed) is None
    assert launch.refusal({}, "a-branch", {**typed, "source": "claude"}) is None
    # the token is still the graver fault, and is the one the agents do not get
    assert launch.refusal({**ENV, cloudflare.TOKEN_VARIABLE: TOKEN}, "a-branch", typed) == launch.TOKEN_IN_SHELL
    assert launch.agent_env({**ENV, cloudflare.TOKEN_VARIABLE: TOKEN}) == ENV
