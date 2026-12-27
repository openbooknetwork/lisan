"""What a unit tells the tasks: the story's file, its catalogues, its stamps, and kitap's commands. On a small
book in a temporary folder, with a stand-in for kitap's command."""

import json

import pytest

from book import PAGES, STORY, TOKEN, Book
from helpers import Cutter
from lisan import cloudflare, constraints, kitap, record
from lisan.pages import StoryPages
from lisan.kitap import KitapError
from lisan.unit import Text, stamped, stamps_file


@pytest.fixture
def book(tmp_path, monkeypatch):
    return Book(tmp_path, monkeypatch)


def test_a_language_is_listed_in_the_authors_file_and_only_once(book):
    unit, file = book.unit(), book.folder / "story.yaml"
    assert unit.listed("en") and not unit.listed("tr")
    unit.list_language("tr")
    unit.list_language("de")
    unit.list_language("tr")
    assert file.read_text() == (f"# One story.\nid: {STORY}\nlanguages: [en, tr, de]   # as the author left it\n"
                                "default_language: en\n")
    assert unit.listed("de") and list(book.folder.glob("*.tmp")) == []


def test_a_story_file_in_another_form_is_not_rewritten(book):
    file = book.folder / "story.yaml"
    file.write_text("id: a-story\nlanguages:\n  - en\n")
    with pytest.raises(KitapError, match=r"story.yaml has no line `languages: \[...\]` to add tr to"):
        book.unit().list_language("tr")
    assert file.read_text() == "id: a-story\nlanguages:\n  - en\n"
    assert book.unit().listed("en")


def test_the_strings_lack_what_is_not_written_and_what_is_empty(book):
    unit, own = book.unit(), book.folder / "i18n" / "tr.yaml"
    assert unit.strings_lacking("tr") == [f"content/{STORY}/i18n/tr.yaml is not written"]
    own.parent.mkdir(parents=True)
    own.write_text('title: "Kusatma"\nlede: ""\nnote:\n')
    deeper = book.folder / "pages" / "020-paris" / "i18n" / "tr.yaml"
    deeper.parent.mkdir()
    deeper.write_text("caption: [half\n")
    assert unit.catalogues("tr") == [own, deeper] and unit.catalogues("de") == []
    assert unit.strings_lacking("tr") == [
        f"content/{STORY}/i18n/tr.yaml: 2 keys have no value, the first is lede",
        f"content/{STORY}/pages/020-paris/i18n/tr.yaml cannot be read as YAML"]
    own.write_text('title: "Kusatma"\n')
    deeper.write_text('caption: "Surlar"\n')
    assert unit.strings_lacking("tr") == []


def test_the_models_are_noted_once(book):
    unit, file = book.unit(), book.folder / ".plan" / "decisions.md"
    unit.note_models("tr", ["- tr: drafted by gemma"])
    unit.note_models("tr", ["- tr: drafted by gemma", "- tr: page 3 by llama"])
    assert file.read_text() == "- tr: drafted by gemma\n- tr: page 3 by llama\n"
    file.write_text("# Decisions\n\nAn older one.")
    unit.note_models("tr", ["- tr: drafted by gemma"])
    assert file.read_text() == "# Decisions\n\nAn older one.\n- tr: drafted by gemma\n"


def test_settled_reads_the_stamps_the_texts_and_the_record(book):
    unit = book.unit()
    assert stamped(book.folder, "tr") is None and not unit.settled("tr")
    book.write("tr")
    assert [text.id for text in unit.unstamped("tr")] == ["metz", "sedan", "paris"] and not unit.settled("tr")
    book.stamps("tr", ["metz", "sedan"])
    assert stamps_file(book.folder, "tr") == book.folder / "i18n" / "stamps" / "tr.yaml"
    assert stamped(book.folder, "tr") == {"metz", "sedan"}
    assert [text.id for text in unit.unstamped("tr")] == ["paris"] and not unit.settled("tr")
    book.stamps("tr")
    assert unit.settled("tr") and not unit.settled("de")
    # a changed English does not open it again: an update is a person's to start
    (book.folder / "pages" / "020-paris" / "text" / "en.md").write_text("Another text.\n")
    assert unit.settled("tr")
    # a line of the record does
    record.add(book.folder, "tr", {"text": "paris", "model": "gemma", "day": "2026-12-24", "english": [],
                                   "sha": "0", "faults": [], "notes": [], "repairs": []})
    assert [text.id for text in unit.recorded("tr")] == ["paris"] and not unit.settled("tr")


def test_a_fingerprint_changes_with_the_work_and_with_nothing_else(book):
    unit = book.unit()
    book.write("tr")
    first = unit.fingerprint("tr", Cutter.stamps)
    texts = unit.fingerprint("tr", Cutter.stamps, ("texts",))
    strings = unit.fingerprint("tr", Cutter.stamps, ("strings",))
    assert unit.fingerprint("tr", Cutter.stamps) == first and unit.fingerprint("de", Cutter.stamps) != first
    catalogue = book.folder / "i18n" / "tr.yaml"
    catalogue.parent.mkdir(parents=True)
    catalogue.write_text("title: Kusatma\n")
    assert unit.fingerprint("tr", Cutter.stamps, ("texts",)) == texts
    assert unit.fingerprint("tr", Cutter.stamps, ("strings",)) != strings
    book.text("metz", "tr").write_text(PAGES["010-rhine/010-metz"].replace("waited", "stayed"))
    assert unit.fingerprint("tr", Cutter.stamps, ("texts",)) != texts
    assert unit.fingerprint("tr", Cutter.stamps) != first


def test_kitaps_check_is_json_or_no_answer(book):
    binary = book.unit().binary
    # an unlisted language ends kitap's check with a line that is no JSON
    with pytest.raises(KitapError, match=r"gave no list of problems as JSON \(add tr to languages in story.yaml\)"):
        kitap.check(binary, "tr", STORY, book.root)
    book.unit().list_language("tr")
    book.write("tr", ["metz", "sedan"])
    gap = {"where": "pages/020-paris", "kind": "text", "line": "no text/tr.md"}
    assert kitap.check(binary, "tr", STORY, book.root) == [gap]
    problem = {"where": "pages/010-rhine/010-metz", "kind": "paragraphs", "line": "3 for 2"}
    book.kitap_finds([problem])
    assert kitap.check(binary, "tr", STORY, book.root) == [gap, problem]
    for answer in ("ok\n", "", json.dumps({"problems": []}), json.dumps(["a line"]), json.dumps([{"where": "x"}])):
        book.kitap_finds(answer)
        with pytest.raises(KitapError, match="gave no list of problems as JSON"):
            kitap.check(binary, "tr", STORY, book.root)
    with pytest.raises(KitapError, match="cannot be found: run npm install in the book"):
        kitap.check(book.root / "no-kitap", "tr", STORY, book.root)


def test_kitaps_stamp_fails_with_its_last_line(book):
    binary = book.unit().binary
    book.write("tr")
    # as the real one: an unlisted language is stamped nowhere, and the command ends well
    kitap.stamp(binary, "tr", STORY, book.root)
    assert stamped(book.folder, "tr") is None
    book.unit().list_language("tr")
    kitap.stamp(binary, "tr", STORY, book.root)
    assert stamped(book.folder, "tr") == {"metz", "sedan", "paris"}
    assert book.unit().stale("tr", Cutter.stamps) == []
    (book.root / ".fake" / "no-stamp").write_text("")
    line = f"kitap i18n tr --story {STORY} --stamp ended with 1: the store has no upload"
    with pytest.raises(KitapError, match=line):
        kitap.stamp(binary, "tr", STORY, book.root)


def test_a_command_that_does_not_end_is_ended(book):
    slow = book.root / "slow"
    slow.write_text("#!/bin/sh\nsleep 30\n")
    slow.chmod(0o755)
    with pytest.raises(KitapError, match="--check --json did not end within"):
        kitap.check(slow, "tr", STORY, book.root, within=0.2)


def test_the_versions_are_read_from_the_packages(book):
    assert kitap.versions(book.root, book.unit().binary) == {"kitap": None, "binary": None}
    package = book.root / "node_modules" / "@openbooknetwork" / "kitap"
    (package / "src").mkdir(parents=True)
    (package / "package.json").write_text('{"version": "0.15.0"}')
    (book.root / "node_modules" / ".bin" / "package.json").write_text('{"version": "0.20.1"}')
    assert kitap.versions(book.root, book.unit().binary) == {"kitap": "0.15.0", "binary": "0.20.1"}


def test_W9_kitap_and_node_get_no_token_and_what_they_print_is_filtered(book, monkeypatch):
    """Two locks. kitap's command and Node are started without the token in their environment. And a line
    they print passes the filter before it is an error: the stand-in prints the token as if it had it."""
    binary = book.unit().binary
    monkeypatch.setenv("LISAN_TEST_MARK", "seen")
    (book.root / ".fake").mkdir()
    (book.root / ".fake" / "print-env").write_text("")
    for command in (kitap.check, kitap.stamp):
        with pytest.raises(KitapError) as error:
            command(binary, "tr", STORY, book.root)
        assert TOKEN not in str(error.value) and cloudflare.TOKEN_VARIABLE not in str(error.value)
    done = kitap._run(binary, ["i18n", "tr", "--story", STORY, "--check", "--json"], book.root, 60)
    assert "LISAN_TEST_MARK=seen" in done.stderr and cloudflare.TOKEN_VARIABLE not in done.stderr
    (book.root / ".fake" / "print-env").unlink()
    (book.root / ".fake" / "says").write_text(f"Error: bad header Bearer {TOKEN}")
    for command in (kitap.check, kitap.stamp):
        with pytest.raises(KitapError, match="bad header Bearer <the token>") as error:
            command(binary, "tr", STORY, book.root)
        assert TOKEN not in str(error.value)
    # Node, as lisan.kitap starts it for the blocks
    seen = {}
    monkeypatch.setattr(kitap.subprocess, "Popen", lambda *args, **more: seen.update(more) or (_ for _ in ()).throw(
        OSError("not started")))
    module = book.root / "stamps.mjs"
    module.write_text("")
    with pytest.raises(OSError):
        kitap.Blocks(module, node="node").cut("A text.")
    assert cloudflare.TOKEN_VARIABLE not in seen["env"] and seen["env"]["LISAN_TEST_MARK"] == "seen"


def test_a_record_line_that_names_no_text_is_refused(book):
    file = record.file_of(book.folder, "tr")
    file.parent.mkdir(parents=True)
    for line in ("- 5", "- null", '- "abc"', '- {"failed": "x"}', '- {"text": 7}'):
        file.write_text(f"{line}\n")
        with pytest.raises(ValueError, match="tr.yaml: line 1 names no text"):
            record.lines(book.folder, "tr")


class TwoHomes(StoryPages):
    """A unit as a glossary's entries are: each text in a home of its own, and every id the same."""

    def texts(self):
        return [Text("text", text.source, text.source.parent.parent) for text in super().texts()]

    def held(self, lang):
        return {text: "its term has no source" for text in self.texts() if "020-paris" in str(text.home)}


def test_texts_with_one_id_in_many_homes_are_kept_apart(book):
    """Whatever is kept for a text is kept by the text, not by its id: every entry of a glossary has the id
    `text`."""
    unit = TwoHomes(book.root, STORY)
    metz, sedan, paris = unit.texts()
    assert len(unit.homes()) == 3 and {text.id for text in unit.texts()} == {"text"}
    # one held entry holds itself alone
    assert unit.missing("tr") == [metz, sedan]
    metz.target("tr").write_text(metz.source.read_text())
    sedan.target("tr").write_text(sedan.source.read_text())
    record.add(metz.home, "tr", {"text": "text", "model": "gemma", "day": "2026-12-24", "english": [],
                                 "sha": "0", "faults": ["block 1: link dropped: @metz"], "notes": [], "repairs": []})
    # a line of the record for one is no line for the other: the other was written by nobody this workflow knows
    assert list(unit.recorded("tr")) == [metz]
    assert constraints._unknown(unit, "tr") == [sedan]
    assert unit.unstamped("tr") == [metz, sedan] and unit.begun("tr")
    # the fingerprint tells the two apart, too
    first = unit.fingerprint("tr", Cutter.stamps)
    metz.target("tr").write_text(sedan.source.read_text())
    sedan.target("tr").write_text(metz.source.read_text())
    assert unit.fingerprint("tr", Cutter.stamps) != first
    for text in (metz, sedan):
        stamps = text.home / "i18n" / "stamps" / "tr.yaml"
        stamps.parent.mkdir(parents=True, exist_ok=True)
        stamps.write_text(f"pages:\n  text: [{', '.join(Cutter.stamps(text.source.read_text()))}]\n")
    assert unit.unstamped("tr") == [] and not unit.settled("tr")
    record.file_of(metz.home, "tr").unlink()
    assert unit.settled("tr") and unit.stale("tr", Cutter.stamps) == []
    sedan.source.write_text("Another English.\n")
    assert unit.stale("tr", Cutter.stamps) == [sedan]


def test_the_default_language_is_the_storys_or_the_sites(book):
    assert book.unit().default_language() == "en"
    (book.folder / "story.yaml").write_text("id: a-story\nlanguages: [de]\n")
    assert book.unit().default_language() is None
    (book.root / "site.yaml").write_text("default_language: de\n")
    assert book.unit().default_language() == "de"
