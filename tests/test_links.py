"""Rows L1 to L19, L30 and L32 of the parity checklist: the link check, the one repair and the choice between a
first answer and its retry. The strings are cut from the drafts of the matrix of 24 December 2026."""

from functools import partial

import pytest

from helpers import Cutter, cut
from lisan import links
from lisan.__main__ import main

EN = "The invaders take [Longwy](@valmy-longwy) on 23 August and [Verdun](@valmy-verdun) on 2 September."
PLAIN = "Kellermann marches the Army of the Centre from Metz, widely regarded as the best in Europe."
TWICE = "From [Paris](@x) to Lyon and back to [Paris](@x)."
WRAPPED = ("General [Martín Perfecto de\nCos](@alamo-the-first-rush-cos) leads the first column, and Colonel "
           "[José María\nRomero](@alamo-the-first-rush-romero) the third.")

settle = partial(links.settle, cut=cut)
check_block = partial(links.check_block, cut=cut)
check_draft = partial(links.check_draft, cut=cut)
check_page = partial(links.check_page, cut=cut)
retry_block = partial(links.retry_block, cut=cut)


def said(result, key="faults"):
    return [links.say(item) for item in result[key]]


def test_L1_an_invented_link():
    got = settle(EN, "Ils prennent [Longwy](@valmy-longwy) et [Verdun](@valmy-verdun) par l’[Argonne](@argonne).")
    assert got["text"] == "Ils prennent [Longwy](@valmy-longwy) et [Verdun](@valmy-verdun) par l’Argonne."
    assert got["faults"] == []
    assert said(got, "repairs") == ["removed invented link [Argonne](@argonne)"]
    got = settle(EN, "[布伦瑞克](@id)的军队占领[隆维](@valmy-longwy)和[凡尔登](@valmy-verdun)。")
    assert got["text"] == "布伦瑞克的军队占领[隆维](@valmy-longwy)和[凡尔登](@valmy-verdun)。"
    assert got["faults"] == []
    # an empty id, an image's id, and a real id of another block
    assert settle(PLAIN, "yang terbaik di [Eropa](@).")["text"] == "yang terbaik di Eropa."
    assert settle(PLAIN, "mit der [Armée du Centre](@valmy-dumouriez-77b2a3)")["text"] == "mit der Armée du Centre"
    assert settle(PLAIN, "la migliore d’[Europa](@valmy-longwy).") == {
        "text": "la migliore d’Europa.", "faults": [], "notes": [],
        "repairs": [{"kind": "removed", "text": "[Europa](@valmy-longwy)"}]}


def test_L2_a_broken_form_is_not_mended():
    russian = "берут [Лонгви](@valmy-longwy) и [Верден](@valmy-verdun) и движутся к [Парижу] через перевалы"
    got = settle(EN, russian)
    assert got["text"] == russian
    assert said(got) == ["link malformed: [Парижу]"]
    got = settle(EN, "[Longwy] (@valmy-longwy) と［ヴェルダン］（@valmy-verdun）")
    assert got["repairs"] == []
    assert said(got) == ["link malformed: [Longwy] (@valmy-longwy)", "link malformed: ［ヴェルダン］（@valmy-verdun）"]
    assert said(settle(EN, "Longwy(@valmy-longwy) and [Verdun](@valmy-verdun)")) == [
        "link dropped: @valmy-longwy", "link malformed: (@valmy-longwy)"]
    assert [link["raw"] for link in links.loose_links("[a [b](@x)")] == ["[b](@x)"]
    assert said(settle("[b](@x)", "[a [b](@x)")) == ["link malformed: ["]
    assert said(settle("[b](@x)", "[](@x)")) == ["link malformed: [](@x)"]
    # a broken form with an id the English does not hold is left as it stands, and named
    loose = settle(PLAIN, "la migliore d’[Europa] (@europe).")
    assert loose["text"] == "la migliore d’[Europa] (@europe)."
    assert said(loose) == ["link invented: [Europa] (@europe)"]


def test_L3_the_repair_never_removes_a_held_id():
    # an English link the check cannot read: its text holds brackets
    english = "They take [the [old] fort](@fort) at dawn."
    assert links.loose_links(english) == []
    assert links.repair_links(english, "Tomam [o forte](@fort) ao amanhecer.") == {
        "text": "Tomam [o forte](@fort) ao amanhecer.", "repairs": []}


@pytest.mark.parametrize("english", [
    "See [the fort](@fort. Then rest.",          # the closing mark is missing, and a full stop follows the id
    "See [the fort](@fort, then rest.",
    "See [the fort](@fort; then rest.",
    "See the fort (@fort) and rest.",            # no link at all, the id alone
    "See [the fort] (@fort) and rest.",
    "See [the fort](＠fort) and rest.",           # a full-width mark
    "See [the fort](@fort\nand rest.",
    "See [the [old] fort](@fort) and rest.",
    "See @fort.",
])
def test_L3_an_id_the_english_names_in_any_form_is_never_removed(english):
    answer = "Veja [o forte](@fort). Depois descanse."
    assert links.repair_links(english, answer) == {"text": answer, "repairs": []}
    # an id the English does not name is removed as before
    assert links.repair_links(english, "Veja [o forte](@wall).")["text"] == "Veja o forte."


def test_L4_a_spoiled_id():
    got = settle(EN, "আক্রমণকারীরা [লংউই](@valmy-longwy) এবং [ভারদুন](@valmy-verdুন) দখল করে।")
    assert got["text"] == "আক্রমণকারীরা [লংউই](@valmy-longwy) এবং ভারদুন দখল করে।"
    assert said(got) == ["link dropped: @valmy-verdun"]


def test_L5_a_dropped_link_for_each_copy():
    korean = "침략자들은 8월 23일 롱위를 점령하고 9월 2일 베르됭을 점령한다."
    assert said(settle(EN, korean)) == ["link dropped: @valmy-longwy", "link dropped: @valmy-verdun"]
    assert said(settle(TWICE, "De [Paris](@x) à Lyon et retour à Paris.")) == ["link dropped: @x"]
    assert said(settle(TWICE, "De Paris à Lyon et retour à Paris.")) == ["link dropped: @x", "link dropped: @x"]
    assert said(settle(TWICE, "[Paris](@x), [Paris](@x), [Paris](@x).")) == ["link repeated: @x"]


def test_L6_no_copy_of_a_repeated_id_is_chosen():
    russian = "из [армии Конде](@valmy-longwy). Захватчики берут [Лонгви](@valmy-longwy) и [Верден](@valmy-verdun)."
    got = settle(EN, russian)
    assert got["text"] == russian and got["repairs"] == []
    assert said(got) == ["link repeated: @valmy-longwy"]
    ukrainian = "[Армії Конде](@valmy-longwy) [Лонгві](@valmy-longwy) [Верден](@valmy-verdun) [Аргонн](@valmy-longwy)"
    assert said(settle(EN, ukrainian)) == ["link repeated: @valmy-longwy", "link repeated: @valmy-longwy"]
    turkish = "[Longwy’yi](@valmy-longwy) ve [Verdun’u](@valmy-verdun) alır. [Verdun](@valmy-verdun)’un düşüşü"
    got = settle(EN, turkish)
    assert got["text"] == turkish
    assert said(got) == ["link repeated: @valmy-verdun"]


def test_L7_a_link_over_a_line():
    assert all(link["strict"] for link in links.loose_links(WRAPPED))
    for answer in (WRAPPED, WRAPPED.replace("\n", " ")):
        assert settle(WRAPPED, answer) == {"text": answer, "repairs": [], "faults": [], "notes": []}
    page = f"{WRAPPED}\n\n{PLAIN}\n"
    assert check_page(page, page) == {"faults": [], "notes": []}
    assert check_page(page, page.replace("de\nCos", "de Cos")) == {"faults": [], "notes": []}
    # never over a blank line: that is another block
    assert links.loose_links("[a\n\nb](@x)") == []
    assert links.say({"kind": "malformed", "text": "[a\nb] (@x)"}) == "link malformed: [a b] (@x)"


def test_L8_a_missing_closing_mark():
    answer = "Ils prennent [Longwy](@valmy-longwy et puis [Verdun](@valmy-verdun)."
    got = settle(EN, answer)
    assert got["text"] == answer and got["repairs"] == []
    assert said(got) == ["link dropped: @valmy-longwy", "link malformed: (@valmy-longwy", "link malformed: [Longwy]"]
    tight = settle(EN, "[Longwy](@valmy-longwy [Verdun](@valmy-verdun)")
    assert tight["text"] == "[Longwy](@valmy-longwy [Verdun](@valmy-verdun)"
    assert "link malformed: [Longwy]" in said(tight)


def test_L9_a_link_around_a_link():
    got = settle(PLAIN, "Ils prennent [le [Metz](@metz) fort](@fort).")
    assert got["text"] == "Ils prennent le Metz fort."
    assert got["faults"] == []


def test_L10_a_block_that_came_back_as_several():
    spanish = "Kellermann marcha con el Ejército del Centro desde Metz.\n\n@image \n\nSe corrige a: \nKellermann marcha"
    assert said(settle(PLAIN, spanish)) == ["block split: 3 blocks for 1"]
    # the blank line has spaces in it
    persian = "دوموریه برنامه‌اش را رها می‌کند.  \n  \nکلرمان ارتش مرکز را از متس به راه می‌اندازد."
    assert said(settle(PLAIN, persian)) == ["block split: 2 blocks for 1"]


def test_L11_latin_letters_are_a_note():
    japanese = "侵略軍は8月23日に[Longwy](@valmy-longwy)を、9月2日に[Verdun](@valmy-verdun)を占領し"
    got = settle(EN, japanese, lang="ja")
    assert got["faults"] == []
    assert said(got, "notes") == ["link text in Latin letters: [Longwy](@valmy-longwy)",
                                  "link text in Latin letters: [Verdun](@valmy-verdun)"]
    assert settle(EN, "Sie nehmen [Longwy](@valmy-longwy) und [Verdun](@valmy-verdun).", lang="de")["notes"] == []
    assert settle(EN, "[ロンウィ](@valmy-longwy)と[ヴェルダン](@valmy-verdun)", lang="ja")["notes"] == []
    # a language the table does not know is taken as Latin: nothing is said
    assert settle(EN, japanese, lang="xx")["notes"] == []


def test_L12_the_check_alone_changes_nothing():
    answer = "[Longwy](@valmy-longwy), [Verdun](@valmy-verdun), [Argonne](@argonne)"
    got = check_block(EN, answer)
    assert said(got) == ["link invented: [Argonne](@argonne)"]
    assert "text" not in got and "repairs" not in got


def test_L13_a_draft_block_for_block():
    english = f"{EN}\n\n@image a-1\n\n{PLAIN}"
    first = "Tomam Longwy e [Verdun](@valmy-verdun)."
    got = check_draft(english, f"{first}\n\n@image a-1\n\nA melhor da [Europa](@valmy-longwy).")
    assert said(got) == ["block 1: link dropped: @valmy-longwy", "block 3: link invented: [Europa](@valmy-longwy)"]
    got = check_draft(english, "Tomam Longwy e [Verdun](@valmy-verdun).\n\n@image a-1\n\nA melhor.\n\nDa Europa.")
    assert said(got) == ["block split: 4 blocks for 3", "link dropped: @valmy-longwy"]


def test_L13_an_image_line():
    assert said(check_draft("@image a-1\n\ntext", "[x](@a-1)\n\ntext")) == ["block 1: link malformed: [x](@a-1)"]
    assert check_draft("@image a-1\n\ntext", "@image a-1\n\ntexto")["faults"] == []
    assert check_block("@image a-1", "@image a-1")["faults"] == []
    assert settle("@image valmy-vernet-751360", "@image valmy-vernet-751360")["faults"] == []


def test_L14_the_count_of_the_page():
    english = f"{EN}\n\n{PLAIN}"
    moved = "Tomam Longwy e [Verdun](@valmy-verdun).\n\nDe [Longwy](@valmy-longwy), a melhor da Europa."
    got = check_page(english, moved)
    assert got["faults"] == []
    assert said(got, "notes") == ["link moved: @valmy-longwy"]
    # the same text as a draft: there a moved link is a fault of two blocks
    assert len(check_draft(english, moved)["faults"]) == 2
    got = check_page(english, "Tomam Longwy e [Verdun](@valmy-verdun).\n\nA melhor da Europa.")
    assert said(got) == ["link dropped: @valmy-longwy"] and got["notes"] == []
    got = check_page(english, "Tomam [Longwy](@valmy-longwy) e [Verdun](@valmy-verdun).")
    assert got["faults"] == [] and said(got, "notes") == ["blocks: 1 for 2"]


def test_L15_not_called_invented_on_a_page():
    got = check_page("They took 896 captured.", "Aldılar: [896 esir](@trenton-surrender-prisoners).")
    assert said(got) == ["link not in the English: [896 esir](@trenton-surrender-prisoners)"]


def test_L16_a_binding_in_the_answer_alone():
    # were the binding not skipped, its brackets would be bare ones
    assert said(settle("The judge of [b](@x).", "[b](@x) [kadısı](#kadi).")) == []
    assert said(settle("The [judge](#kadi) of [b](@x).", "[b](@x) kadısı.")) == []


def test_L17_one_retry():
    first = settle(EN, "Tomam Longwy e [Verdun](@valmy-verdun).")
    notes = []

    def better(note):
        notes.append(note)
        return {"text": "Tomam [Longwy](@valmy-longwy) e [Verdun](@valmy-verdun).", "usage": None}

    got = retry_block(EN, first, again=better, language="Portuguese", lang="pt")
    assert got["kept"] == "retry" and got["faults"] == []
    assert said(got, "notes") == ["answer of the retry kept"]
    assert len(notes) == 1 and "Tomam" not in notes[0]
    # an answer that is no better is not kept
    worse = lambda note: {"text": "Tomam [Longwy](@valmy-longwy) e Verdun.", "usage": None}
    got = retry_block(EN, first, again=worse, language="Portuguese")
    assert (got["kept"], got["text"]) == ("first", first["text"])
    # a retry that cannot be made keeps the first answer, and hands the error back
    stop = RuntimeError("the day's budget is used up")

    def refused(note):
        raise stop

    got = retry_block(EN, first, again=refused, language="Portuguese")
    assert got["text"] == first["text"] and got["stopped"] is stop
    assert said(got) == ["link dropped: @valmy-longwy"]
    assert said(got, "notes") == ["retry not made: the day's budget is used up"]
    got = retry_block(EN, first, again=refused, language="Portuguese", reason_of=lambda error: "budget")
    assert said(got, "notes") == ["retry not made: budget"]


def test_L18_a_retry_that_lost_text():
    two = "They take [Longwy](@valmy-longwy). They take [Verdun](@valmy-verdun)."
    lame = settle(two, "Tomam Longwy. Tomam [Verdun](@valmy-verdun).")
    one_sentence = lambda note: {"text": "Tomam [Longwy](@valmy-longwy) e [Verdun](@valmy-verdun).", "usage": None}
    assert retry_block(two, lame, again=one_sentence, language="Portuguese")["kept"] == "first"

    english = "Block two takes [Metz](@metz) at dawn after a long march in the rain."
    first = settle(english, "O bloco dois toma Metz ao amanhecer depois de uma longa marcha na chuva.")
    half = lambda note: {"text": "[Metz](@metz).", "usage": None}
    got = retry_block(english, first, again=half, language="Portuguese")
    assert (got["kept"], got["text"]) == ("first", first["text"])
    kept = "O bloco dois toma [Metz](@metz) ao amanhecer depois de uma longa marcha."
    whole = lambda note: {"text": kept, "usage": None}
    assert retry_block(english, first, again=whole, language="Portuguese")["kept"] == "retry"


def test_L19_the_note_of_a_retry():
    note = links.retry_note(EN, "Portuguese")
    assert "[Longwy](@valmy-longwy), [Verdun](@valmy-verdun)." in note
    assert "Portuguese" in note and "No square brackets" in note
    twice = links.retry_note("From [Paris](@x) to Lyon and back to [Paris](@x) [sic].", "French")
    assert "[Paris](@x), [Paris](@x)." in twice
    assert "No square brackets" not in twice
    assert "The paragraph has no link" in links.retry_note(PLAIN, "French")
    # a link that runs over a line is named on one
    assert "[Martín Perfecto de Cos](@alamo-the-first-rush-cos)" in links.retry_note(WRAPPED, "Spanish")


def test_L32_the_english_has_brackets():
    assert said(settle("A [sic] word and [b](@x).", "Un mot [sic] et [b](@x).")) == []
    assert said(settle("A word and [b](@x).", "Un mot [sic] et [b](@x).")) == ["link malformed: [sic]"]


def book(tmp_path):
    for page, texts in {"010-valmy": {"en": EN, "de": "Sie nehmen [Longwy](@valmy-longwy) und [Verdun](@valmy-verdun).",
                                      "tr": "[Longwy](@valmy-longwy) alınır."},
                        "020-metz": {"en": PLAIN}}.items():
        folder = tmp_path / "content" / "a-story" / "pages" / "010-first" / page / "text"
        folder.mkdir(parents=True)
        for lang, text in texts.items():
            (folder / f"{lang}.md").write_text(text + "\n")
    (tmp_path / "content" / "a-story" / "story.yaml").write_text("title: A story\n")
    return tmp_path


def command(tmp_path, capsys, *args):
    lines = []
    code = main(["links", "--root", str(book(tmp_path)), *args], blocks=Cutter(), out=lines.append)
    return code, lines, capsys.readouterr().err


def test_L30_no_silent_pass(tmp_path, capsys):
    code, lines, error = command(tmp_path / "a", capsys, "--story", "a-story", "--langs", "xx")
    assert code == 1 and "no page in xx was found" in error
    assert lines == ["checked 0 pages, 0 with a fault"]
    code, lines, error = command(tmp_path / "b", capsys, "--story", "a-story", "--langs", "de")
    assert (code, lines) == (0, ["checked 1 pages, 0 with a fault"])
    code, lines, error = command(tmp_path / "c", capsys, "--story", "a-story", "--in", str(tmp_path / "no-such-folder"))
    assert code == 1 and "no drafts of a-story" in error
    code, lines, error = command(tmp_path / "d", capsys, "--story", "no-such-story")
    assert code == 1 and 'no story "no-such-story"' in error
    code, lines, error = command(tmp_path / "e", capsys, "--story", "a-story", "--page", "metz")
    assert code == 1 and "no page was found to check" in error


def test_L14_the_command_reads_a_page_as_a_page_and_a_draft_as_a_draft(tmp_path, capsys):
    code, lines, error = command(tmp_path / "a", capsys)
    assert code == 2
    assert lines[0].endswith("010-valmy/text/tr.md: link dropped: @valmy-verdun")
    assert lines[-1] == "checked 2 pages, 1 with a fault"
    drafts = tmp_path / "drafts" / "a-story" / "010-first" / "010-valmy"
    drafts.mkdir(parents=True)
    (drafts / "pt.md").write_text("Tomam [Longwy](@valmy-longwy) e [Verdun](@valmy-verdun) e [Metz](@metz).\n")
    code, lines, error = command(tmp_path / "b", capsys, "--in", str(tmp_path / "drafts"), "--summary")
    assert code == 2
    assert lines == ["pt: pages 1, pages with a fault 1, invented 1", "checked 1 pages, 1 with a fault"]
