"""The draft's rows of the parity checklist (the D tests of the B, L and W rows): a run of lisan.draft over a
unit made in code, with a ledger in a temporary folder, a stand-in `send` and the token "test"."""

import contextvars
import dataclasses
import inspect
import json
import os
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest
import requests

from conftest import REAL_REQUEST
from helpers import DAY, GEMMA, T0, Cutter, Pages, Reply, card, failing, good, http_date, ledger_of, no_send
from helpers import not_authorized, open_budget, with_figure
from lisan import budget, cloudflare, draft, record
from lisan.__main__ import main
from lisan.models import resolve

ONE = {"01-a": "The army took [Metz](@metz) at dawn.\n"}
TWO = {"01-a": "The army took [Metz](@metz) at dawn.\n", "02-b": "The army left [Toul](@toul) at dusk.\n"}
THREE = {"01-a": "The army took [Metz](@metz) at dawn.\n\n@image a-1\n\nIt left [Toul](@toul) at dusk.\n\n"
                 "The king was in Paris.\n"}
LONG = {"01-a": "The army took [Metz](@metz) at dawn. Then the army rested for a day by the river.\n"}
PLAIN = {"01-a": "The army marched to the river. It crossed at dawn.\n"}
GOOD, BARE = "O exército tomou [Metz](@metz) ao amanhecer.", "O exército tomou Metz ao amanhecer."
MARCHED = "O exército marchou até o rio. Cruzou ao amanhecer."
WHOLE = ("O exército tomou Metz ao amanhecer.\n\n@image a-1\n\nSaiu de [Toul](@toul) ao anoitecer.\n\n"
         "O [rei](@king) estava em Paris.")
GONE = int(subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True,
                          text=True).stdout)


def drafting(tmp_path, pages, answers=(), *, used=0, respond=None, model=GEMMA, lang="pt", session=None,
             now=lambda: T0, workers=3, figure_send=None, token="test", **unit_options):
    """One run of the draft. An answer is a text, a Reply, an error to raise, or None for an HTTP 400."""
    ledger, answers = tmp_path / "ledger", list(answers)
    unit = Pages(tmp_path / "book", pages, **unit_options)
    bodies, told, logged, turn = [], [], [], threading.Lock()

    def send(url, **kwargs):
        assert "/ai/run/" in url and kwargs["headers"] == {"Authorization": f"Bearer {token}"}
        with turn:
            bodies.append(kwargs["json"])
            at = len(bodies)
        answer = respond(kwargs["json"], at) if respond else answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        if answer is None:
            return failing(400, 5000)
        return answer if isinstance(answer, Reply) else good(26, answer=answer)

    opened = open_budget(ledger, send=figure_send or with_figure(used), session=session, now=now, warn=told.append,
                         token=token)
    outcome = draft.run(unit, lang, model, opened, send, blocks=Cutter(), token=token, log=logged.append,
                        workers=workers)

    def text(id="01-a"):
        file = unit.folder / "pages" / id / "text" / f"{lang}.md"
        return file.read_text() if file.exists() else None

    def line(id="01-a"):
        return record.drafts(unit.folder, lang).get(id)

    # The stand-in bills 26 neurons for every call, which is more than the hold of a short text: the guard says so
    # each time (row B30), and those lines are kept apart from what a test asks about.
    over = [said for said in told if said.startswith("warning: a call of")]
    told = [said for said in told if said not in over]
    return SimpleNamespace(outcome=outcome, bodies=bodies, told=told, logged=logged, text=text, line=line, unit=unit,
                           budget=opened, lines=lambda: record.lines(unit.folder, lang),
                           ledger=ledger_of(ledger) if list(ledger.glob("*.json")) else None)


def test_B32_with_room_the_text_is_written(tmp_path):
    ran = drafting(tmp_path, PLAIN, [MARCHED], used=9000)
    assert ran.outcome == draft.Outcome(written=["01-a"])
    assert ran.text() == f"{MARCHED}\n"
    assert len(ran.bodies) == 1
    assert (ran.ledger["spent"], ran.ledger["outside"], ran.ledger["holds"]) == (26, 9000, {})
    assert ran.logged == ["01-a pt: written"] and ran.told == []


def test_B9_a_raised_limit_is_said_in_each_run_of_the_draft(tmp_path):
    session = card(tmp_path / "ledger", 32000)
    ran = drafting(tmp_path, PLAIN, [MARCHED], used=31566, session=session)
    assert ran.told == ["limit raised to 32,000 for this run: up to 22,000 neurons above the free allowance are paid "
                        "for, about $0.24"]
    assert ran.text() == f"{MARCHED}\n" and ran.ledger["spent"] == 26
    # the same day with no card: the limit is the free allowance, and nothing is sent
    again = drafting(tmp_path / "other", PLAIN, [], used=31566)
    assert again.bodies == [] and "31,566 of 10,000 used, no text was started" in again.outcome.stopped


def test_B10_no_model_without_rates(tmp_path):
    ran = drafting(tmp_path, PLAIN, [], model=resolve("eurollm"), figure_send=no_send)
    assert "eurollm has no rates" in ran.outcome.stopped
    assert ran.bodies == [] and ran.text() is None and ran.ledger is None


def test_B21_no_text_starts_that_does_not_fit(tmp_path):
    ran = drafting(tmp_path, PLAIN, [], used=9995)
    assert "the next text can cost up to" in ran.outcome.stopped
    assert ran.told == [ran.outcome.stopped]
    assert ran.bodies == [] and ran.text() is None and ran.ledger["spent"] == 0
    # the whole text must fit, not its first call: three calls of 14 into 30
    cut = dataclasses.replace(GEMMA, chunk=20)
    pages = {"01-a": "The army took Metz. It left Toul at dusk. The king was in Paris.\n"}
    work = draft._Work(Pages(tmp_path / "x", pages), "pt", cut, Cutter.cut)
    assert len(draft.plan_of(Cutter.cut(pages["01-a"]), work)) == 3
    tight = drafting(tmp_path / "tight", pages, [], used=9970, model=cut)
    assert tight.bodies == [] and "the next text can cost up to" in tight.outcome.stopped


def test_B31_the_run_does_not_start_when_the_day_is_used_up(tmp_path):
    ran = drafting(tmp_path, PLAIN, [], used=10000)
    assert ran.outcome.stopped == ("stopped: today's neuron budget is used up: 10,000 of 10,000 used, no text was "
                                   "started. Nothing else takes over. Texts already written are kept.")
    assert ran.bodies == [] and ran.text() is None
    blind = drafting(tmp_path / "blind", PLAIN, [], figure_send=lambda url, **kw: not_authorized())
    assert "cannot be read (not authorized for that account)" in blind.outcome.stopped
    assert blind.bodies == [] and blind.ledger is None


def test_B33_a_failed_call_writes_no_text(tmp_path):
    ran = drafting(tmp_path, PLAIN, [requests.ConnectionError("socket hang up")])
    assert list(ran.outcome.failed) == ["01-a"] and ran.outcome.stopped is None
    assert len(ran.bodies) == 1 and ran.text() is None
    # it left, so it counts at its ceiling
    assert ran.ledger["spent"] > 0 and ran.ledger["holds"] == {}
    assert ran.lines() == [{"text": "01-a", "failed": ran.outcome.failed["01-a"], "run": None}]
    assert "socket hang up" in ran.outcome.failed["01-a"]


def test_B6_the_figure_is_read_again_after_five_minutes(tmp_path):
    chats, figures = [], []

    def figure_send(url, **kwargs):
        figures.append(url)
        return with_figure(0)(url, **kwargs)

    def respond(body, at):
        chats.append(at)
        return MARCHED

    ran = drafting(tmp_path, {"01-a": PLAIN["01-a"], "02-b": PLAIN["01-a"]}, respond=respond, workers=1,
                   now=lambda: T0 + len(chats) * 6 * 60, figure_send=figure_send)
    assert ran.outcome.written == ["01-a", "02-b"]
    assert len(figures) == 2


def test_B24_a_clock_stops_the_run(tmp_path):
    late = good(26, {"date": http_date(T0)}, MARCHED)
    ran = drafting(tmp_path, {"01-a": PLAIN["01-a"], "02-b": PLAIN["01-a"]}, [late, late], now=lambda: T0 + DAY,
                   workers=1)
    assert "the days differ" in ran.outcome.stopped
    assert len(ran.bodies) == 1 and ran.text() is None and ran.text("02-b") is None
    assert json.loads((tmp_path / "ledger" / "2026-12-24.json").read_text())["spent"] == 26


def test_B34_the_plan_sends_nothing(tmp_path):
    unit = Pages(tmp_path / "book", PLAIN)

    def plan(dir, used=None, model=GEMMA, send=None):
        opened = open_budget(tmp_path / dir, send=send or with_figure(used))
        return draft.plan(unit, "pt", model, opened, blocks=Cutter()), opened

    full, _ = plan("full", 10000)
    assert full.lines[0].startswith("a-story pt with gemma-4 (@cf/google/gemma-4-26b-a4b-it): 1 of 1 texts to draft, "
                                    "1 calls, at most ")
    assert full.lines[1] == ("Today: 10,000 of 10,000 used, nothing left. It does NOT fit: the run would stop after "
                             "0 of 1 texts.")
    room, opened = plan("room", 2000)
    assert room.lines[1] == "Today: 2,000 of 10,000 used, 8,000 left. It fits."
    assert (room.todo, room.calls, room.fit) == (1, 1, 1) and 13 < room.most < 20
    assert opened.state()["holds"] == {} and opened.state()["spent"] == 0
    blind, _ = plan("blind", send=lambda url, **kw: not_authorized())
    assert blind.lines[1].startswith("What is left today is not known: Cloudflare's usage figure")
    assert "Account Analytics: Read" in blind.lines[1]
    unpriced, _ = plan("unpriced", 0, resolve("eurollm"))
    assert "no rates in lisan/models.py" in unpriced.lines[0]
    assert not (unit.folder / "pages" / "01-a" / "text" / "pt.md").exists()
    assert not record.file_of(unit.folder, "pt").exists()
    # a text that stands is left out, as a run would keep it
    (unit.folder / "pages" / "01-a" / "text" / "pt.md").write_text("x\n")
    assert plan("kept", 0)[0].lines[0].endswith("0 of 1 texts to draft, 0 calls, at most 0 neurons")


def test_B34_the_plan_as_a_command(tmp_path):
    unit = Pages(tmp_path / "book", PLAIN)
    lines = []
    opened = open_budget(tmp_path / "ledger", send=with_figure(2000))
    assert main(["plan", "--root", str(unit.root), "--story", "a-story", "--langs", "tr"], budget=opened,
                blocks=Cutter(), out=lines.append) == 0
    # the plain unit is named: a book's own unit puts more into each call
    assert lines[0].startswith("plan: counted with the plain unit of a story") and "--unit module:Class" in lines[0]
    assert lines[1].startswith("a-story tr with gemma-4") and lines[2].endswith("It fits.")
    assert len(lines) == 3
    # a language no model is routed for is refused, and nothing falls back
    assert main(["plan", "--root", str(unit.root), "--story", "a-story", "--langs", "de"], budget=opened,
                blocks=Cutter(), out=lines.append) == 1


def test_L1_no_call_for_it(tmp_path):
    ran = drafting(tmp_path, ONE, ["O [exército](@army) tomou [Metz](@metz) ao amanhecer."])
    assert ran.text() == f"{GOOD}\n"
    assert len(ran.bodies) == 1
    assert ran.line()["repairs"] == ["block 1: removed invented link [exército](@army)"]
    assert ran.line()["faults"] == [] and ran.outcome.faulty == []


def test_L17_the_better_answer_is_written(tmp_path):
    ran = drafting(tmp_path, ONE, [BARE, GOOD])
    assert ran.text() == f"{GOOD}\n"
    assert len(ran.bodies) == 2
    assert "Your last answer" not in ran.bodies[0]["messages"][0]["content"]
    assert "Your last answer broke a rule of the links." in ran.bodies[1]["messages"][0]["content"]
    assert "[Metz](@metz)." in ran.bodies[1]["messages"][0]["content"]
    line = ran.line()
    assert (line["retries"], line["faults"], line["notes"]) == (1, [], ["block 1: answer of the retry kept"])
    assert ran.ledger["spent"] == 52 and ran.outcome.faulty == []


def test_L20_a_retry_takes_its_own_hold(tmp_path):
    seen = []

    def respond(body, at):
        ledger = ledger_of(tmp_path / "ledger")
        seen.append((ledger["spent"], [hold["n"] for hold in ledger["holds"].values()]))
        return BARE if at == 1 else GOOD

    ran = drafting(tmp_path, ONE, respond=respond)
    first, retry = seen
    # the first call was settled at its true cost before the retry took a hold of its own, for its own request
    assert first == (0, [budget.ceiling(GEMMA, ran.bodies[0])])
    assert retry == (26, [budget.ceiling(GEMMA, ran.bodies[1])])
    assert retry[1] != first[1]
    assert (ran.ledger["spent"], ran.ledger["holds"]) == (52, {})


def test_L21_a_refused_retry_keeps_the_text(tmp_path):
    # the first call fits in the 20 neurons left and costs 26, so nothing is left for the retry
    ran = drafting(tmp_path, ONE, [BARE, GOOD], used=9980)
    assert ran.outcome.stopped.startswith("stopped: today's neuron budget is used up: 10,006 of 10,000 used, and the "
                                          "next call can cost up to ")
    assert ran.told == [ran.outcome.stopped]
    assert len(ran.bodies) == 1
    assert ran.text() == f"{BARE}\n" and ran.outcome.written == ["01-a"] and ran.outcome.faulty == ["01-a"]
    line = ran.line()
    assert (line["faults"], line["notes"], line["retries"]) == (["block 1: link dropped: @metz"],
                                                               ["block 1: retry not made: budget"], 0)


def test_L21_the_quota_error_on_a_retry_keeps_the_text_too(tmp_path):
    ran = drafting(tmp_path, ONE, [BARE, failing(429, 3036, "used up")])
    assert ran.outcome.stopped == ("stopped: Cloudflare's free allowance for today is used up (3036: used up). "
                                   "Nothing else takes over. Texts already written are kept.")
    assert ran.text() == f"{BARE}\n"
    assert (ran.line()["notes"], ran.line()["retries"]) == (["block 1: retry not made: budget"], 1)
    # on a first answer there is no text to keep, and the run stops as well
    first = drafting(tmp_path / "first", TWO, [failing(429, 3036, "used up")], workers=1)
    assert "3036" in first.outcome.stopped and len(first.bodies) == 1
    assert first.text() is None and first.text("02-b") is None and first.lines() == []


def test_L22_no_retry_after_a_refusal(tmp_path):
    both = "O exército tomou Metz ao amanhecer.\n\n@image a-1\n\nSaiu de Toul ao anoitecer.\n\nO rei estava em Paris."
    # the text's one call fits in what is left and costs 26, so nothing is left for a retry
    ran = drafting(tmp_path, THREE, [both], used=9960)
    assert ran.outcome.stopped and len(ran.bodies) == 1
    assert ran.line()["faults"] == ["block 1: link dropped: @metz", "block 3: link dropped: @toul"]
    assert ran.line()["notes"] == ["block 1: retry not made: budget"]


def test_L23_no_retry_for_pieces(tmp_path):
    ran = drafting(tmp_path, LONG, [BARE, "Depois o exército descansou um dia junto ao rio."],
                   model=dataclasses.replace(GEMMA, chunk=40))
    assert len(ran.bodies) == 2
    assert ran.text() == f"{BARE} Depois o exército descansou um dia junto ao rio.\n"
    assert (ran.line()["retries"], ran.line()["faults"]) == (0, ["block 1: link dropped: @metz"])
    assert ran.outcome.faulty == ["01-a"]


def test_L24_a_sent_retry_is_counted(tmp_path):
    ran = drafting(tmp_path, ONE, [BARE, None])
    assert len(ran.bodies) == 2
    assert ran.text() == f"{BARE}\n"
    assert ran.line()["retries"] == 1
    assert ran.line()["notes"][0].startswith("block 1: retry not made: ")
    assert ran.outcome.stopped is None and ran.outcome.failed == {}


def test_L25_retries_come_last(tmp_path):
    answers = [BARE, "Saiu de Toul ao anoitecer.", "O rei estava em Paris.", GOOD,
               "Saiu de [Toul](@toul) ao anoitecer."]
    pages = {"01-a": THREE["01-a"].replace("@image a-1\n\n", "")}
    ran = drafting(tmp_path, pages, answers, model=dataclasses.replace(GEMMA, chunk=45))
    noted = ["Your last answer" in body["messages"][0]["content"] for body in ran.bodies]
    assert noted == [False, False, False, True, True]
    assert ran.text() == f"{GOOD}\n\nSaiu de [Toul](@toul) ao anoitecer.\n\nO rei estava em Paris.\n"
    assert ran.line()["retries"] == 2


def test_L26_a_text_sent_whole(tmp_path):
    ran = drafting(tmp_path, THREE, [WHOLE, GOOD])
    assert len(ran.bodies) == 2
    assert "Toul" in ran.bodies[0]["messages"][1]["content"]
    # the retry sends the one block alone
    assert "Toul" not in ran.bodies[1]["messages"][1]["content"]
    assert ran.text() == f"{GOOD}\n\n@image a-1\n\nSaiu de [Toul](@toul) ao anoitecer.\n\nO rei estava em Paris.\n"
    line = ran.line()
    assert line["repairs"] == ["block 4: removed invented link [rei](@king)"]
    assert (line["notes"], line["faults"]) == (["block 1: answer of the retry kept"], [])


def test_L27_not_block_for_block_is_a_note(tmp_path):
    answers = ["Tudo num só bloco.", GOOD, "Saiu de [Toul](@toul) ao anoitecer.", "O rei estava em Paris."]
    ran = drafting(tmp_path, THREE, answers)
    assert len(ran.bodies) == 4
    assert ran.line()["faults"] == []
    assert ran.line()["notes"] == ["the text came back as 1 blocks for 4: each block was sent again alone"]
    assert ran.text() == f"{GOOD}\n\n@image a-1\n\nSaiu de [Toul](@toul) ao anoitecer.\n\nO rei estava em Paris.\n"
    # an image line that came back changed is not block for block either
    moved = drafting(tmp_path / "moved", THREE, [WHOLE.replace("@image a-1", "@image a-2"), GOOD,
                                                  "Saiu de [Toul](@toul) ao anoitecer.", "O rei estava em Paris."])
    assert "@image a-1" in moved.text() and len(moved.bodies) == 4


def test_L28_a_fault_left_is_written(tmp_path):
    ran = drafting(tmp_path, ONE, [BARE, BARE])
    assert ran.text() == f"{BARE}\n" and len(ran.bodies) == 2
    assert ran.line()["faults"] == ["block 1: link dropped: @metz"]
    assert (ran.outcome.written, ran.outcome.faulty, ran.outcome.stopped) == (["01-a"], ["01-a"], None)
    assert ran.logged == ["01-a pt: written, 1 faults"]


def test_L29_a_text_on_its_way_ends(tmp_path):
    # Text b is refused its retry while text a still waits for its first answer. Both first calls fit in the 35
    # neurons left; after the 26 of b's call no retry fits beside the hold of a.
    release, on_its_way = threading.Event(), threading.Event()

    def respond(body, at):
        if "Metz" in body["messages"][1]["content"]:
            on_its_way.set()
            assert release.wait(10)
            return BARE
        assert on_its_way.wait(10)
        threading.Timer(0.15, release.set).start()
        return "O exército saiu de Toul ao anoitecer."

    ran = drafting(tmp_path, TWO, respond=respond, used=9965, workers=2)
    assert ran.outcome.stopped.startswith("stopped: today's neuron budget is used up")
    assert len(ran.told) == 1
    assert ran.text("02-b") == "O exército saiu de Toul ao anoitecer.\n"
    assert ran.text("01-a") == f"{BARE}\n"
    assert ran.line("01-a")["notes"] == ["block 1: retry not made: budget"]
    assert sorted(ran.outcome.written) == ["01-a", "02-b"]


def test_L29_no_new_text_starts_after_a_stop(tmp_path):
    pages = {f"0{n}-p": ONE["01-a"] for n in range(1, 6)}
    ran = drafting(tmp_path, pages, [BARE], used=9980, workers=1)
    assert ran.outcome.written == ["01-p"] and len(ran.bodies) == 1
    assert [ran.text(id) for id in ("02-p", "05-p")] == [None, None]


def test_L33_the_record_holds_the_notes(tmp_path):
    english = "The army took [Metz](@metz) at dawn. It rested.\n\nIt left [Toul](@toul) at dusk.\n"
    answers = ["O [exército](@army) tomou Metz ao amanhecer.\n\nSaiu de [Toul](@toul) ao anoitecer.",
               "O exército tomou Metz."]
    ran = drafting(tmp_path, {"01-a": english}, answers)
    file = ran.unit.folder / "pages" / "01-a" / "text" / "pt.md"
    assert record.file_of(ran.unit.folder, "pt") == ran.unit.folder / "i18n" / "machine" / "pt.yaml"
    assert record.file_of(ran.unit.folder, "pt").read_text().startswith('- {"text": "01-a", "model": ')
    assert ran.lines() == [{
        "text": "01-a", "model": "@cf/google/gemma-4-26b-a4b-it", "day": "2026-12-24",
        "english": Cutter.stamps(english), "sha": record.sha(file.read_bytes()),
        "faults": ["block 1: sentences lost: the English has 2, the translation 1: "
                   '"O exército tomou Metz ao amanhecer.…"',
                   "block 1: link dropped: @metz"],
        "notes": [], "repairs": ["block 1: removed invented link [exército](@army)"], "retries": 1}]


def test_5_4_the_line_goes_into_the_record_before_the_file(tmp_path, monkeypatch):
    link = os.link

    def dies(source, target):
        if str(target).endswith("pt.md"):
            raise OSError("the process died here")
        link(source, target)

    monkeypatch.setattr(draft.os, "link", dies)
    ran = drafting(tmp_path, ONE, [GOOD])
    # a line with no file: the text is still missing, and no text ever stands without its line
    assert ran.text() is None and ran.line()["text"] == "01-a"
    assert [file.name for file in (ran.unit.folder / "pages" / "01-a" / "text").iterdir()] == ["en.md"]
    monkeypatch.undo()
    # the undo took the made-up account of every test away too
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "0123456789abcdef0123456789abcdef")
    # a new run of the launcher: a text whose try failed is sent again by no other
    again = drafting(tmp_path, ONE, [BARE, BARE], session=card(tmp_path / "ledger", None))
    assert again.text() == f"{BARE}\n"
    # the last line counts
    assert again.line()["sha"] == record.sha(f"{BARE}\n".encode())


def test_5_4_a_text_that_stands_is_never_written_over(tmp_path):
    ran = drafting(tmp_path, ONE, [GOOD])
    assert ran.text() == f"{GOOD}\n"
    # W3 for the draft: a second run sends no call for a text that stands
    again = drafting(tmp_path, ONE, [])
    assert again.bodies == [] and again.outcome == draft.Outcome() and again.ledger["spent"] == 26


def test_W8_an_english_changed_after_a_draft(tmp_path):
    drafting(tmp_path, ONE, [GOOD])
    source = tmp_path / "book" / "content" / "a-story" / "pages" / "01-a" / "text" / "en.md"
    source.write_text("The army took [Metz](@metz) at noon.\n")
    # nobody touched the draft: it is drafted again, and the old text is replaced
    noon = "O exército tomou [Metz](@metz) ao meio-dia."
    ran = drafting(tmp_path, ONE | {"01-a": source.read_text()}, [noon])
    assert ran.text() == f"{noon}\n" and ran.outcome.written == ["01-a"] and len(ran.bodies) == 1
    assert len(ran.lines()) == 2 and ran.line()["sha"] == record.sha(f"{noon}\n".encode())
    assert ran.line()["english"] == Cutter.stamps(source.read_text())
    # a rewrapped English keeps its stamp: nothing is drafted again
    same = drafting(tmp_path, {"01-a": "The army took [Metz](@metz)\nat noon.\n"}, [])
    assert same.bodies == [] and same.outcome == draft.Outcome()

    # somebody edited the draft, then the English changed: it is kept and named, and no call is made
    target = source.with_name("pt.md")
    target.write_text("O exército tomou [Metz](@metz) ao meio-dia, dizem.\n")
    kept = drafting(tmp_path, {"01-a": "The army took [Metz](@metz) at dusk.\n"}, [])
    assert kept.bodies == [] and kept.outcome.kept == ["01-a"] and kept.outcome.written == []
    assert kept.text() == "O exército tomou [Metz](@metz) ao meio-dia, dizem.\n"
    again, edited = record.changed(kept.unit.texts(), "pt", Cutter.stamps)
    assert (again, [text.id for text in edited]) == ([], ["01-a"])


def test_W19_a_redraft_deletes_nothing(tmp_path):
    drafting(tmp_path, ONE, [GOOD])
    changed = {"01-a": "The army took [Metz](@metz) at noon.\n"}
    target = tmp_path / "book" / "content" / "a-story" / "pages" / "01-a" / "text" / "pt.md"
    # a call that fails
    failed = drafting(tmp_path, changed, [requests.ConnectionError("socket hang up")])
    assert list(failed.outcome.failed) == ["01-a"] and target.read_text() == f"{GOOD}\n"
    # a stop of the budget on the first answer, then on the day itself: each in a new run of the launcher,
    # since the text that failed is sent again by no other
    (tmp_path / "ledger" / "2026-12-24.json").unlink()
    stopped = drafting(tmp_path, changed, [], used=9995, session=card(tmp_path / "ledger", None))
    assert "the next text can cost up to" in stopped.outcome.stopped and target.read_text() == f"{GOOD}\n"
    (tmp_path / "ledger" / "2026-12-24.json").unlink()
    full = drafting(tmp_path, changed, [], used=10000, session=card(tmp_path / "ledger", None))
    assert "no text was started" in full.outcome.stopped and target.read_text() == f"{GOOD}\n"
    assert sorted(file.name for file in target.parent.iterdir()) == ["en.md", "pt.md"]
    # the line of the standing draft is still the one that counts for it
    assert full.line()["sha"] == record.sha(f"{GOOD}\n".encode())


def test_W19_a_draft_edited_while_its_redraft_was_on_its_way_is_kept(tmp_path):
    drafting(tmp_path, ONE, [GOOD])
    target = tmp_path / "book" / "content" / "a-story" / "pages" / "01-a" / "text" / "pt.md"

    def respond(body, at):
        target.write_text("Edited by hand.\n")
        return "O exército tomou [Metz](@metz) ao meio-dia."

    ran = drafting(tmp_path, {"01-a": "The army took [Metz](@metz) at noon.\n"}, respond=respond)
    assert target.read_text() == "Edited by hand.\n"
    assert ran.outcome.kept == ["01-a"] and len(ran.lines()) == 1


def test_W22_a_failed_text_waits_for_a_new_run(tmp_path):
    lost = requests.ConnectionError("socket hang up")
    first = budget.write_card("run", None, dir=tmp_path / "ledger", now=lambda: T0)
    ran = drafting(tmp_path, TWO, [lost, "O exército saiu de [Toul](@toul) ao anoitecer."], session="run", workers=1)
    # the run goes on with the next text
    assert list(ran.outcome.failed) == ["01-a"] and ran.outcome.written == ["02-b"]
    assert ran.lines()[0] == {"text": "01-a", "failed": ran.outcome.failed["01-a"], "run": first["run"]}
    spent = ran.ledger["spent"]
    # the launcher runs a failed task again, up to three times: no call is sent for the text while the card lives
    for _ in range(3):
        again = drafting(tmp_path, TWO, [], session="run")
        assert again.bodies == [] and again.outcome == draft.Outcome() and again.ledger["spent"] == spent
    assert record.failed(again.unit.folder, "pt", first["run"]) == {"01-a": ran.outcome.failed["01-a"]}
    # with no living card nobody knows that this is another run: the text is not sent, which is the safe side
    budget.remove_card("run", dir=tmp_path / "ledger")
    for session in (None, "run"):
        blind = drafting(tmp_path, TWO, [], session=session)
        assert blind.bodies == [] and blind.outcome == draft.Outcome() and blind.ledger["spent"] == spent
    assert record.failed(again.unit.folder, "pt", None) == {"01-a": ran.outcome.failed["01-a"]}
    # a new run of the launcher has a new card, and tries it again, with the reason said
    budget.write_card("run", None, dir=tmp_path / "ledger", now=lambda: T0)
    new = drafting(tmp_path, TWO, [GOOD], session="run")
    assert new.outcome.written == ["01-a"] and new.text() == f"{GOOD}\n"
    assert new.told == ["1 texts of pt that failed in an earlier run are sent again: this is a new run of the "
                        "launcher"]
    living = budget.living_card("run", dir=tmp_path / "ledger", now=lambda: T0)
    assert record.failed(new.unit.folder, "pt", living["run"]) == {}


def test_W26_a_second_session(tmp_path):
    unit = Pages(tmp_path / "book", ONE)
    lock = draft.lock_of(unit)
    assert lock == tmp_path / "book" / ".cache" / "lisan" / "locks" / "a-story.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text(str(os.getpid()))
    ran = drafting(tmp_path, ONE, [], figure_send=no_send)
    assert ran.outcome.stopped == (f"stopped: another run is drafting a-story, process {os.getpid()} by its lock "
                                   f"{lock}. This one makes no call.")
    assert ran.told == [ran.outcome.stopped]
    assert ran.bodies == [] and ran.text() is None and ran.ledger is None
    # the lock is the other run's: it stays
    assert lock.read_text() == str(os.getpid())


def test_W26_a_lock_whose_process_is_gone_is_taken_over(tmp_path):
    unit = Pages(tmp_path / "book", ONE)
    lock = draft.lock_of(unit)
    lock.parent.mkdir(parents=True)
    lock.write_text(str(GONE))
    held = []

    def respond(body, at):
        held.append(lock.read_text())
        return GOOD

    ran = drafting(tmp_path, ONE, respond=respond)
    assert held == [str(os.getpid())] and ran.text() == f"{GOOD}\n"
    # it is given back when the run ends, however it ends, and nothing else is left in the folder
    assert list(lock.parent.iterdir()) == []
    stopped = drafting(tmp_path / "stopped", ONE, [], used=10000)
    assert stopped.outcome.stopped and list(draft.lock_of(stopped.unit).parent.iterdir()) == []


def test_W26_of_two_runs_at_once_one_makes_no_call(tmp_path):
    unit, release, outcomes, chats = Pages(tmp_path / "book", ONE), threading.Event(), [], []

    def send(url, **kwargs):
        chats.append(url)
        assert release.wait(10)
        return good(26, answer=GOOD)

    def one():
        opened = open_budget(tmp_path / "ledger", send=with_figure(0))
        outcomes.append(draft.run(unit, "pt", GEMMA, opened, send, blocks=Cutter(), token="test"))

    threads = [threading.Thread(target=one) for _ in range(2)]
    for thread in threads:
        thread.start()
    threading.Timer(0.3, release.set).start()
    for thread in threads:
        thread.join()
    assert len(chats) == 1
    assert sorted(bool(outcome.stopped) for outcome in outcomes) == [False, True]


def test_5_4_each_thread_has_the_context_of_the_run(tmp_path):
    scope = contextvars.ContextVar("scope", default="lost")
    seen = []

    def respond(body, at):
        seen.append((scope.get(), threading.current_thread() is threading.main_thread()))
        return MARCHED

    scope.set("the task's log scope")
    drafting(tmp_path, {"01-a": PLAIN["01-a"], "02-b": PLAIN["01-a"]}, respond=respond)
    assert seen == [("the task's log scope", False)] * 2


def test_the_prompt_holds_the_rules_the_names_and_the_text(tmp_path):
    ran = drafting(tmp_path, ONE, [GOOD], rules="Write short sentences.", names=[("Metz", "Mets"), ("Toul", "Tul")])
    system, user = (message["content"] for message in ran.bodies[0]["messages"])
    assert user == "<page>\nThe army took [Metz](@metz) at dawn.\n</page>"
    assert system.startswith("You translate a text of a book from English into Brazilian Portuguese.\n\n")
    assert "<reference>\nRules for writing Brazilian Portuguese. Follow them. Never translate them and never repeat " \
           "them.\n\nWrite short sentences.\n</reference>" in system
    # the names that stand in this text, and no other
    assert system.endswith("such as forest, river or army.\nMetz = Mets\n</names>")
    assert ran.bodies[0]["max_tokens"] == 512 and ran.bodies[0]["temperature"] == 0.2
    bare = drafting(tmp_path / "bare", ONE, [GOOD])
    assert "<reference>" not in bare.bodies[0]["messages"][0]["content"]
    assert "<names>" not in bare.bodies[0]["messages"][0]["content"]


def test_W25_a_held_text_is_not_drafted(tmp_path):
    class Held(Pages):
        def held(self, lang):
            return {text: "its term is unsourced" for text in self.texts() if text.id == "01-a"}

    unit = Held(tmp_path / "book", TWO)
    opened = open_budget(tmp_path / "ledger", send=with_figure(0))
    sent = []

    def send(url, **kwargs):
        sent.append(kwargs["json"]["messages"][1]["content"])
        return good(26, answer="O exército saiu de [Toul](@toul) ao anoitecer.")

    outcome = draft.run(unit, "pt", GEMMA, opened, send, blocks=Cutter(), token="test")
    assert outcome.written == ["02-b"] and len(sent) == 1 and "Toul" in sent[0]


def test_W9_the_token_is_in_no_ledger_record_log_or_error(tmp_path):
    secret = "s3cret-token-of-the-test"
    answers = [BARE, requests.ConnectionError("socket hang up"), failing(401, 10000, "auth")]
    pages = {"01-a": ONE["01-a"], "02-b": TWO["02-b"], "03-c": PLAIN["01-a"]}
    session = card(tmp_path / "ledger", 20000)
    ran = drafting(tmp_path, pages, answers, token=secret, session=session, workers=1, used=9990)
    stopped = drafting(tmp_path / "stopped", ONE, [], token=secret, used=10000)
    blind = drafting(tmp_path / "blind", ONE, [], token=secret, figure_send=lambda url, **kw: not_authorized())
    said = [repr(run.outcome) + repr(run.told) + repr(run.logged) for run in (ran, stopped, blind)]
    assert ran.outcome.failed and stopped.outcome.stopped and blind.outcome.stopped
    files = [file for file in tmp_path.rglob("*") if file.is_file()]
    assert len(files) > 8
    for held in [*said, *(file.read_text() for file in files)]:
        assert secret not in held


def test_B34_the_plan_of_the_books_own_unit(tmp_path):
    """A book's unit adds its rules and name forms to every call, so its plan is higher than the plain one."""
    unit = Pages(tmp_path / "book", PLAIN)
    (unit.root / "book_units.py").write_text(
        "from lisan.pages import StoryPages\n\n\n"
        "class Story(StoryPages):\n"
        "    what = 'a page of a history book for school students'\n\n"
        "    def rules(self, lang):\n"
        "        return 'Write short sentences. ' * 40\n")
    (unit.folder / "story.yaml").write_text("id: a-story\n")

    def plan(*more):
        lines = []
        opened = open_budget(tmp_path / "ledger", send=with_figure(2000))
        code = main(["plan", "--root", str(unit.root), "--story", "a-story", "--langs", "tr", *more], budget=opened,
                    blocks=Cutter(), out=lines.append)
        return code, lines

    plain, own = plan()[1], plan("--unit", "book_units:Story")[1]
    assert len(own) == 2 and not own[0].startswith("plan:")
    most = [float(line.split("at most ")[1].split(" ")[0]) for line in (plain[1], own[0])]
    assert most[1] > most[0]
    assert plan("--unit", "book_units:Nothing")[0] == 1 and plan("--unit", "book_units")[0] == 1


def test_B21_with_three_workers_no_text_starts_that_does_not_fit(tmp_path):
    """Three texts of three calls each and room for two. The ledger shows the one call a text has on its way, not
    the two it still owes: counted so, all three start and none ends."""
    small = dataclasses.replace(GEMMA, chunk=20)
    page = "The army took Metz. It left Toul at dusk. The king was in Paris.\n"
    pages = {"01-a": page, "02-b": page, "03-c": page}
    work = draft._Work(Pages(tmp_path / "x", pages), "pt", small, Cutter.cut)
    most = draft.most_of(draft.plan_of(Cutter.cut(page), work), small)

    def respond(body, at):
        # every call is billed at its ceiling, which is how a day ends
        return good(budget.ceiling(small, body), answer="O exército tomou Metz.")

    session = card(tmp_path / "ledger", 20000)
    ran = drafting(tmp_path, pages, respond=respond, model=small, session=session, workers=3,
                   used=int(20000 - 2 * most - 1))
    assert len(ran.outcome.written) == 2 and len(ran.bodies) == 6
    assert "the next text can cost up to" in ran.outcome.stopped and ran.outcome.failed == {}
    assert len(ran.lines()) == 2 and ran.ledger["holds"] == {}
    assert ran.ledger["spent"] == pytest.approx(2 * most, abs=0.01)


def test_5_4_a_text_written_meanwhile_is_kept_and_the_record_does_not_claim_it(tmp_path):
    """Two stories that share a text reach this by themselves: the lock is by unit, so both draft it."""
    target = tmp_path / "book" / "content" / "a-story" / "pages" / "01-a" / "text" / "pt.md"

    def respond(body, at):
        if at == 2:
            target.write_text("Written by a person.\n")
        return BARE

    # the file appears while the retry of the text is on its way: it is found at the write
    ran = drafting(tmp_path, ONE, respond=respond)
    assert target.read_text() == "Written by a person.\n"
    assert ran.outcome == draft.Outcome(kept=["01-a"])
    assert ran.logged == ["01-a pt: kept, a text was written meanwhile"]
    # the record names no model for the text that stands, and no failure with a path in it
    assert ran.line() is None and record.drafts(ran.unit.folder, "pt") == {}
    assert ran.lines()[-1] == {"text": "01-a", "withdrawn": "a text was written meanwhile"}
    assert not any("failed" in line for line in ran.lines())
    assert sorted(file.name for file in target.parent.iterdir()) == ["en.md", "pt.md"]
    again, edited = record.changed(ran.unit.texts(), "pt", Cutter.stamps)
    assert (again, edited) == ([], [])


def test_5_4_a_text_that_appears_before_the_retry_costs_no_retry(tmp_path):
    target = tmp_path / "book" / "content" / "a-story" / "pages" / "01-a" / "text" / "pt.md"

    def respond(body, at):
        target.write_text("Written by a person.\n")
        return BARE

    ran = drafting(tmp_path, ONE, respond=respond)
    # the first answer has a link fault, which would be sent again: the file is looked for first
    assert len(ran.bodies) == 1 and ran.outcome == draft.Outcome(kept=["01-a"])
    assert ran.lines() == [] and target.read_text() == "Written by a person.\n"


@pytest.mark.parametrize("answer", ["<think>the heading</think>", "<think>\nthe heading\n</think>\n", "", "  \n"])
def test_C2_an_answer_that_is_empty_once_cleaned_is_a_failed_text(tmp_path, answer):
    ran = drafting(tmp_path, {"01-a": "## The siege of Metz\n"}, [answer])
    assert list(ran.outcome.failed) == ["01-a"] and ran.outcome.written == []
    assert ran.text() is None and ran.line() is None
    assert "empty" in ran.outcome.failed["01-a"]


def test_C2_an_empty_heading_in_a_text_of_three_blocks_is_a_failed_text(tmp_path):
    pages = {"01-a": "## The siege of Metz\n\nThe army took [Metz](@metz) at dawn.\n\nThe king was in Paris.\n"}
    two = f"{GOOD}\n\nO rei estava em Paris."
    ran = drafting(tmp_path, pages, [two, "<think>the heading</think>"])
    assert list(ran.outcome.failed) == ["01-a"] and ran.text() is None and len(ran.bodies) == 2
    # with its heading, the same text is written
    whole = drafting(tmp_path / "whole", pages, [f"## O cerco de Metz\n\n{two}"])
    assert whole.outcome.written == ["01-a"] and whole.text().startswith("## O cerco de Metz\n\n")


def redrafting(tmp_path, monkeypatch, replace):
    """A redraft whose `os.replace` of the text is the test's own. Returns the run, the target and the events."""
    drafting(tmp_path, ONE, [GOOD])
    target = tmp_path / "book" / "content" / "a-story" / "pages" / "01-a" / "text" / "pt.md"
    events, real_replace, real_add = [], os.replace, record.add

    def replacing(source, to):
        if str(to) != str(target):
            return real_replace(source, to)
        events.append("file")
        return replace(real_replace, source, to)

    def adding(home, lang, line):
        events.append("failed line" if "failed" in line else "line")
        return real_add(home, lang, line)

    monkeypatch.setattr(draft.os, "replace", replacing)
    monkeypatch.setattr(draft.record, "add", adding)
    ran = drafting(tmp_path, {"01-a": "The army took [Metz](@metz) at noon.\n"},
                   ["O exército tomou [Metz](@metz) ao meio-dia."])
    return ran, target, events


NOON = "O exército tomou [Metz](@metz) ao meio-dia.\n"


def test_W19_a_redraft_replaces_the_text_whole_and_then_writes_its_line(tmp_path, monkeypatch):
    seen = []

    def replace(real, source, to):
        # the new text is whole in another file, and the old text stands until this one step
        seen.append((open(source).read(), open(to).read()))
        return real(source, to)

    ran, target, events = redrafting(tmp_path, monkeypatch, replace)
    assert seen == [(NOON, f"{GOOD}\n")]
    # the file first: with the line first, a death in between would pass the old text off as the new draft
    assert events == ["file", "line"]
    assert target.read_text() == NOON and ran.line()["sha"] == record.sha(NOON.encode())
    assert sorted(file.name for file in target.parent.iterdir()) == ["en.md", "pt.md"]


def test_W19_a_redraft_that_dies_at_the_replace_leaves_the_old_text_and_its_line(tmp_path, monkeypatch):
    def replace(real, source, to):
        raise OSError("the disk is full")

    ran, target, events = redrafting(tmp_path, monkeypatch, replace)
    assert target.read_text() == f"{GOOD}\n" and events == ["file", "failed line"]
    assert list(ran.outcome.failed) == ["01-a"]
    assert ran.line()["sha"] == record.sha(f"{GOOD}\n".encode())
    assert sorted(file.name for file in target.parent.iterdir()) == ["en.md", "pt.md"]


def test_W19_a_redraft_that_dies_after_the_replace_is_named_to_the_reviewer(tmp_path, monkeypatch):
    class Killed(BaseException):
        pass

    def killed(source, to):
        real(source, to)
        raise Killed

    ran = drafting(tmp_path, ONE, [GOOD])
    text, real = ran.unit.texts()[0], os.replace
    target = text.target("pt")
    monkeypatch.setattr(draft.os, "replace", killed)
    with pytest.raises(Killed):
        draft._write(text, "pt", NOON, {"text": "01-a", "sha": record.sha(NOON.encode())}, ran.line())
    monkeypatch.undo()
    # the new text stands under the old line: its `sha` no longer fits, so it is not taken for the model's text
    assert target.read_text() == NOON and len(ran.lines()) == 1
    line = record.drafts(ran.unit.folder, "pt")["01-a"]
    assert line["sha"] == record.sha(f"{GOOD}\n".encode()) != record.sha(target.read_bytes())
    source = text.source
    source.write_text("The army took [Metz](@metz) at noon.\n")
    again, edited = record.changed(ran.unit.texts(), "pt", Cutter.stamps)
    assert (again, [text.id for text in edited]) == ([], ["01-a"])


def test_W25_a_held_text_with_a_draft_and_a_changed_english_is_not_drafted_again(tmp_path):
    drafting(tmp_path, ONE, [GOOD])

    class Held(Pages):
        def held(self, lang):
            return {text: "its term is unsourced" for text in self.texts() if text.id == "01-a"}

    unit = Held(tmp_path / "book", {"01-a": "The army took [Metz](@metz) at noon.\n"})
    opened = open_budget(tmp_path / "ledger", send=with_figure(0))
    outcome = draft.run(unit, "pt", GEMMA, opened, no_send, blocks=Cutter(), token="test")
    assert outcome == draft.Outcome()
    assert (unit.folder / "pages" / "01-a" / "text" / "pt.md").read_text() == f"{GOOD}\n"
    # not held, the same text is drafted again
    free = drafting(tmp_path, {"01-a": "The army took [Metz](@metz) at noon.\n"}, [NOON.strip()])
    assert free.outcome.written == ["01-a"]


def test_L24_a_retry_that_met_a_clock_stop_was_sent_and_is_counted(tmp_path):
    answers = [BARE, good(26, {"date": http_date(T0 + 2 * DAY)}, answer=GOOD)]
    ran = drafting(tmp_path, ONE, answers)
    assert len(ran.bodies) == 2 and "clock" in ran.outcome.stopped
    assert ran.text() == f"{BARE}\n" and ran.line()["retries"] == 1
    assert any("the retry was sent" in note for note in ran.line()["notes"]), ran.line()["notes"]
    assert not any("retry not made" in note and "budget" in note for note in ran.line()["notes"])


def test_5_4_files_a_killed_run_left_half_written_are_cleared(tmp_path):
    unit = Pages(tmp_path / "book", ONE)
    folder = unit.folder / "pages" / "01-a" / "text"
    (folder / f".pt.md.{GONE}.abc123.tmp").write_text("half")
    (folder / f".pt.md.{os.getpid()}.abc123.tmp").write_text("of a living process")
    drafting(tmp_path, ONE, [GOOD])
    assert sorted(file.name for file in folder.iterdir()) == [f".pt.md.{os.getpid()}.abc123.tmp", "en.md", "pt.md"]


def test_W9_R2_a_token_that_the_http_layer_quotes_reaches_nothing(tmp_path, monkeypatch):
    """The real `requests.post`, with the adapter closed in its place. A stand-in `send` raises errors that never
    held the header, so it cannot see a library's message that quotes it."""
    secret, sent = "FAKE-TOKEN-0123456789", []

    def closed(self, request, **kwargs):
        sent.append(request.url)
        # as urllib3 and proxies do in their own words: the message holds what the request held
        raise requests.ConnectionError(f"refused, with headers {dict(request.headers)}")

    monkeypatch.setattr(requests.sessions.Session, "request", REAL_REQUEST)
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", closed)
    assert "pid" not in inspect.signature(budget.write_card).parameters

    def run(dir, token, env=None, figure_send=None):
        if env is not None:
            monkeypatch.setenv(cloudflare.TOKEN_VARIABLE, env)
        unit = Pages(dir / "book", ONE)
        told, logged = [], []
        opened = open_budget(dir / "ledger", send=figure_send or with_figure(0), warn=told.append, token=token)
        outcome = draft.run(unit, "pt", GEMMA, opened, requests.post, blocks=Cutter(), token=token,
                            log=logged.append)
        with pytest.raises(Exception) as caught:
            cloudflare.run(GEMMA, {"text": "Hello.", "system": "Translate."}, token, requests.post)
        files = [file.read_text() for file in dir.rglob("*") if file.is_file()]
        assert files
        said = [repr(outcome), repr(told), repr(logged), str(caught.value), repr(caught.value), *files]
        return outcome, said

    # a good token from the variable, set from a file that ended with a line break: it is cut, and the call leaves
    outcome, said = run(tmp_path / "a", None, env=f"{secret}\r\n")
    assert len(sent) == 2 and list(outcome.failed) == ["01-a"] and "refused, with headers" in outcome.failed["01-a"]
    assert all(secret not in held for held in said), said
    # the figure's own request, through the same library
    outcome, said = run(tmp_path / "b", None, figure_send=requests.post)
    assert len(sent) == 4 and "cannot be read" in outcome.stopped and "refused, with headers" in outcome.stopped
    assert all(secret not in held for held in said), said
    # a token with a line break inside is refused before any request, in words that do not quote it
    for at, broken in enumerate((f"FAKE-TOKEN\n-0123456789", "FAKE TOKEN-0123456789", "FAKE-TÖKEN-0123456789")):
        outcome, said = run(tmp_path / f"c{at}", broken, figure_send=requests.post)
        assert len(sent) == 4 and "holds a space, a line break or another character" in outcome.stopped
        for part in (broken, "FAKE-TOKEN", "FAKE", "0123456789"):
            assert all(part not in held for held in said), said


def test_a_mark_is_never_given_to_a_model_and_keeps_its_place(tmp_path):
    """A block that is one comment, the mark of a person's life: it is in no call, the blocks before and after
    it travel apart, and the translation has it where the English has it."""
    pages = {"01-a": "He ruled for years.\n\nHe wrote laws.\n\n<!-- life -->\n\nHe was born in a palace.\n"}
    ran = drafting(tmp_path, pages, ["Yıllarca hüküm sürdü.\n\nKanunlar yazdı.", "Bir sarayda doğdu."], workers=1)
    assert len(ran.bodies) == 2 and not any("life" in json.dumps(body) for body in ran.bodies)
    assert ran.text() == "Yıllarca hüküm sürdü.\n\nKanunlar yazdı.\n\n<!-- life -->\n\nBir sarayda doğdu.\n"
    assert ran.line()["faults"] == []
    # an answer with other blocks than were sent is not fitted around the mark: each block goes again alone
    again = drafting(tmp_path / "again", pages, ["Yıllarca hüküm sürdü ve kanunlar yazdı.", "Yıllarca hüküm sürdü.",
                                                 "Kanunlar yazdı.", "Bir sarayda doğdu."], workers=1)
    assert len(again.bodies) == 4 and not any("life" in json.dumps(body) for body in again.bodies)
    assert again.text() == ran.text()
    for block, mark in (("<!-- life -->", True), ("<!-- a note\nof two lines -->", True), ("  <!-- life -->  ", True),
                        ("<!-- life --> He was born.", False), ("<!-- a --> <!-- b -->", False), ("<!-- open", False)):
        assert draft.texts.is_mark(block) is mark, block
