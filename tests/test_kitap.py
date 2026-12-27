"""blocks.mjs and its caller. The first tests give a stand-in for kitap's module, so they need Node and no
book. The rest run against a real kitap, in the book that `--root` or the variable LISAN_BOOK names, and are
skipped where neither is given:

    LISAN_BOOK=../history uv run pytest tests/test_kitap.py
"""

import json
import os
import shutil
import threading
from pathlib import Path

import pytest
import yaml

import helpers
from lisan import kitap, links
from lisan.pages import StoryPages, stories

needs_node = pytest.mark.skipif(not shutil.which("node"), reason="node is not on the PATH")
WRAPPED = "General [Martín Perfecto de\nCos](@alamo-the-first-rush-cos) leads the first column."


@pytest.fixture(scope="module")
def book(request):
    root = request.config.getoption("--root") or os.environ.get("LISAN_BOOK")
    if not root:
        pytest.skip("no book is named: give --root or LISAN_BOOK")
    root = Path(root).resolve()
    assert kitap.stamps_module(root).is_file(), f"kitap is not installed in {root}"
    return root


@pytest.fixture(scope="module")
def blocks(book):
    with kitap.Blocks(kitap.stamps_module(book)) as opened:
        yield opened


@needs_node
def test_the_caller_asks_the_module_it_is_given_and_holds_no_rule_of_its_own(tmp_path):
    module = tmp_path / "stamps.mjs"
    module.write_text("export const blocksOf = text => text.split('|');\n"
                      "export const stampOf = block => block.length;\n")
    with kitap.Blocks(module) as opened:
        assert opened.read("ab|c") == {"blocks": ["ab", "c"], "stamps": [2, 1]}
        # one process for many texts, and a line break or a mark of another script ends no line early
        assert opened.cut("a\nb\u2028c|木😀") == ["a\nb\u2028c", "木😀"]
        process = opened._process
        assert opened.stamps("abc") == [3] and opened._process is process
    assert process.poll() == 0


@needs_node
def test_the_caller_serves_threads_one_at_a_time(tmp_path):
    module = tmp_path / "stamps.mjs"
    module.write_text("export const blocksOf = text => [text];\nexport const stampOf = block => block;\n")
    wrong = []
    with kitap.Blocks(module) as opened:
        def ask(name):
            wrong.extend(1 for at in range(50) if opened.cut(f"{name}-{at}") != [f"{name}-{at}"])
        threads = [threading.Thread(target=ask, args=(name,)) for name in "abcd"]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    assert wrong == []


@needs_node
def test_a_missing_kitap_or_a_broken_one_fails_with_one_line(tmp_path, monkeypatch):
    with pytest.raises(kitap.KitapError, match="stamps.mjs is not at .*: run npm install in the book"):
        kitap.Blocks(kitap.stamps_module(tmp_path)).cut("a")
    broken = tmp_path / "stamps.mjs"
    broken.write_text("export const blocksOf = 1;\n")
    with pytest.raises(kitap.KitapError, match="blocks.mjs ended with no answer"):
        kitap.Blocks(broken).cut("a")
    monkeypatch.setattr(kitap.shutil, "which", lambda name: None)
    with pytest.raises(kitap.KitapError, match="node is not on the PATH"):
        kitap.Blocks(broken).cut("a")


@needs_node
def test_a_node_that_does_not_answer_is_ended_with_one_line(tmp_path):
    silent = tmp_path / "stamps.mjs"
    silent.write_text("export const blocksOf = text => { for (;;) {} };\nexport const stampOf = block => block;\n")
    opened = kitap.Blocks(silent, within=1)
    with pytest.raises(kitap.KitapError, match="gave no answer in 1 seconds"):
        opened.cut("a")
    # the process is ended and waited for, and the next text starts a new one
    assert opened._process is None
    silent.write_text("export const blocksOf = text => [text];\nexport const stampOf = block => block;\n")
    assert opened.cut("a") == ["a"]
    opened.close()


def test_the_path_of_kitaps_module_in_a_book():
    assert kitap.stamps_module("/a/book") == Path("/a/book/node_modules/@openbooknetwork/kitap/src/stamps.mjs")


# Against a real kitap ---------------------------------------------------------------------------------------------

# The texts that broke something before: a link text over a line break, a glossary binding, full-width marks, a
# blank line that holds spaces, and a text of spaces alone.
HARD = [
    f"{WRAPPED}\n\n@image a-1\n\nThe king was in Paris.\n",
    "The [judge](#kadi) of [the town](@town).\n\nA second block.",
    "侵略軍は［ヴェルダン］（＠valmy-verdun）を占領し。\n\n二番目。",
    "دوموریه برنامه‌اش را رها می‌کند.  \n  \nکلرمان ارتش مرکز را از متس به راه می‌اندازد.",
    "One.\n\u00a0\nTwo.\n\u3000\n\nThree.\r\n\r\nFour.",
    " \n \t\n  ",
    "",
    "\ufeffA mark of byte order.\n\n\u200bA space of no width.\n\x1f\nA unit separator.",
]


def _golden():
    cases = json.loads((Path(__file__).parent / "golden" / "links.json").read_text())
    return [*cases["pairs"], *cases["texts"]]


def test_blocks_are_kitaps_and_the_tests_cutter_agrees(blocks):
    assert blocks.cut(HARD[0]) == [WRAPPED, "@image a-1", "The king was in Paris."]
    assert blocks.cut(HARD[3]) == ["دوموریه برنامه‌اش را رها می‌کند.", "کلرمان ارتش مرکز را از متس به راه می‌اندازد."]
    assert blocks.cut(HARD[5]) == [] and blocks.cut(HARD[6]) == []
    # the unit tests cut with a cutter of their own: it must cut as kitap does, or they prove nothing
    for text in [*HARD, *(case["answer"] for case in _golden())]:
        assert helpers.cut(text) == blocks.cut(text), repr(text)


def test_a_stamp_reads_a_text_without_its_bindings_and_its_line_breaks(blocks):
    plain = blocks.stamps("The judge of [the town](@town).")
    assert blocks.stamps("The [judge](#kadi) of [the town](@town).") == plain
    assert blocks.stamps("The judge of\n[the town](@town).") == plain
    assert blocks.stamps("The judge of [the city](@town).") != plain
    assert len(plain) == 1 and len(plain[0]) == 8
    read = blocks.read(HARD[0])
    assert len(read["stamps"]) == len(read["blocks"]) == 3


def test_a_stamp_equals_the_stamp_in_a_real_stamps_file(book, blocks):
    """Every stamps file of the book. Also holds how kitap names a page in a stamps file: its folder's name
    without the number. A stamp is of one block, so a stamp of the wrong rule fits no block of any page."""
    files = [(story, file) for story in stories(book) for file in sorted((story / "i18n" / "stamps").glob("*.yaml"))]
    if not files:
        pytest.skip("no story of the book has stamps")
    ours, pages, same, known = {}, 0, 0, 0
    for story, file in files:
        stamped = yaml.safe_load(file.read_text(encoding="utf-8")).get("pages") or {}
        texts = {text.id: text for text in StoryPages(book, story.name).texts()}
        assert set(stamped) <= set(texts), f"{file}: a key is no page id"
        for id, stamps in stamped.items():
            if texts[id].source not in ours:
                ours[texts[id].source] = blocks.stamps(texts[id].source.read_text(encoding="utf-8"))
            theirs = [str(stamp) for stamp in stamps]
            pages, same = pages + 1, same + (theirs == ours[texts[id].source])
            # A page whose English changed after its stamp differs by right, in the blocks that changed.
            known += len(set(theirs) & set(ours[texts[id].source]))
    print(f"{len(files)} stamps files: {same} of {pages} pages have the stamps blocks.mjs gives")
    assert pages and same >= pages * 0.9, f"{same} of {pages} stamped pages have kitap's stamps"
    assert known


def test_L31_the_real_pages_of_a_story_pass(book, blocks):
    page = book / "content" / "napoleonic-wars" / "pages" / "020-first-coalition" / "010-valmy" / "010-valmy" / "text"
    if not page.is_dir():
        pytest.skip("the book has no napoleonic-wars")
    for lang in ("de", "ja", "ru", "tr"):
        english, own = (page / "en.md").read_text(), (page / f"{lang}.md").read_text()
        assert links.check_page(english, own, cut=blocks.cut, lang=lang) == {"faults": [], "notes": []}, lang


def test_L7_a_real_link_over_a_line(book, blocks):
    file = (book / "content" / "texas-revolution" / "pages" / "030-the-alamo" / "051-alamo-the-first-rush" / "text"
            / "en.md")
    if not file.exists():
        pytest.skip("the book has no texas-revolution")
    page = file.read_text()
    block = blocks.cut(page)[0]
    assert "[Martín Perfecto de\nCos](@alamo-the-first-rush-cos)" in block
    for answer in (block, block.replace("\n", " ")):
        assert links.settle(block, answer, cut=blocks.cut) == {"text": answer, "repairs": [], "faults": [], "notes": []}
    assert links.check_page(page, page, cut=blocks.cut) == {"faults": [], "notes": []}
