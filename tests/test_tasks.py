"""The W rows of the parity checklist: the tasks and the gates of a translation, on a small book in a temporary
folder, with the template's workflow loaded in Winslow as a book loads it. Cloudflare, kitap's command and the
agents are stand-ins (tests/book.py), and each test is named by its row.

No test here needs a real book, and none reaches the network."""

import json
import os
import time

import pytest

from book import AGENTS, PAGES, STORY, TOKEN, Book, review
from helpers import DAY, Cutter, failing
from lisan import budget, cloudflare, constraints, doors, draft, launch, models, record, tasks
from lisan.constraints import STOPPED
from lisan.pages import StoryPages
from test_messages import WAYS_ROUND, without_names

DONE = {"COMPLETED", "COMPLETED PREVIOUSLY", "SKIPPED"}
USED_UP = "today's neuron budget is used up"


def idle(book, tasks):
    """An agent that does nothing."""


def fails_draft(book, tasks):
    """A reviewer that writes a failure against the model's draft, which its notes forbid."""
    for task in tasks:
        drafts = [key for key in task.get_fingerprints() if key.startswith("translate-pages-cloudflare")]
        task.write_review({key: [{"says": "the draft is too weak to mend"}] for key in drafts}, task.get_fingerprints())


def fixes(fix):
    """A reviewer that changes the work, names its change and passes it."""
    def agent(book, tasks):
        for task in tasks:
            prints = task.get_fingerprints()
            fix(book)
            task.write_review({}, prints, changes={key: [] for key in prints})
    return agent


def model_side(final):
    return {name: status for name, status in final.items() if not name.startswith("translate-pages-strings-claude-")}


# The whole chain ------------------------------------------------------------------------------------------------

def test_W10_the_starter_workflow_loads(tmp_path, monkeypatch):
    book = Book(tmp_path, monkeypatch)
    for source in ("cloudflare", "claude"):
        agents = {task.get_name(): task.get_agent_name() for task in book.load(source, "tr").tasks}
        assert agents == {
            "read-budget": "overseer", "translate-pages-cloudflare": "overseer", "list-language": "overseer",
            "translate-pages-strings-claude": "translator-tr", "translate-strings-claude": "translator-tr",
            "review-translation": "translation-reviewer-tr", "check-translation": "overseer", "stamp": "overseer"}
    two = book.load("cloudflare", "tr", "de")
    assert len(two.tasks) == 1 + 7 * 2
    # A language's task depends on its own language's tasks and on the story's, never on another language's.
    for task in two.tasks:
        if hasattr(task, "lang"):
            assert all(getattr(dep, "lang", task.lang) == task.lang for dep in task.dependent_tasks)


def test_W10_the_run_names_its_source_and_its_languages(tmp_path, monkeypatch):
    """Neither has a default: which source writes a language is typed for each run."""
    book = Book(tmp_path, monkeypatch)
    for argv in (["--languages", "tr"], ["--source", "cloudflare"], ["--source", "llama", "--languages", "tr"]):
        monkeypatch.setattr("sys.argv", ["winslow", "show", "--workflow", "translation", "--story", STORY, *argv])
        with pytest.raises((SystemExit, Exception)):
            from winslow.orchestrator import Orchestrator
            base, unknown = Orchestrator.parse_args()
            orchestrator = Orchestrator(base, unknown_args=unknown)
            orchestrator.workflow_registry.collect_classes(orchestrator.directory)
            orchestrator._parse_workflow_args(orchestrator.workflow_registry["translation"])
    assert book.calls == []


def test_a_model_drafts_and_an_agent_reviews_before_the_one_stamp(tmp_path, monkeypatch):
    """The chain of one language with a model, start to end, and the order the disk gives it."""
    book = Book(tmp_path, monkeypatch, names=True)
    rounds = book.rounds("cloudflare", "tr")
    final = rounds.go()
    assert set(model_side(final).values()) <= DONE and final["translate-pages-strings-claude-tr"] == "SKIPPED"
    assert rounds.started == ["name-finder-tr", "translator-tr", "translation-reviewer-tr"]
    assert rounds.ran == ["read-budget", "translate-pages-cloudflare-tr", "list-language-tr", "check-translation-tr", "stamp-tr"]
    assert len(book.calls) == 3 and book.figures == 1
    assert book.languages() == ["en", "tr"]
    # the comment and the order of story.yaml are the author's
    assert "languages: [en, tr]   # as the author left it\n" in (book.folder / "story.yaml").read_text()
    assert book.commands() == [f"i18n tr --story {STORY} --check --json", f"i18n tr --story {STORY} --stamp"]
    assert book.unit().settled("tr") and book.record("tr") == []
    decisions = (book.folder / ".plan" / "decisions.md").read_text()
    assert decisions == ("- tr: 3 texts drafted by the model @cf/google/gemma-4-26b-a4b-it on 2026-12-24, reviewed "
                         "by an agent and stamped.\n")


def test_W7_claude_is_as_today(tmp_path, monkeypatch):
    """With an agent as the source there is no budget and no draft: their tasks are SKIPPED, nothing reads the
    ledger, and the translator gets the task it had before this workflow."""
    book = Book(tmp_path, monkeypatch)
    monkeypatch.delenv(cloudflare.TOKEN_VARIABLE)
    rounds = book.rounds("claude", "tr")
    rounds.check()
    assert {name for name, (status, _, _) in rounds.last.items() if status == "SKIPPED"} == {
        "read-budget", "translate-pages-cloudflare-tr", "translate-strings-claude-tr"}
    final = rounds.go()
    assert set(final.values()) <= DONE
    assert rounds.started == ["translator-tr", "translation-reviewer-tr"]
    assert rounds.ran == ["list-language-tr", "check-translation-tr", "stamp-tr"]
    assert book.calls == [] and book.figures == 0 and list(book.ledger.glob("*.json")) == []
    assert not (book.folder / "i18n" / "machine").exists() and not (book.folder / ".plan").exists()
    assert book.unit().settled("tr")


def test_W7_the_translator_is_told_what_it_was_told_before(tmp_path, monkeypatch):
    book = Book(tmp_path, monkeypatch)
    (book.root / "agents").mkdir()
    (book.root / "agents" / "translator.md").write_text("# This book's rules\n")
    rounds = book.rounds("claude", "tr", agents={**AGENTS, "translator": idle})
    rounds.go()
    status, message, context = rounds.last["translate-pages-strings-claude-tr"]
    assert status == "ACTION REQUIRED" and message == "the translation into tr lacks 4 things"
    assert context["task"] == "translate-pages-strings-claude" and context["language"] == "tr"
    assert context["guide"] == "node_modules/@openbooknetwork/kitap/agents/translator.md"
    assert context["book_rules"] == "agents/translator.md" and "instructions" not in context
    assert context["lacks"][0] == f"content/{STORY}/pages/010-rhine/010-metz/text/tr.md is not written"
    assert context["lacks"][-1] == f"content/{STORY}/i18n/tr.yaml is not written"


def test_W12_translate_waits_for_names(tmp_path, monkeypatch):
    """With an agent as the source, the translator starts once the names are found and the language is listed."""
    book = Book(tmp_path, monkeypatch, names=True)
    rounds = book.rounds("claude", "tr", agents={**AGENTS, "name-finder": idle})
    rounds.go()
    assert rounds.started == ["name-finder-tr"] and rounds.ran == []
    assert rounds.last["translate-pages-strings-claude-tr"][:2] == ("BLOCKED", "1 names have no form in tr yet")
    assert rounds.last["list-language-tr"][:2] == ("BLOCKED", "1 names have no form in tr yet")
    rounds.agents = AGENTS
    rounds.asked = {}
    rounds.check()
    assert rounds.last["find-name-forms-tr"][0] == "ACTION REQUIRED"
    rounds.round()
    rounds.check()
    assert rounds.last["translate-pages-strings-claude-tr"][:2] == ("BLOCKED", "tr is not listed yet")
    final = rounds.go()
    assert rounds.started == ["name-finder-tr", "name-finder-tr", "translator-tr", "translation-reviewer-tr"]
    assert set(final.values()) <= DONE


# The stop -------------------------------------------------------------------------------------------------------

def stopped_in_the_second_language(book):
    """A run of two languages whose day ends in the second: the first is drafted whole, the second has one
    text. Returns the rounds, at the round whose draft met the stop, and what asked before it."""
    book.room_for(tr=3, de=1)
    rounds, before = book.rounds("cloudflare", "tr", "de"), set()
    while "translate-pages-cloudflare-de" not in rounds.ran:
        rounds.round()
        if "translate-pages-cloudflare-de" not in rounds.ran:
            before |= set(rounds.asking())
    return rounds, before


def test_W2_nothing_starts_after_a_stop(tmp_path, monkeypatch):
    book = Book(tmp_path, monkeypatch, names=True)
    rounds, before = stopped_in_the_second_language(book)
    assert len(book.unit().missing("tr")) == 0 and len(book.unit().missing("de")) == 2
    assert any(line.startswith(f"stopped: {USED_UP}") for line in book.logged)
    starts = list(rounds.started)
    for _ in range(3):
        assert set(rounds.asking()) <= before
        assert rounds.said.startswith(f"{STOPPED}: {USED_UP}")
        # the first language is drafted whole, and still nothing of it goes on
        for name in ("list-language-tr", "translate-strings-claude-tr", "review-translation-tr", "list-language-de"):
            assert rounds.last[name][0] == "BLOCKED", name
        for name in ("list-language-tr", "translate-strings-claude-tr", "list-language-de", "translate-strings-claude-de"):
            assert rounds.last[name][1] == STOPPED
        assert rounds.last["translate-pages-cloudflare-de"][0] == "FAILED"
        assert rounds.round() == [] and rounds.started == starts
    assert USED_UP in rounds.waits["translate-pages-cloudflare-de"] and "RoomForNextText" in rounds.waits["translate-pages-cloudflare-de"]
    assert rounds.ran.count("translate-pages-cloudflare-de") == 1 and len(book.calls) == 4


def test_W2_the_stop_holds_with_the_gates_alone_and_with_the_question_alone(tmp_path, monkeypatch):
    """Two layers, and each holds without the other: Winslow's gates after a fresh check, and the question a
    launcher asks before it starts agents. With neither, the translator of the first language starts after
    the stop: that is the fault both are there for.

    The first language is listed from an earlier run, so its strings ask as soon as it is drafted, in the
    round whose draft of the second language meets the stop."""
    for at, (recheck, ask, starts) in enumerate([(True, False, []), (False, True, []),
                                                 (False, False, ["translator-tr"])]):
        book = Book(tmp_path / str(at), monkeypatch)
        book.unit().list_language("tr")
        book.room_for(tr=3, de=1)
        rounds = book.rounds("cloudflare", "tr", "de", agents={**AGENTS, "translator": idle})
        rounds.recheck, rounds.ask = recheck, ask
        while "translate-pages-cloudflare-tr" not in rounds.ran:
            rounds.round()
        # A start before the stop is in order: the run went on then. What counts is from here on.
        rounds.started.clear()
        rounds.asked.clear()
        while "translate-pages-cloudflare-de" not in rounds.ran:
            rounds.round()
        assert rounds.started == starts, (recheck, ask)
        assert len(book.unit().missing("de")) == 2
        # and in every round after it, the gates alone hold
        rounds.started.clear()
        rounds.asked.clear()
        for _ in range(3):
            rounds.round()
        assert rounds.started == [], (recheck, ask)


def test_W2_a_stop_leaves_whole_languages(tmp_path, monkeypatch):
    """A language is drafted only when every language typed before it is. So a stop in the first one sends
    nothing of the second, and the run of its draft is not spent."""
    book = Book(tmp_path, monkeypatch)
    book.room_for(tr=2)
    rounds = book.rounds("cloudflare", "tr", "de")
    for _ in range(5):
        rounds.round()
    assert rounds.waits["translate-pages-cloudflare-de"] == "its gate EarlierLanguagesDrafted refuses the run: tr is drafted first"
    assert "translate-pages-cloudflare-de" not in rounds.ran and rounds.ran.count("translate-pages-cloudflare-tr") == 1
    assert len(book.calls) == 2 and len(book.unit().missing("de")) == 3 and rounds.started == []


def test_W21_a_stop_lists_nothing(tmp_path, monkeypatch):
    book = Book(tmp_path, monkeypatch)
    rounds, _ = stopped_in_the_second_language(book)
    for _ in range(3):
        rounds.round()
    assert book.languages() == ["en"]
    assert rounds.last["list-language-tr"][:2] == ("BLOCKED", STOPPED)
    # A run that Winslow let through all the same, as where the stop came after its gate was read, lists nothing.
    rounds.tasks()["list-language-tr"].run()
    assert book.languages() == ["en"] and f"{STOPPED}: tr is not listed" in book.logged


def test_W1_a_draft_never_asks_for_an_agent(tmp_path, monkeypatch):
    """However its run ends: with every text written, at the budget's stop, with every text failed, with no
    token, with no figure, and with a failure a reviewer wrote against it."""
    def no_room(book):
        book.room_for(tr=1)

    def every_call_fails(book):
        book.fails = lambda english: failing(500)

    def no_token(book):
        monkeypatch.delenv(cloudflare.TOKEN_VARIABLE)

    def no_figure(book):
        book.used = RuntimeError("connection refused")

    def quota(book):
        book.fails = lambda english: failing(429, 3036, "you have used up your daily free allocation")

    cases = {"written": None, "stop": no_room, "failed": every_call_fails, "no token": no_token,
             "no figure": no_figure, "quota": quota, "review failed": None}
    for name, arrange in cases.items():
        book = Book(tmp_path / name.replace(" ", "-"), monkeypatch)
        if arrange:
            arrange(book)
        agents = {**AGENTS, "translation-reviewer": fails_draft} if name == "review failed" else AGENTS
        rounds, seen = book.rounds("cloudflare", "tr", agents=agents), set()
        for _ in range(9):
            rounds.round()
            seen.add(rounds.last["translate-pages-cloudflare-tr"][0])
        assert seen <= {"FAILED", "BLOCKED", "COMPLETED", "COMPLETED PREVIOUSLY"}, (name, seen)
        assert "overseer" not in rounds.started, name
        assert not any(status == "ERROR" for status, _, _ in rounds.last.values()), name
        monkeypatch.setenv(cloudflare.TOKEN_VARIABLE, TOKEN)


def test_W1_cloudflares_own_stop_is_a_stop_for_everyone(tmp_path, monkeypatch):
    """Where Cloudflare itself refuses a call for the day's allowance, the ledger says the day is used up: so
    the gates hold what they hold after the guard's own stop, and no agent starts."""
    book = Book(tmp_path, monkeypatch)
    book.fails = lambda english: failing(429, 3036, "you have used up your daily free allocation")
    rounds = book.rounds("cloudflare", "tr")
    for _ in range(4):
        rounds.round()
    assert rounds.started == [] and rounds.ran.count("translate-pages-cloudflare-tr") == 1
    assert rounds.said.startswith(f"{STOPPED}: {USED_UP}")
    assert any("Cloudflare's free allowance for today is used up" in line for line in book.logged)


def test_B31_no_draft_runs_on_a_used_up_day(tmp_path, monkeypatch):
    book = Book(tmp_path, monkeypatch, used=10000)
    rounds = book.rounds("cloudflare", "tr")
    for _ in range(4):
        rounds.round()
    assert book.calls == [] and "translate-pages-cloudflare-tr" not in rounds.ran and rounds.started == []
    assert rounds.waits["translate-pages-cloudflare-tr"].startswith(f"its gate RoomForNextText refuses the run: {USED_UP}")
    assert rounds.said.startswith(f"{STOPPED}: {USED_UP}")


def test_W11_no_agent_before_the_texts(tmp_path, monkeypatch):
    """With texts missing no agent is asked, whatever keeps them missing: no room, no route, or a failure."""
    def undrafted(book):
        book.used = 10000

    def failed(book):
        book.fails = lambda english: failing(500)

    for name, arrange, lang in (("undrafted", undrafted, "tr"), ("no route", None, "fr"), ("failed", failed, "tr")):
        book = Book(tmp_path / name.replace(" ", "-"), monkeypatch, names=True)
        if arrange:
            arrange(book)
        rounds = book.rounds("cloudflare", lang, agents={**AGENTS, "name-finder": lambda book, tasks: (
            AGENTS["name-finder"](book, tasks))})
        if name == "failed":
            # the names are found first: the texts then fail
            for _ in range(3):
                rounds.round()
            assert rounds.started == ["name-finder-tr"]
        for _ in range(5):
            rounds.round()
        assert [agent for agent in rounds.started if not agent.startswith("name-finder")] == [], name
        assert rounds.asking() == [], name
        if name != "failed":
            assert rounds.started == [], name
    assert rounds.ran.count("translate-pages-cloudflare-tr") == 1 and len(book.calls) == 3
    assert rounds.waits["translate-pages-cloudflare-tr"] == (
        "its gate NothingFailedThisRun refuses the run: 3 texts of tr failed and are not sent again: a failed "
        "text waits for a new run of the launcher")


def test_W11_a_language_with_no_route_refuses_the_run_at_its_start(tmp_path, monkeypatch):
    book = Book(tmp_path, monkeypatch)
    rounds = book.rounds("cloudflare", "tr", "fr")
    final = rounds.go()
    assert rounds.ran == [] and rounds.started == [] and book.calls == [] and book.figures == 0
    assert all(status == "BLOCKED" for name, status in model_side(final).items())
    assert rounds.last["read-budget"][1] == "no model is routed for fr"
    assert rounds.last["translate-pages-cloudflare-tr"][1] == "no model is routed for fr"


def test_W3_a_rerun_pays_nothing_twice(tmp_path, monkeypatch):
    book = Book(tmp_path, monkeypatch)
    book.room_for(tr=2)
    first = book.rounds("cloudflare", "tr")
    first.go()
    first.close()
    assert len(book.calls) == 2 and len(book.unit().missing("tr")) == 1
    last = book.unit().missing("tr")[0]
    written = {text.id: text.target("tr").read_bytes() for text in book.unit().texts() if text != last}
    # the next day, with room again
    book.used, book.clock = 0, book.clock + DAY
    second = book.rounds("cloudflare", "tr")
    final = second.go()
    second.close()
    assert len(book.calls) == 3 and book.calls[2] == last.source.read_text().strip()
    assert len(written) == 2 and {id: book.text(id, "tr").read_bytes() for id in written} == written
    assert set(model_side(final).values()) <= DONE
    # and a run on a story that is done: no call, no agent, no command of kitap, nothing to run
    commands = book.commands()
    third = book.rounds("cloudflare", "tr")
    final = third.go()
    assert len(book.calls) == 3 and third.started == [] and third.ran == [] and book.commands() == commands
    assert set(model_side(final).values()) <= DONE


def test_W4_a_new_day_goes_on(tmp_path, monkeypatch):
    book = Book(tmp_path, monkeypatch, names=True)
    first, _ = stopped_in_the_second_language(book)
    first.go()
    first.close()
    assert first.said.startswith(STOPPED) and book.figures == 1
    book.clock, book.used = book.clock + DAY, 0
    second = book.rounds("cloudflare", "tr", "de")
    second.check()
    # the new day has no ledger: nothing of the model's side starts before its figure is read
    assert second.last["read-budget"][0] == "FAILED"
    assert second.last["translate-strings-claude-tr"][:2] == ("BLOCKED", STOPPED)
    assert launch.before_agents(book.root, STORY, "cloudflare", ["tr", "de"]).startswith(STOPPED)
    final = second.go()
    assert second.ran[0] == "read-budget" and book.figures == 2
    assert set(model_side(final).values()) <= DONE
    # the draft went on where it stopped: no text that stood was sent again
    assert len(book.calls) == 6 and sorted(book.calls) == sorted([text.strip() for text in PAGES.values()] * 2)
    assert book.languages() == ["en", "tr", "de"]
    assert book.unit().settled("tr") and book.unit().settled("de")


def test_W4_a_run_with_no_token_ends_at_the_first_task(tmp_path, monkeypatch):
    book = Book(tmp_path, monkeypatch, names=True)
    monkeypatch.delenv(cloudflare.TOKEN_VARIABLE)
    rounds = book.rounds("cloudflare", "tr")
    for _ in range(4):
        rounds.round()
    assert rounds.started == [] and book.calls == [] and book.figures == 0
    assert rounds.last["read-budget"][:2] == ("FAILED", (
        "the token is not in the server's environment: the owner starts the server from a shell that has it"))
    assert rounds.last["find-name-forms-tr"][0] == "BLOCKED"


@pytest.mark.parametrize("value, said", [(None, "CLOUDFLARE_ACCOUNT_ID is not in the server's environment"),
                                         ("someoneelse", "is no id of a Cloudflare account")])
def test_a_run_with_no_account_ends_at_the_first_task_and_an_agent_as_source_needs_none(tmp_path, monkeypatch,
                                                                                       value, said):
    """The account is checked beside the token, with a line of its own, and before the token: without its id
    nothing says which ledger is the day's. A run with `claude` as its source never asks for it."""
    book = Book(tmp_path, monkeypatch, names=True)
    monkeypatch.delenv(cloudflare.ACCOUNT_VARIABLE)
    if value:
        monkeypatch.setenv(cloudflare.ACCOUNT_VARIABLE, value)
    rounds = book.rounds("cloudflare", "tr")
    for _ in range(4):
        rounds.round()
    assert rounds.started == [] and book.calls == [] and book.figures == 0
    status, message = rounds.last["read-budget"][:2]
    assert status == "FAILED" and said in message and "token is not" not in message
    assert rounds.last["find-name-forms-tr"][0] == "BLOCKED"
    monkeypatch.delenv(cloudflare.ACCOUNT_VARIABLE, raising=False)
    monkeypatch.delenv(cloudflare.TOKEN_VARIABLE, raising=False)
    other = Book(tmp_path / "second", monkeypatch, names=True)
    monkeypatch.delenv(cloudflare.ACCOUNT_VARIABLE, raising=False)
    monkeypatch.delenv(cloudflare.TOKEN_VARIABLE, raising=False)
    other = other.rounds("claude", "tr")
    for _ in range(4):
        other.round()
    assert other.started, ("agents are started with neither variable", other.last)
    assert not [said for said in other.last.values() if "ACCOUNT" in str(said[1])], other.last


def test_W5_a_typed_limit_reaches_the_draft_and_ends_with_its_run(tmp_path, monkeypatch):
    book = Book(tmp_path, monkeypatch, used=10000)
    paid = book.rounds("cloudflare", "tr", limit=10020)
    for _ in range(3):
        paid.round()
    paid.close()
    assert len(book.calls) == 1
    assert any(line.startswith("limit raised to 10,020 for this run") for line in book.logged)
    again = book.rounds("cloudflare", "tr")
    for _ in range(3):
        again.round()
    assert len(book.calls) == 1 and "translate-pages-cloudflare-tr" not in again.ran
    assert "of 10,000 used" in again.waits["translate-pages-cloudflare-tr"]


def test_W23_a_gate_never_raises(tmp_path, monkeypatch):
    """A gate that meets an error of the guard, of the record or of the disk rejects with its line. One that
    raised would end as ERROR, and a launcher takes such a task as free."""
    def later_day(book):
        (book.ledger / "2026-12-30.json").write_text("{}")
        return "the ledger holds a count for 2026-12-30"

    def broken_ledger(book):
        (book.ledger / "2026-12-24.json").write_text("{half")
        return "cannot be read as the count of its day"

    def half_a_line(book):
        with record.file_of(book.folder, "tr").open("a") as file:
            file.write('- {"text": "metz", "mod')
        return "tr.yaml: line 4 cannot be read"

    def no_figure(book):
        book.used, book.clock = RuntimeError("connection refused"), book.clock + 400
        return "Cloudflare's usage figure for today cannot be read"

    for at, fault in enumerate((later_day, broken_ledger, half_a_line, no_figure)):
        book = Book(tmp_path / str(at), monkeypatch, names=True)
        book.room_for(tr=3, de=1)
        rounds = book.rounds("cloudflare", "tr", "de")
        while "translate-pages-cloudflare-de" not in rounds.ran:
            rounds.round()
        line = fault(book)
        for _ in range(2):
            rounds.round()
            said = [str(message) for _, message, _ in rounds.last.values()] + list(rounds.waits.values())
            assert not any(status == "ERROR" for status, _, _ in rounds.last.values()), fault.__name__
            assert any(line in message for message in said), (fault.__name__, said)
            assert line in rounds.said or STOPPED in rounds.said
            assert rounds.round() == []


def test_W27_no_way_round_in_a_message(tmp_path, monkeypatch):
    """Every line a stopped run gives, to a launcher, to an agent or to a log: none names a flag, a raised
    limit or the other source."""
    book = Book(tmp_path, monkeypatch, names=True)
    rounds, _ = stopped_in_the_second_language(book)
    said = []
    for _ in range(2):
        rounds.round()
        said += [json.dumps([message, context]) for _, message, context in rounds.last.values()]
        said += [rounds.said, *rounds.waits.values()]
    said += book.logged
    assert len(said) > 30 and any(USED_UP in line for line in said)
    for line in said:
        for way in (*WAYS_ROUND, "--", "typed", "tomorrow"):
            assert way not in without_names(line), line


def test_W9_the_token_is_nowhere(tmp_path, monkeypatch, caplog):
    """Not in a log, an error, a context, the ledger, the card, the record or a kept answer: also where a
    library's error quotes the request."""
    book = Book(tmp_path, monkeypatch, names=True)

    def quotes_the_header(english):
        if "Sedan" in english:
            raise RuntimeError(f"Invalid header value b'Bearer {TOKEN}'")

    book.fails = quotes_the_header
    rounds, said = book.rounds("cloudflare", "tr"), []
    for _ in range(6):
        rounds.round()
        said.append(json.dumps([rounds.last, rounds.said, rounds.waits], default=str))
    assert any("failed" in line for line in book.record("tr")) and len(book.calls) == 3
    assert (book.ledger / "runs").is_dir() and list(book.ledger.glob("*.json"))
    files = [file for file in tmp_path.rglob("*") if file.is_file()]
    assert len(files) > 20
    for file in files:
        assert TOKEN.encode() not in file.read_bytes(), file
    for text in (*said, *book.logged, caplog.text):
        assert TOKEN not in text
    assert "<the token>" in json.dumps(book.record("tr"))
    assert launch.agent_env({"PATH": "/bin", cloudflare.TOKEN_VARIABLE: TOKEN}) == {"PATH": "/bin"}


# What a model may write, and what is never settled --------------------------------------------------------------

def test_W13_a_model_writes_where_no_stamp_is(tmp_path, monkeypatch):
    def stamped(book):
        book.write("tr", ["metz"])
        book.stamps("tr", ["metz"])

    def by_hand(book):
        book.write("tr", ["metz", "sedan"])

    for arrange, line in ((stamped, "tr has stamps"), (by_hand, "2 texts of tr were not written by this workflow")):
        book = Book(tmp_path / arrange.__name__, monkeypatch)
        arrange(book)
        rounds = book.rounds("cloudflare", "tr")
        final = rounds.go()
        assert all(status == "BLOCKED" for status in model_side(final).values())
        assert all(message == line for name, (_, message, _) in rounds.last.items()
                   if not name.startswith(("translate-pages-strings-claude", "review")))
        assert rounds.started == [] and rounds.ran == [] and book.calls == [] and book.figures == 0


def test_W13_an_agent_still_translates_into_such_a_language(tmp_path, monkeypatch):
    """The rule is for a model. An agent that translates finds what is missing, as before this workflow."""
    book = Book(tmp_path, monkeypatch)
    book.write("tr", ["metz"])
    rounds = book.rounds("claude", "tr")
    assert set(rounds.go().values()) <= DONE and book.unit().settled("tr")


def test_W14_a_text_into_a_stamped_language(tmp_path, monkeypatch):
    """With the run's own word a model drafts the missing texts of a stamped language. Each has its line in the
    record, so it is reviewed before the stamp."""
    book = Book(tmp_path, monkeypatch)
    book.write("tr", ["metz"])
    book.stamps("tr", ["metz"])
    rounds = book.rounds("cloudflare", "tr", agents={**AGENTS, "translation-reviewer": idle}, into_stamped=True)
    rounds.go()
    assert len(book.calls) == 2 and sorted(line["text"] for line in book.record("tr")) == ["paris", "sedan"]
    assert rounds.started == ["translator-tr", "translation-reviewer-tr"]
    assert rounds.last["stamp-tr"][:2] == ("BLOCKED", "waits for the review of tr to pass")
    assert not any("--stamp" in command for command in book.commands())
    assert not book.unit().settled("tr")
    rounds.agents, rounds.asked = AGENTS, {}
    assert set(model_side(rounds.go()).values()) <= DONE
    assert book.unit().settled("tr") and book.record("tr") == []


def test_W15_a_record_is_never_settled(tmp_path, monkeypatch):
    """A language with every stamp, of which a model wrote one text again: it is reviewed before anything."""
    book = Book(tmp_path, monkeypatch)
    book.write("tr")
    book.stamps("tr")
    (book.folder / "i18n" / "tr.yaml").write_text('title: "Kusatma"\n')
    assert book.unit().settled("tr")
    target = book.text("metz", "tr")
    record.add(book.folder, "tr", {"text": "metz", "model": "gemma", "day": "2026-12-24",
                                   "english": Cutter.stamps(PAGES["010-rhine/010-metz"]),
                                   "sha": record.sha(target.read_bytes()), "faults": [], "notes": [], "repairs": []})
    assert not book.unit().settled("tr")
    rounds = book.rounds("cloudflare", "tr", agents={**AGENTS, "translation-reviewer": idle})
    rounds.go()
    assert rounds.started == ["translation-reviewer-tr"] and book.calls == []
    assert rounds.last["stamp-tr"][0] == "BLOCKED" and book.commands() == []


def test_W16_an_update_is_not_ours(tmp_path, monkeypatch):
    """A stamped language whose English changed since: no agent is asked, nothing is drafted and nothing is
    stamped, with either source. Bringing it up to date is a person's to start."""
    for source in ("cloudflare", "claude"):
        book = Book(tmp_path / source, monkeypatch, names=True)
        book.write("tr")
        book.stamps("tr")
        english = book.folder / "pages" / "020-paris" / "text" / "en.md"
        english.write_text(english.read_text() + "\nThe siege ended in January.\n")
        # an old link fault of a stamped text asks nobody either
        book.text("metz", "tr").write_text("## The siege of Metz\n\nThe army reached the town. It waited there.\n")
        rounds = book.rounds(source, "tr")
        final = rounds.go()
        assert rounds.started == [] and book.calls == [] and book.commands() == []
        assert rounds.ran == ["list-language-tr"] and book.figures == 0
        assert set(final.values()) <= DONE, final


def test_W17_a_settled_language_is_done(tmp_path, monkeypatch):
    book = Book(tmp_path, monkeypatch)
    book.write("tr")
    book.stamps("tr")
    rounds = book.rounds("cloudflare", "tr", "de")
    rounds.check()
    for name in ("stamp-tr", "check-translation-tr", "review-translation-tr", "translate-pages-cloudflare-tr", "translate-strings-claude-tr"):
        assert rounds.last[name][0] in DONE, (name, rounds.last[name])
    assert rounds.last["stamp-de"][0] == "BLOCKED"


def test_W18_a_story_with_bindings(tmp_path, monkeypatch):
    pages = {**PAGES, "030-rome": "The [legion](#legion) marched.\n"}
    for source in ("cloudflare", "claude"):
        book = Book(tmp_path / source, monkeypatch, pages=pages)
        rounds = book.rounds(source, "tr")
        final = rounds.go()
        assert rounds.started == [] and rounds.ran == [] and book.calls == [] and book.figures == 0
        assert {status for status in final.values()} <= {"BLOCKED", "SKIPPED"}
        assert rounds.last["stamp-tr"][1] == ("1 texts bind a glossary word, and no task of this run translates "
                                              "the story's glossary")
    # a workflow that has a unit for the entries takes the story
    monkeypatch.setattr(StoryPages, "covers_bindings", True)
    rounds = book.rounds("claude", "tr", agents={**AGENTS, "translator": idle})
    rounds.go()
    assert rounds.started == ["translator-tr"]


def test_W18_a_model_is_never_shown_a_binding(tmp_path, monkeypatch):
    """Which word of a translation takes a binding is an agent's choice. A model that was sent `[word](#id)`
    would make it, so the English goes out with the word written plain, and the plan counts the same text."""
    pages = {**PAGES, "030-rome": "The [legion](#legion) marched to [Metz](@metz).\n"}
    book = Book(tmp_path, monkeypatch, pages=pages)
    monkeypatch.setattr(StoryPages, "covers_bindings", True)
    rounds = book.rounds("cloudflare", "tr", agents={**AGENTS, "translator": idle})
    rounds.go()
    assert "The legion marched to [Metz](@metz)." in book.calls
    assert not any("](#" in call for call in book.calls)
    assert book.text("rome", "tr").read_text() == "The legion marched to [Metz](@metz).\n"


def test_a_task_of_one_unit_reads_what_is_one_for_the_run_from_every_unit(tmp_path, monkeypatch):
    """A book with a glossary has a draft and a reviewer for each unit. The run is still one: whether it may be
    made and whether it is stopped are read from all its units, whatever unit the task works on."""
    class Other(StoryPages):
        covers_bindings = True

    class Task(tasks.TranslationTask):
        class Meta:
            abstract = True

    assert Task.own_kinds is None
    book = Book(tmp_path, monkeypatch)
    task = type("T", (), {"unit_kinds": (StoryPages, Other), "own_kinds": (Other,), "root": book.root,
                          "story_name": "a-story"})()
    assert [type(unit) for unit in tasks.TranslationTask.units(task)] == [Other]
    assert [type(unit) for unit in tasks.TranslationTask.run_units(task)] == [StoryPages, Other]


def test_a_problem_of_kitap_goes_to_the_reviewer_of_the_unit_that_owns_it(tmp_path, monkeypatch):
    book = Book(tmp_path, monkeypatch)
    unit = book.unit()
    page = {"where": "pages/010-rhine/010-metz", "kind": "paragraphs", "line": "2 paragraphs"}
    strings = {"where": "content/a-story/i18n/tr.yaml", "kind": "catalogue", "line": "1 empty"}
    binding = {"where": "pages/010-rhine/010-metz", "kind": "terms", "line": "glossary ids none"}
    entry = {"where": "content/shared/glossary/legion", "kind": "years", "line": "1066"}
    assert [unit.owns("tr", problem) for problem in (page, strings, binding, entry)] == [True, True, False, False]

    class Entries(StoryPages):
        def owns(self, lang, problem):
            return problem in (binding, entry)

        def accepts(self, lang, problem):
            return problem is binding

        def at_rest(self, lang):
            return resting is Entries

    class Pages(StoryPages):
        def at_rest(self, lang):
            return resting is Pages

    def task(own):
        return type("T", (), {
            "lang": "tr", "answers_for": tasks.LanguageTask.answers_for,
            "units": lambda self: [kind(book.root, "a-story") for kind in own],
            "run_units": lambda self: [Pages(book.root, "a-story"), Entries(book.root, "a-story")]})()

    every = [page, strings, binding, entry, {"where": "pages/020-paris", "kind": "text", "line": "no text"}]
    alien = {"where": "content/shared/images/x/i18n/tr.yaml", "kind": "catalogue", "line": "1 empty"}
    # what a unit accepts and a text with no translation go to nobody; what no unit owns goes to both
    resting = None
    assert constraints.owned(task([Pages]), [*every, alien]) == [page, strings, alien]
    assert constraints.owned(task([Entries]), [*every, alien]) == [entry, alien]
    assert constraints.for_a_reviewer(every, [unit], "tr") == [page, strings, binding, entry]
    # A unit at rest has a reviewer that reads nothing: what it owns is asked of the reviewer that still works,
    # so no problem that holds the stamp is left with nobody asked.
    resting = Pages
    assert constraints.owned(task([Entries]), [*every, alien]) == [page, strings, entry, alien]
    assert [type(unit) for unit in task([Entries]).answers_for()] == [Entries, Pages]
    resting = Entries
    assert constraints.owned(task([Pages]), [*every, alien]) == [page, strings, entry, alien]


def test_W20_a_failed_review_of_a_draft(tmp_path, monkeypatch):
    """One line, no run and no call: a failed task with `run` would be run again, and a model paid again."""
    book = Book(tmp_path, monkeypatch)
    rounds = book.rounds("cloudflare", "tr", agents={**AGENTS, "translation-reviewer": fails_draft})
    rounds.go()
    assert rounds.started == ["translator-tr", "translation-reviewer-tr"]
    calls, ran = len(book.calls), list(rounds.ran)
    for _ in range(3):
        assert rounds.round() == []
    status, message, context = rounds.last["translate-pages-cloudflare-tr"]
    assert (status, message) == ("BLOCKED", "the reviewer failed a model's draft: the owner decides")
    assert [failure["says"] for failures in context["failures"].values() for failure in failures] == [
        "the draft is too weak to mend"]
    assert len(book.calls) == calls == 3 and rounds.ran == ran and "stamp-tr" not in ran
    assert rounds.last["stamp-tr"][0] == "BLOCKED" and not any("--stamp" in line for line in book.commands())


def held_sedan(unit, lang):
    return {text: "its term has no source" for text in unit.texts() if text.id == "sedan"}


def test_W25_a_held_text(tmp_path, monkeypatch):
    """A text that cannot be worked on now stops itself alone: the others are drafted, reviewed and stamped,
    and the language is done without it. kitap's check names it as a text with no translation, as the real one
    does: that line is given to no agent, and it does not hold the stamp."""
    book = Book(tmp_path, monkeypatch)
    monkeypatch.setattr(StoryPages, "held", held_sedan)
    rounds = book.rounds("cloudflare", "tr")
    final = rounds.go()
    assert len(book.calls) == 2 and not book.text("sedan", "tr").exists()
    kept = json.loads((book.root / ".cache" / "lisan" / "check" / STORY / "tr.json").read_text())
    assert kept["problems"] == [{"where": "pages/010-rhine/020-sedan", "kind": "text", "line": "no text/tr.md"}]
    assert rounds.started == ["translator-tr", "translation-reviewer-tr"]
    assert set(model_side(final).values()) <= DONE and book.unit().settled("tr")
    # when it is held no longer, it is missing again and the next run works on it
    monkeypatch.setattr(StoryPages, "held", lambda unit, lang: {})
    assert not book.unit().settled("tr") and [text.id for text in book.unit().missing("tr")] == ["sedan"]


def test_W25_a_gap_is_in_order_by_its_place_and_not_by_the_count(tmp_path, monkeypatch):
    """kitap names only what the story shows. A held text it does not name leaves no room for a text with no
    translation that nobody holds: the two are compared by their place."""
    book = Book(tmp_path, monkeypatch)
    monkeypatch.setattr(StoryPages, "held", held_sedan)
    units = [book.unit()]
    sedan = {"where": "pages/010-rhine/020-sedan", "kind": "text", "line": "no text/tr.md"}
    alien = {"where": "content/shared/glossary/legion", "kind": "text", "line": "no text/tr.md"}
    assert constraints.unknown_gaps(units, "tr", [sedan]) is None
    assert constraints.unknown_gaps(units, "tr", [alien]) == (
        "kitap's check names 1 texts of tr with no translation that this run does not hold back: the first is "
        "content/shared/glossary/legion")
    assert "names 1 texts" in constraints.unknown_gaps(units, "tr", [sedan, alien])


def test_a_text_that_fits_the_day_is_drafted_in_the_same_run_and_meets_no_stop(tmp_path, monkeypatch):
    """Seen in a real run: the day had room for a text, and not for it beside the ceilings of the two texts
    on their way. The draft said the stop for that, the gates read the ledger, saw room and let the draft run
    again, and after three such runs a launcher called the task stuck, with room left. A text costs less than
    its ceiling: so such a text waits for the texts on their way, and one run drafts what the day has room
    for."""
    book = Book(tmp_path, monkeypatch, cost=1)

    def day(card=None):
        return budget.Budget(session=card or doors.card_name(book.root, STORY), dir=book.ledger,
                             now=lambda: book.clock, send=book.send, wait=lambda seconds: time.sleep(0.002),
                             warn=book.logged.append)

    monkeypatch.setattr(doors, "budget", day)
    most = [constraints.most(book.unit(), text, "tr", doors.blocks) for text in book.unit().texts()]
    # room for the largest text and a little more: no two of them fit side by side by their ceilings
    book.used = 10000 - max(most) - 10
    rounds = book.rounds("cloudflare", "tr")
    final = rounds.go()
    assert rounds.ran.count("translate-pages-cloudflare-tr") == 1 and len(book.calls) == len(most) == 3
    assert not any("used up" in line for line in book.logged), book.logged
    assert set(model_side(final).values()) <= DONE


def test_the_stop_is_asked_unit_by_unit_in_the_order_of_the_draft(tmp_path, monkeypatch):
    """The draft of a second unit waits for the draft of the first. Where every text left of the first failed,
    the run sends nothing more, whatever the second still has that would fit: that is the stop, and a launcher
    is told so."""
    book = Book(tmp_path, monkeypatch)
    budget = book.budget()
    budget.ready()

    class Later(StoryPages):
        """A second unit of the same texts, with nothing that failed: its record lies in a folder of its own."""

        def texts(self):
            return [type(text)(text.id, text.source, self.root / "later") for text in super().texts()]

    pages, later = book.unit(), Later(book.root, STORY)
    for text in pages.texts():
        record.add(text.home, "tr", {"text": text.id, "failed": "HTTP 500", "run": budget.run_id})
    assert constraints.left([later], "tr", doors.blocks, budget), "the second unit has texts that would be sent"
    assert constraints.stop_line([pages, later], ["tr"], budget, doors.blocks) == constraints.all_failed("tr")
    assert constraints.stop_line([later], ["tr"], budget, doors.blocks) is None


def test_a_text_an_agent_will_free_counts_as_work_ahead_and_asks_room_for_all_of_them(tmp_path, monkeypatch):
    """A unit can hold texts back until an agent has done its part, as a glossary holds an entry until its term
    is found (Unit.awaited). Such a text is not left for the model yet. It is still work ahead of the language:
    the day's figure is read for it, no later language starts before it, and the run is stopped where the day
    cannot take every text the agent frees, since the agent is paid once for them all."""
    book = Book(tmp_path, monkeypatch)

    class Waits(StoryPages):
        """The same texts in a folder of their own, each held back in `tr` until an agent has ended."""

        def texts(self):
            return [type(text)(text.id, text.source, self.root / "waits") for text in super().texts()]

        def held(self, lang):
            return {text: "waits for an agent" for text in self.texts()} if lang == "tr" else {}

        def awaited(self, lang):
            return list(self.held(lang))

    unit = Waits(book.root, STORY)
    assert book.unit().awaited("tr") == [], "a unit frees nothing by default"
    assert not constraints.left([unit], "tr", doors.blocks) and constraints.ahead([unit], "tr", doors.blocks)
    assert constraints.left([unit], "de", doors.blocks) and constraints.ahead([unit], "de", doors.blocks)
    most = [constraints.most(unit, text, "tr", doors.blocks) for text in unit.texts()]
    assert len(most) == 3
    # room for the largest text and not for the three: the question is all of them, not the next one
    book.used = 10000 - max(most) - 0.5
    budget = book.budget()
    budget.ready()
    line = constraints.stop_line([unit], ["tr", "de"], budget, doors.blocks)
    assert "today's neuron budget is used up" in line and "3 texts that an agent's work frees" in line
    assert constraints.no_start(unit, "tr", doors.blocks, budget) == line


def test_with_room_for_every_text_an_agent_frees_the_run_goes_on_and_asks_no_later_language(tmp_path, monkeypatch):
    book = Book(tmp_path, monkeypatch)

    class Waits(StoryPages):
        def held(self, lang):
            return {text: "waits for an agent" for text in self.texts()} if lang == "tr" else {}

        def awaited(self, lang):
            return list(self.held(lang))

    unit = Waits(book.root, STORY)
    most = [constraints.most(unit, text, "tr", doors.blocks) for text in unit.texts()]
    book.used = 10000 - sum(most) - 0.5
    budget = book.budget()
    budget.ready()
    assert constraints.stop_line([unit], ["tr"], budget, doors.blocks) is None
    # The first language is the one that waits. A later one is not asked: `de` has its first text to send,
    # and a day with no count for it would stop the run if it were.
    for text in unit.texts():
        record.add(text.home, "de", {"text": text.id, "failed": "HTTP 500", "run": budget.run_id})
    assert constraints.stop_line([unit], ["de"], budget, doors.blocks) == constraints.all_failed("de")
    assert constraints.stop_line([unit], ["tr", "de"], budget, doors.blocks) is None


def test_W25_a_missing_text_is_never_the_reviewers(tmp_path, monkeypatch):
    """kitap finds a text with no translation that no unit of the run holds back, as for a folder the story
    shows and this run does not know. The reviewer is not asked to write it, and nobody else is: the stamp is
    blocked with a line for a person."""
    book = Book(tmp_path, monkeypatch)
    gap = {"where": "shared/glossary/legion", "kind": "text", "line": "no text/tr.md"}
    book.kitap_finds([gap, {"where": "pages/020-paris", "kind": "paragraphs", "line": "3 for 2"}])
    rounds = book.rounds("cloudflare", "tr", agents={**AGENTS, "translation-reviewer": idle})
    rounds.go()
    while "check-translation-tr" not in rounds.ran:
        rounds.agents, rounds.asked = AGENTS, {}
        rounds.round()
    rounds.agents = {**AGENTS, "translation-reviewer": idle}
    rounds.go()
    status, message, context = rounds.last["review-translation-tr"]
    # the reviewer gets the line that is a reviewer's, and that one alone
    assert (status, message) == ("ACTION REQUIRED", "kitap's check finds 1 problems in tr")
    assert context["lacks"] == ["pages/020-paris: paragraphs: 3 for 2"]
    book.kitap_finds([gap])
    rounds.agents, rounds.asked = AGENTS, {}
    final = rounds.go()
    assert rounds.asking() == [] and final["review-translation-tr"] == "COMPLETED"
    assert rounds.last["stamp-tr"][:2] == ("BLOCKED", (
        "kitap's check names 1 texts of tr with no translation that this run does not hold back: the first is "
        "shared/glossary/legion"))
    assert not any("--stamp" in command for command in book.commands())
    asked = [context for _, _, context in rounds.last.values() if context and "lacks" in context]
    assert "legion" not in json.dumps(asked)


# The review, the check and the stamp ----------------------------------------------------------------------------

def without_the_link(book):
    book.text("metz", "tr").write_text("## The siege of Metz\n\nThe army reached the town. It waited there.\n")


def test_W6_no_stamp_without_its_three(tmp_path, monkeypatch):
    """No stamp without a review that passed, texts that keep their links, and a check of kitap with no
    problem: each alone keeps the stamp back."""
    book = Book(tmp_path, monkeypatch)
    rounds = book.rounds("cloudflare", "tr", agents={**AGENTS, "translation-reviewer": idle})
    stamps = book.folder / "i18n" / "stamps" / "tr.yaml"

    def unstamped(line):
        rounds.go()
        assert rounds.last["stamp-tr"][:2] == ("BLOCKED", line)
        assert not stamps.exists() and not any("--stamp" in command for command in book.commands())

    # 1. no review passed
    unstamped("waits for the review of tr to pass")
    assert book.commands() == []
    # 2. the review passed, and a text lost a link
    without_the_link(book)
    rounds.agents, rounds.asked = {**AGENTS, "translation-reviewer": review}, {}
    unstamped("1 link faults in the texts of tr")
    status, message, context = rounds.last["review-translation-tr"]
    assert (status, message) == ("ACTION REQUIRED", "1 link faults in the texts of tr")
    assert context["lacks"] == [f"content/{STORY}/pages/010-rhine/010-metz/text/tr.md: link dropped: @metz"]
    assert book.commands() == []
    # 3. the links hold, and kitap's check finds a problem
    book.kitap_finds([{"where": "pages/020-paris", "kind": "paragraphs", "line": "3 for 2"}])
    put_back = lambda book: book.text("metz", "tr").write_text(PAGES["010-rhine/010-metz"])  # noqa: E731
    rounds.agents, rounds.asked = {**AGENTS, "translation-reviewer": fixes(put_back)}, {}
    rounds.round()
    rounds.agents = {**AGENTS, "translation-reviewer": idle}
    unstamped("kitap's check finds 1 problems in tr")
    status, message, context = rounds.last["review-translation-tr"]
    assert (status, message) == ("ACTION REQUIRED", "kitap's check finds 1 problems in tr")
    assert context["lacks"] == ["pages/020-paris: paragraphs: 3 for 2"]
    assert book.commands() == [f"i18n tr --story {STORY} --check --json"]
    # all three: the reviewer writes a round, the check is made again for it, and the one stamp follows
    book.kitap_finds([])
    rounds.agents, rounds.asked = {**AGENTS, "translation-reviewer": review}, {}
    final = rounds.go()
    assert book.commands() == [f"i18n tr --story {STORY} --check --json"] * 2 + [f"i18n tr --story {STORY} --stamp"]
    assert final["stamp-tr"] == "COMPLETED" and stamps.exists() and book.unit().settled("tr")


def test_W6_the_stamp_reads_everything_once_more_and_ends_at_the_first_step_that_fails(tmp_path, monkeypatch):
    """A run of the stamp, called at each state its gates would not have let through. It stamps nothing, keeps
    the record, raises nothing and keeps its line, which its check then fails with."""
    book = Book(tmp_path, monkeypatch)
    rounds = book.rounds("cloudflare", "tr")
    while "check-translation-tr" not in rounds.ran:
        rounds.round()
    stamp, reviewer = rounds.tasks()["stamp-tr"], rounds.tasks()["review-translation-tr"]
    stamps, lines = book.folder / "i18n" / "stamps" / "tr.yaml", len(book.record("tr"))

    def refused(line):
        stamp.run()
        assert constraints.kept_failure(stamp, "stamp") == line
        assert not stamps.exists() and len(book.record("tr")) == lines == 3 and not (book.folder / ".plan").exists()

    # a text changed after the review: nobody read it
    without_the_link(book)
    refused("the review of tr does not stand for the work as it is: nothing is stamped")
    # a review that passed it with its link fault
    review(book, [reviewer])
    refused("1 link faults in the texts of tr: nothing is stamped")
    assert not any("--stamp" in command for command in book.commands())
    book.text("metz", "tr").write_text(PAGES["010-rhine/010-metz"])
    review(book, [reviewer])
    # kitap's stamp fails
    (book.root / ".fake" / "no-stamp").write_text("")
    refused(f"kitap i18n tr --story {STORY} --stamp ended with 1: the store has no upload of the story")
    (book.root / ".fake" / "no-stamp").unlink()
    # kitap stamped, and left out a text that has not the blocks of its English, as the real one does
    book.text("sedan", "tr").write_text("The road to [Sedan](@sedan) was open.\n")
    review(book, [reviewer])
    stamp.run()
    assert constraints.kept_failure(stamp, "stamp") == (
        f"1 texts of tr have no stamp after kitap's stamp, the first is content/{STORY}/pages/010-rhine/020-sedan/"
        "text/tr.md")
    assert len(book.record("tr")) == 3 and not book.unit().settled("tr") and not (book.folder / ".plan").exists()
    book.text("sedan", "tr").write_text(PAGES["010-rhine/020-sedan"])
    review(book, [reviewer])
    stamp.run()
    assert book.record("tr") == [] and book.unit().settled("tr")
    stamp.run()
    assert (book.folder / ".plan" / "decisions.md").read_text().count("- tr: 3 texts drafted by the model") == 1


def test_W6_a_text_written_while_kitap_stamps_is_not_stamped(tmp_path, monkeypatch):
    """kitap builds for up to half an hour and stamps what stands at the end. A text that somebody writes in
    that time was read by no reviewer: the stamps are taken back, the record stays, and the review is asked
    again."""
    for into_stamped in (False, True):
        book = Book(tmp_path / str(into_stamped), monkeypatch)
        stamps = book.folder / "i18n" / "stamps" / "tr.yaml"
        if into_stamped:
            book.write("tr", ["metz"])
            book.stamps("tr", ["metz"])
            book.unit().list_language("tr")
        before = stamps.read_bytes() if into_stamped else None
        target = book.text("paris", "tr")
        (book.root / ".fake").mkdir()
        (book.root / ".fake" / "during-stamp").write_text(
            f"{target.relative_to(book.root)}\n@image paris-walls\n\nA sentence nobody reviewed.\n")
        rounds = book.rounds("cloudflare", "tr", agents={**AGENTS, "translation-reviewer": review},
                             into_stamped=into_stamped)
        while "stamp-tr" not in rounds.ran:
            rounds.round()
        assert "nobody reviewed" in target.read_text() and not book.unit().settled("tr")
        assert (stamps.read_bytes() if stamps.exists() else None) == before
        assert len(book.record("tr")) == (2 if into_stamped else 3) and not (book.folder / ".plan").exists()
        assert ("a text of tr changed while kitap stamped: its stamps are taken back, and the review reads the "
                "language first") in book.logged
        (book.root / ".fake" / "during-stamp").unlink()
        # the reviewer is asked for the text that changed, and the stamp follows its review
        rounds.asked = {}
        final = rounds.go()
        assert rounds.started.count("translation-reviewer-tr") == 2
        assert set(model_side(final).values()) <= DONE and book.unit().settled("tr")


def test_W6_a_text_changed_after_its_review_holds_the_stamp(tmp_path, monkeypatch):
    book = Book(tmp_path, monkeypatch)
    rounds = book.rounds("cloudflare", "tr")
    while "check-translation-tr" not in rounds.ran:
        rounds.round()
    rounds.check()
    assert rounds.status("stamp-tr") == "FAILED" and rounds.held(rounds.tasks()["stamp-tr"]) is None
    book.text("paris", "tr").write_text("@image paris-walls\n\nAnother sentence.\n")
    rounds.agents = {**AGENTS, "translation-reviewer": idle}
    rounds.go()
    assert rounds.last["stamp-tr"][:2] == ("BLOCKED", "waits for the review of tr to pass")
    assert rounds.last["check-translation-tr"][:2] == ("BLOCKED", "waits for the review of tr to pass")
    assert "stamp-tr" not in rounds.ran and not any("--stamp" in command for command in book.commands())
    assert rounds.started[-1] == "translation-reviewer-tr"


def test_W6_a_stamp_cut_short_is_finished_by_the_next_run(tmp_path, monkeypatch):
    """kitap wrote the stamps and the process died before the record was removed: the language has stamps and
    a record. The next run stamps again and ends, and refuses nothing."""
    book = Book(tmp_path, monkeypatch)
    first = book.rounds("cloudflare", "tr")
    while "check-translation-tr" not in first.ran:
        first.round()
    book.stamps("tr")
    assert not book.unit().settled("tr") and len(book.record("tr")) == 3
    first.close()
    second = book.rounds("cloudflare", "tr")
    final = second.go()
    assert set(model_side(final).values()) <= DONE and book.unit().settled("tr") and len(book.calls) == 3


def test_W6_an_older_kitap_stamps_nothing(tmp_path, monkeypatch):
    """A kitap from before the flag prints text. A text is never taken for "no problem". The build is made once
    for the work as it stands and not again in every round: its line is kept, the check fails with it, and the
    task is held. A new run of the launcher asks once more."""
    book = Book(tmp_path, monkeypatch)
    book.kitap_finds("ok\n")
    rounds = book.rounds("cloudflare", "tr")
    final = rounds.go()
    line = (f"kitap i18n tr --story {STORY} --check --json gave no list of problems as JSON (ok): the book's kitap "
            "is older than the flag --json")
    assert rounds.ran.count("check-translation-tr") == 1 and final["check-translation-tr"] == "FAILED"
    assert rounds.last["check-translation-tr"][1] == line
    assert rounds.waits == {"check-translation-tr": f"its gate NotFailedAsItStands refuses the run: {line}"}
    assert not any(status == "ERROR" for status, _, _ in rounds.last.values())
    assert rounds.last["stamp-tr"][:2] == ("BLOCKED", "waits for kitap's check of tr as it stands")
    assert book.commands() == [f"i18n tr --story {STORY} --check --json"]
    assert rounds.ending().startswith("waits: 2 tasks of the translation are not completed")
    rounds.close()
    again = book.rounds("cloudflare", "tr")
    again.go()
    assert book.commands() == [f"i18n tr --story {STORY} --check --json"] * 2 and again.started == []


def test_W6_a_stamp_that_fails_is_not_run_in_every_round(tmp_path, monkeypatch):
    book = Book(tmp_path, monkeypatch)
    (book.root / ".fake").mkdir()
    (book.root / ".fake" / "no-stamp").write_text("")
    rounds = book.rounds("cloudflare", "tr")
    final = rounds.go()
    line = f"kitap i18n tr --story {STORY} --stamp ended with 1: the store has no upload of the story"
    assert rounds.ran.count("stamp-tr") == 1 and final["stamp-tr"] == "FAILED" and rounds.last["stamp-tr"][1] == line
    assert rounds.waits == {"stamp-tr": f"its gate NotFailedAsItStands refuses the run: {line}"}
    assert len(book.record("tr")) == 3 and not book.unit().settled("tr")
    rounds.close()
    (book.root / ".fake" / "no-stamp").unlink()
    again = book.rounds("cloudflare", "tr")
    assert set(model_side(again.go()).values()) <= DONE and book.unit().settled("tr")
    assert again.started == [] and len(book.calls) == 3


def test_L34_the_reviewer_reads_the_record(tmp_path, monkeypatch):
    """The reviewer's signal names what the checks found in each text a model wrote, with its block."""
    book = Book(tmp_path, monkeypatch)
    book.answer = lambda english: english.replace("[Sedan](@sedan)", "Sedan").replace(
        "[Metz](@metz)", "[Metz](@metz) of [Lorraine](@lorraine)")
    (book.root / "agents").mkdir()
    (book.root / "agents" / "translation-reviewer.md").write_text("# This book's rules\n")
    rounds = book.rounds("cloudflare", "tr", agents={**AGENTS, "translation-reviewer": idle})
    rounds.go()
    status, message, context = rounds.last["review-translation-tr"]
    assert status == "ACTION REQUIRED" and message == "the work is not reviewed as it stands"
    assert context["task"] == "review" and context["drafted_by_a_model"] == 3
    assert context["records"] == [f"content/{STORY}/i18n/machine/tr.yaml"]
    assert context["instructions"].endswith("lisan/agents/review.md")
    assert context["guide"] == "node_modules/@openbooknetwork/kitap/agents/translation-reviewer.md"
    assert context["book_rules"] == "agents/translation-reviewer.md"
    first = context["read_first"]
    assert first[f"content/{STORY}/pages/010-rhine/020-sedan/text/tr.md"]["faults"] == ["block 1: link dropped: @sedan"]
    assert first[f"content/{STORY}/pages/010-rhine/010-metz/text/tr.md"]["repairs"] == [
        "block 1: removed invented link [Lorraine](@lorraine)"]
    assert f"content/{STORY}/pages/020-paris/text/tr.md" not in first
    assert len(book.calls) == 4


def test_L34_the_reviewer_is_told_of_a_draft_somebody_edited(tmp_path, monkeypatch):
    book = Book(tmp_path, monkeypatch)
    rounds = book.rounds("cloudflare", "tr", agents={**AGENTS, "translation-reviewer": idle})
    rounds.go()
    english = book.folder / "pages" / "020-paris" / "text" / "en.md"
    english.write_text(english.read_text() + "\nThe siege ended in January.\n")
    book.text("paris", "tr").write_text("@image paris-walls\n\nSehir bir kis boyunca surlarini tuttu.\n")
    rounds.check()
    assert rounds.last["review-translation-tr"][2]["english_changed_since_the_draft"] == [
        f"content/{STORY}/pages/020-paris/text/tr.md"]
    assert len(book.calls) == 3


def test_L35_links_hold_reads_the_page(tmp_path, monkeypatch):
    """On the disk a text is read as a page: a link a reviewer moved to another paragraph is no fault, and a
    link that is gone is one."""
    book = Book(tmp_path, monkeypatch)
    rounds = book.rounds("cloudflare", "tr")
    while "translation-reviewer-tr" not in rounds.started:
        rounds.round()
    moved = "## The siege of Metz\n\nThe army reached the town of [Metz](@metz). It waited there.\n"
    book.text("metz", "tr").write_text(moved)
    assert constraints.link_lines([book.unit()], "tr", lambda unit: Cutter) == []
    from lisan import links
    assert links.check_draft(PAGES["010-rhine/010-metz"], moved, cut=Cutter.cut, lang="tr")["faults"]
    without_the_link(book)
    assert constraints.link_lines([book.unit()], "tr", lambda unit: Cutter) == [
        f"content/{STORY}/pages/010-rhine/010-metz/text/tr.md: link dropped: @metz"]


# What the review of phase 2a found ------------------------------------------------------------------------------

def test_W9_a_kitap_that_prints_its_environment_gives_no_token_away(tmp_path, monkeypatch, caplog):
    """kitap's build runs the book's own engine and packages. The stand-in prints every variable it was given
    and fails: the line reaches the kept answer, the log and the task's message, and the token is in none."""
    book = Book(tmp_path, monkeypatch)
    (book.root / ".fake").mkdir()
    (book.root / ".fake" / "print-env").write_text("")
    monkeypatch.setenv("LISAN_TEST_MARK", "seen")
    rounds = book.rounds("cloudflare", "tr")
    final = rounds.go()
    assert final["check-translation-tr"] == "FAILED"
    assert "gave no list of problems" in rounds.last["check-translation-tr"][1]
    kept = (book.root / ".cache" / "lisan" / "check" / STORY / "tr.json").read_text()
    assert "failed" in kept
    said = json.dumps([rounds.last, rounds.waits, book.logged], default=str) + caplog.text
    assert TOKEN not in said and cloudflare.TOKEN_VARIABLE not in said.replace(tasks.NO_TOKEN, "")
    for file in (file for file in tmp_path.rglob("*") if file.is_file()):
        assert TOKEN.encode() not in file.read_bytes(), file


def test_W2_a_stop_hands_nothing_to_an_agent_in_a_later_run(tmp_path, monkeypatch):
    """After a stop, the same story run with an agent as the source: the record on the disk says the language
    was given to a model, so its missing texts go to no translator. Also where the stop came before the
    language's first text, and for a language the stopped run named and never reached."""
    for at, room in enumerate(({"tr": 1}, {}, {"tr": 3})):
        book = Book(tmp_path / str(at), monkeypatch, used=10000)
        if room:
            book.room_for(**room)
        first = book.rounds("cloudflare", "tr", "de")
        first.go()
        first.close()
        left = 3 - room.get("tr", 0)
        assert first.said.startswith(STOPPED) and len(book.unit().missing("tr")) == left
        for languages in (["tr"], ["de"], ["tr", "de"])[0 if left else 1:]:
            lang = "de" if languages == ["de"] or not left else "tr"
            rounds = book.rounds("claude", *languages)
            final = rounds.go()
            line = f"{lang} was given to a model: {3 if lang == 'de' else left} texts are left for it"
            assert rounds.started == [] and rounds.ran == [] and book.languages() == ["en"], (room, languages)
            assert set(final.values()) <= {"BLOCKED", "SKIPPED"}
            assert rounds.last[f"translate-pages-strings-claude-{languages[-1]}"][:2] == ("BLOCKED", line)
            assert rounds.ending().startswith("waits: ")
            rounds.close()
    # tr was drafted whole by the model: what is left of it is an agent's work with either source
    rounds = book.rounds("claude", "tr")
    assert set(rounds.go().values()) <= DONE and book.unit().settled("tr") and len(book.calls) == 3


def test_W2_no_name_is_looked_for_after_a_stop(tmp_path, monkeypatch):
    """Stopped in the second language, and a name of the first one lacks after that: its finder is not asked.
    Its language has nothing left for the model, so only the stop holds it."""
    book = Book(tmp_path, monkeypatch, names=True)
    rounds, _ = stopped_in_the_second_language(book)
    (book.folder / "names" / "tr").unlink()
    rounds.ask = False
    rounds.asked = {}
    starts = list(rounds.started)
    for _ in range(3):
        rounds.round()
    assert rounds.last["find-name-forms-tr"][:2] == ("BLOCKED", STOPPED) and rounds.started == starts


def test_W2_a_review_does_not_begin_after_a_stop(tmp_path, monkeypatch):
    """The first language is drafted, listed, and its strings are written when the stop comes in the second:
    its review is held by the stop itself. Winslow holds a review whose producer is blocked, and the strings
    are blocked by the stop too, so the review's own gate shows only where the strings task does not carry
    it: as in a book that wrote its own."""
    monkeypatch.setattr(tasks.TranslateStringsClaudeTask, "checkability_constraints", constraints.RunAllowed)
    book = Book(tmp_path, monkeypatch)
    book.unit().list_language("tr")
    catalogue = book.folder / "i18n" / "tr.yaml"
    catalogue.parent.mkdir(parents=True)
    catalogue.write_text('title: "Kusatma"\n')
    book.room_for(tr=3, de=1)
    rounds = book.rounds("cloudflare", "tr", "de", agents={**AGENTS, "translation-reviewer": idle})
    rounds.ask = False
    while "translate-pages-cloudflare-de" not in rounds.ran:
        rounds.round()
    rounds.asked = {}
    rounds.started.clear()
    for _ in range(2):
        rounds.round()
    assert rounds.last["review-translation-tr"][:2] == ("BLOCKED", STOPPED) and rounds.started == []


def test_W2_a_second_language_whose_texts_all_failed_stops_the_run(tmp_path, monkeypatch):
    book = Book(tmp_path, monkeypatch)
    book.fails = lambda english: failing(500) if len(book.calls) > 3 else None
    rounds = book.rounds("cloudflare", "tr", "de", agents={**AGENTS, "translator": idle})
    rounds.ask = False
    for _ in range(6):
        rounds.round()
    assert len(book.unit().missing("tr")) == 0 and len(book.unit().missing("de")) == 3 and len(book.calls) == 6
    why = "every text of de that is left failed: a failed text waits for a new run of the launcher"
    assert rounds.last["list-language-tr"][:3] == ("BLOCKED", STOPPED, {"why": why})
    assert launch.before_agents(book.root, STORY, "cloudflare", ["tr", "de"]) == f"{STOPPED}: {why}"
    assert rounds.started == []


def test_W22_a_failed_text_costs_one_try_however_long_the_launcher_lives(tmp_path, monkeypatch):
    """A book's launcher runs every FAILED task that nothing holds, in every round, for hours. A text that
    failed is sent once: while the card lives, and also when it is gone. A new run of the launcher sends it
    once more and says so."""
    book = Book(tmp_path, monkeypatch)
    book.fails = lambda english: failing(500) if "Sedan" in english else None
    rounds = book.rounds("cloudflare", "tr")
    for _ in range(8):
        rounds.round()
    assert len(book.calls) == 3 and rounds.ran.count("translate-pages-cloudflare-tr") == 1 and rounds.started == []
    assert "1 texts of tr failed and are not sent again" in rounds.waits["translate-pages-cloudflare-tr"]
    # the card is gone, as after a timer that died or a launcher started in another folder
    rounds.close()
    for _ in range(4):
        rounds.round()
    assert len(book.calls) == 3 and rounds.ran.count("translate-pages-cloudflare-tr") == 1
    draft_task = rounds.tasks()["translate-pages-cloudflare-tr"]
    draft_task.run()
    assert len(book.calls) == 3, "also a run that no gate was asked for sends nothing"
    again = book.rounds("cloudflare", "tr")
    for _ in range(4):
        again.round()
    assert len(book.calls) == 4 and again.ran.count("translate-pages-cloudflare-tr") == 1
    assert ("1 texts of tr that failed in an earlier run are sent again: this is a new run of the launcher"
            in book.logged)


def test_W14_a_stamped_language_whose_english_moved_is_brought_up_to_date_first(tmp_path, monkeypatch):
    """kitap's stamp writes a language's stamps again from the English as it is now. A run that added one
    page to such a language would mark every old page as up to date. With either source it is refused."""
    for source, options in (("cloudflare", {"into_stamped": True}), ("claude", {})):
        book = Book(tmp_path / source, monkeypatch)
        book.write("tr", ["metz", "sedan"])
        book.stamps("tr", ["metz", "sedan"])
        english = book.folder / "pages" / "010-rhine" / "010-metz" / "text" / "en.md"
        english.write_text(english.read_text() + "\nThe siege ended in October.\n")
        rounds = book.rounds(source, "tr", **options)
        final = rounds.go()
        assert set(final.values()) <= {"BLOCKED", "SKIPPED"} and rounds.started == [] and rounds.ran == []
        assert rounds.last["stamp-tr"][1] == ("tr has 1 texts whose English changed since their stamp, the first "
                                              "is content/a-story/pages/010-rhine/010-metz/text/en.md: that "
                                              "update comes first")
        assert book.calls == [] and book.commands() == []


def test_W18_the_storys_own_language_is_not_translated_into(tmp_path, monkeypatch):
    book = Book(tmp_path, monkeypatch)
    rounds = book.rounds("claude", "en", "tr")
    final = rounds.go()
    assert set(final.values()) == {"BLOCKED", "SKIPPED"} and rounds.started == []
    assert rounds.last["translate-pages-strings-claude-tr"][1] == "en is the language the story is written in: nothing is translated into it"


def test_W20_a_run_that_is_refused_ends_with_a_line_that_starts_with_waits(tmp_path, monkeypatch):
    """Every task is BLOCKED and none is FAILED, so a launcher would print neither `waits:` nor `stuck:`,
    the words its overseer is bound by. lisan gives the launcher its last line."""
    book = Book(tmp_path, monkeypatch)
    rounds = book.rounds("cloudflare", "tr", "fr")
    rounds.go()
    assert rounds.ending() == ("waits: 13 tasks of the translation are not completed, and nothing is started for "
                               "them: the first is read-budget: no model is routed for fr")
    done = Book(tmp_path / "done", monkeypatch)
    rounds = done.rounds("cloudflare", "tr")
    rounds.go()
    assert rounds.ending() is None
    assert launch.last_line({"a": ("COMPLETED_PREVIOUSLY", None), "b": ("SKIPPED", None)}) is None
    assert launch.last_line({"a": ("BLOCKED", None)}).endswith("the first is a: it says no more")


def test_a_review_waits_until_the_work_is_quiet(tmp_path, monkeypatch):
    """The reviewer starts when the language's files have stood for two minutes: a translator that still
    works in them, at its last checks, and a reviewer would undo each other."""
    book = Book(tmp_path, monkeypatch)
    monkeypatch.setattr(constraints, "QUIET", 120)
    later = [0]
    monkeypatch.setattr(doors, "now", lambda: time.time() + later[0])
    rounds = book.rounds("cloudflare", "tr")
    for _ in range(6):
        rounds.round()
    assert rounds.started == ["translator-tr"]
    status, message, context = rounds.last["review-translation-tr"]
    assert status == "BLOCKED" and "its review waits until it has stood for 2 minutes" in message
    assert 100 < context["quiet_in"] <= 121
    later[0] += 60
    # the translator writes once more: the wait starts again
    (book.folder / "i18n" / "tr.yaml").write_text('title: "Kusatma"\nlede: "Bir kis"\n')
    os.utime(book.folder / "i18n" / "tr.yaml", (doors.now(), doors.now()))
    later[0] += 100
    rounds.round()
    assert rounds.last["review-translation-tr"][0] == "BLOCKED" and rounds.started == ["translator-tr"]
    later[0] += 30
    final = rounds.go()
    assert rounds.started == ["translator-tr", "translation-reviewer-tr"]
    assert set(model_side(final).values()) <= DONE


def test_one_check_of_every_task_reads_a_language_once(tmp_path, monkeypatch):
    """What the gates read is read once for a batch. Read for each gate of each task it grows with the square
    of the languages: 21 languages of 45 pages took over a minute for one check."""
    reads = {}
    for count in (2, 6):
        languages = ["tr", "de", "fr", "es", "it", "pt"][:count]
        for lang in languages:
            monkeypatch.setitem(models.ROUTES, lang, "gemma-4")
        book = Book(tmp_path / str(count), monkeypatch)
        rounds = book.rounds("cloudflare", *languages)
        rounds.round()
        rounds.round()
        assert not book.unit().missing("tr")
        seen, real = [0, 0], (StoryPages.texts, draft._todo)
        monkeypatch.setattr(StoryPages, "texts", lambda unit: seen.__setitem__(0, seen[0] + 1) or real[0](unit))
        monkeypatch.setattr(draft, "_todo", lambda *a, **k: seen.__setitem__(1, seen[1] + 1) or real[1](*a, **k))
        rounds.check()
        reads[count] = seen
        monkeypatch.setattr(StoryPages, "texts", real[0])
        monkeypatch.setattr(draft, "_todo", real[1])
    # three times the languages, at most three times the reads, and a few for what is asked once for a run
    assert reads[6][0] <= 3 * reads[2][0] + 10 and reads[6][1] <= 3 * reads[2][1] + 4, reads
    assert reads[6][1] <= 2 * 6 + 2, reads


def test_a_run_reads_the_disk_again(tmp_path, monkeypatch):
    """What was read for a batch is forgotten around every run in it: in one batch a draft writes texts, and
    the tasks checked after it answer for the disk as the run left it."""
    book = Book(tmp_path, monkeypatch)
    rounds = book.rounds("cloudflare", "tr")
    rounds.round()
    rounds.recheck = False
    rounds.round()
    # the check that follows the draft's run in its own batch saw the texts it wrote
    assert rounds.last["translate-pages-cloudflare-tr"][0] == "COMPLETED" and len(book.calls) == 3


def test_W23_a_record_line_that_is_no_object_blocks_and_raises_nothing(tmp_path, monkeypatch):
    for at, line in enumerate(("- 5", "- null", '- {"failed": "x"}')):
        book = Book(tmp_path / str(at), monkeypatch)
        rounds = book.rounds("cloudflare", "tr", agents={**AGENTS, "translation-reviewer": idle})
        rounds.go()
        with record.file_of(book.folder, "tr").open("a") as file:
            file.write(f"{line}\n")
        rounds.asked = {}
        rounds.round()
        assert not any(status == "ERROR" for status, _, _ in rounds.last.values())
        assert rounds.last["review-translation-tr"][0] == "BLOCKED"
        assert "tr.yaml: line 4 names no text" in json.dumps([m for _, m, _ in rounds.last.values()])
        assert "line 4 names no text" in launch.before_agents(book.root, STORY, "cloudflare", ["tr"])


def test_the_chain_is_ordered_by_the_disk(tmp_path, monkeypatch):
    """What each task waits for, said by its own line, at the first check of a run."""
    book = Book(tmp_path, monkeypatch)
    rounds = book.rounds("cloudflare", "tr")
    rounds.round()
    assert rounds.ran == ["read-budget"]
    rounds.check()
    assert rounds.last["list-language-tr"][:2] == ("BLOCKED", "3 texts of tr are not drafted yet")
    assert rounds.last["translate-strings-claude-tr"][:2] == ("BLOCKED", "3 texts of tr are not drafted yet")
    assert rounds.last["check-translation-tr"][:2] == ("BLOCKED", "waits for the review of tr to pass")
    assert rounds.last["stamp-tr"][:2] == ("BLOCKED", "waits for the review of tr to pass")
    assert book.languages() == ["en"] and book.commands() == []


def test_no_review_at_all_is_no_review_that_passed():
    class Seen:
        def __init__(self, states, settled=False):
            self.states, self.done = states, settled

        def review_states(self):
            return self.states

        def settled(self):
            return self.done

    class State:
        def __init__(self, state):
            self.state = state

    from winslow.review import ReviewState
    passed, asked = State(ReviewState.PASSED), State(ReviewState.REVIEW)
    assert constraints.review_passed([Seen([passed])]) and constraints.review_passed([Seen([passed]), Seen([passed])])
    assert not constraints.review_passed([]) and not constraints.review_passed([Seen([])])
    # a reviewer whose work was stamped before the session has nothing to read, and holds no other up
    assert constraints.review_passed([Seen([], settled=True), Seen([passed])])
    assert not constraints.review_passed([Seen([], settled=True), Seen([asked])])
    # a unit of pages and a unit of entries: the stamp waits for the reviewer of each
    assert not constraints.review_passed([Seen([passed]), Seen([asked])])
    assert not constraints.review_passed([Seen([passed]), Seen([])])


def test_the_tasks_that_build_or_pay_run_one_at_a_time():
    """One language is drafted at a time, so a stop leaves whole languages; and kitap's builds and the edit of
    story.yaml never run side by side."""
    for kind in (tasks.TranslatePagesCloudflareTask, tasks.ListLanguageTask, tasks.CheckTranslationTask,
                 tasks.StampTask):
        assert kind.can_run_parallel is False, kind.__name__


def test_W12_a_name_finder_waits_until_its_language_can_be_drafted_today(tmp_path, monkeypatch):
    """No agent is paid for a language whose texts cannot follow: the finder of the second language starts
    when the first is drafted, and not while the day has no room for its first text."""
    book = Book(tmp_path, monkeypatch, names=True)
    book.room_for(tr=3)
    rounds = book.rounds("cloudflare", "tr", "de")
    rounds.round()
    assert rounds.started == ["name-finder-tr"]
    assert rounds.last["find-name-forms-de"][:2] == ("BLOCKED", "tr is drafted first")
    rounds.ask = False
    for _ in range(4):
        rounds.round()
    assert not book.unit().missing("tr") and rounds.started == ["name-finder-tr"]
    assert rounds.last["find-name-forms-de"][0] == "BLOCKED"


# What the review of phase 2b found ------------------------------------------------------------------------------

def test_W24_a_story_whose_names_are_not_known_asks_no_name_finder(tmp_path, monkeypatch):
    """A book's unit raises where it cannot know the story's names. Each task that waits for the names is then
    blocked with the unit's line, the finder's own too: a line counted as one name would start a finder that
    has no name to look up, and may write only the names file."""
    line = "the story has no list of its names"

    def unknown(unit, lang):
        raise LookupError(line)

    for source in ("cloudflare", "claude"):
        book = Book(tmp_path / source, monkeypatch, names=True)
        monkeypatch.setattr(StoryPages, "names_lacking", unknown)
        rounds = book.rounds(source, "tr")
        for _ in range(3):
            rounds.round()
        assert rounds.last["find-name-forms-tr"][:2] == ("BLOCKED", line), source
        assert rounds.started == [] and book.calls == [], source
        assert not any(status in ("ERROR", "ACTION REQUIRED") for status, _, _ in rounds.last.values()), source
        assert rounds.ending().startswith("waits: "), source
