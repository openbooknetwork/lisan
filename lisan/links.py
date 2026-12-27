"""The links of a translation against the links of its English: what was dropped, repeated, invented or broken.

Code counts ids and never chooses the word that carries a link: that is a judgement of meaning. The one repair
takes a link away whose id the English block does not hold, and keeps its text.

Nothing here knows of a provider or reads a file. Each function that needs a text's blocks takes the cutter,
`cut`, as an argument: blocks are kitap's rule (lisan.kitap), and this module holds no copy of it.

The patterns are those of the Node prototype to the letter, and tests/golden holds them against its answers."""

from collections import Counter

import regex

from . import text as texts
from .languages import uses_latin
from .text import SPACE, is_copied, sentence_faults

# A link's text may run over a line, as the English of some pages is wrapped, but never over a blank line: that
# is the end of a block. Full-width marks too: a model that writes Chinese or Japanese may write the link with
# them. An id holds no bracket and no parenthesis, so that a link with its `)` missing never reaches into the
# next one.
_WORDS = r"(?:[^\[\]［］\n]|\n(?![ \t]*\n))*"
_LOOSE = regex.compile(rf"[\[［]({_WORDS})[\]］][ \t]*[(（][ \t]*[@＠]([^()（）\[\]［］\n]*)[)）]")
_BINDING = regex.compile(rf"\[({_WORDS})\]\(#[^){SPACE}]+\)")
# Closed, or cut off at the first space where its closing mark is missing.
_TARGET = regex.compile(rf"[(（][ \t]*[@＠](?:[^()（）\[\]［］\n]*[)）]|[^{SPACE}()（）\[\]［］]*)")
_PAIR = regex.compile(rf"[\[［]{_WORDS}[\]］]")
_BRACKET = regex.compile(r"[\[\]［］]")
_LETTER = regex.compile(r"\p{L}")
_OTHER_LETTER = regex.compile(r"[^\P{L}\p{Script=Latin}]")
_HAS_SPACE = regex.compile(rf"[{SPACE}]")


def loose_links(text):
    """`whole`: written as [text](@id) to the letter, the only form the repair may touch. `strict`: whole, with
    an id."""
    out = []
    for match in _LOOSE.finditer(text):
        raw, word, target = match.group(0), match.group(1), match.group(2)
        id = f"@{texts.trim(target)}"
        whole = texts.trim(word) != "" and not _HAS_SPACE.search(target) and raw == f"[{word}]({id})"
        out.append({"raw": raw, "text": word, "id": id, "whole": whole, "strict": whole and len(id) > 1})
    return out


def unbound(text):
    """A text with each word a glossary binds written plain, `[word](#id)` as `word`."""
    return _BINDING.sub(r"\1", text)


def _rest(text):
    return _BINDING.sub(" ", _LOOSE.sub(" ", text))


def _counts(links):
    return Counter(link["id"] for link in links)


def _malformed(english, translated):
    # A broken link with an id the English does not hold is named once, with the links the English does not
    # have.
    want = _counts(loose_links(english))
    out = [link["raw"] for link in loose_links(translated) if not link["strict"] and link["id"] in want]
    left = _rest(translated)
    out += [texts.trim(found) for found in _TARGET.findall(left)]
    # A text whose English has brackets of its own may keep them.
    if _BRACKET.search(_rest(english)):
        return out
    left = _TARGET.sub(" ", left)
    return out + _PAIR.findall(left) + _BRACKET.findall(_PAIR.sub(" ", left))


def _link_faults(english, translated, extra="invented"):
    """`extra` names a link the English does not hold. In a draft a model made it up; on a book's own page it
    may be a real marker that the English leaves bare."""
    links = loose_links(translated)
    want, got = _counts(loose_links(english)), _counts(links)
    faults = []
    for id, n in want.items():
        faults += [{"kind": "dropped", "id": id} for _ in range(got.get(id, 0), n)]
    for id, n in got.items():
        if id in want:
            faults += [{"kind": "repeated", "id": id} for _ in range(want[id], n)]
    faults += [{"kind": extra, "id": link["id"], "text": link["raw"]} for link in links if link["id"] not in want]
    return faults + [{"kind": "malformed", "text": found} for found in _malformed(english, translated)]


def _latin_notes(links, lang):
    if not lang or uses_latin(lang):
        return []
    return [{"kind": "latin", "id": link["id"], "text": link["raw"]} for link in links
            if _LETTER.search(link["text"]) and not _OTHER_LETTER.search(link["text"])]


def repair_links(english, answer):
    # To remove a real link is the worst this repair could do. So no pattern decides what the English names: a
    # link stays where "@" and its id stand anywhere in the English, also in a link no pattern here can read.
    def held(id):
        return id in english or f"＠{id[1:]}" in english

    repairs = []

    def unlink(match):
        link = loose_links(match.group(0))
        if not link or not link[0]["whole"] or held(link[0]["id"]):
            return match.group(0)
        repairs.append({"kind": "removed", "text": match.group(0)})
        return match.group(1)

    text, before = answer, None
    # Again until nothing goes: a link around a link leaves a whole link behind.
    while before != text:
        before = text
        text = _LOOSE.sub(unlink, text)
    return {"text": text, "repairs": repairs}


def check_block(english, translated, *, cut, lang=None):
    if is_copied(english):
        same = texts.trim(translated) == texts.trim(english)
        return {"faults": [] if same else [{"kind": "malformed", "text": translated.split("\n")[0]}], "notes": []}
    faults = _link_faults(english, translated)
    blocks = len(cut(translated))
    if blocks > 1:
        faults.append({"kind": "split", "text": f"{blocks} blocks for 1"})
    return {"faults": faults, "notes": _latin_notes(loose_links(translated), lang)}


def settle(english, answer, *, cut, lang=None):
    """The answer of a model for one block, repaired and checked."""
    if is_copied(english):
        return {"text": answer, "repairs": [], **check_block(english, answer, cut=cut)}
    repaired = repair_links(english, answer)
    return {**repaired, **check_block(english, repaired["text"], cut=cut, lang=lang)}


def retry_note(english, language):
    links = loose_links(english)
    listed = ", ".join(texts.one_line(link["raw"]) for link in links)
    return " ".join(filter(None, [
        "Your last answer broke a rule of the links. Follow it this time.",
        f"The paragraph has exactly these links: {listed}. Your answer holds each (@id) as many times as this "
        f"list does, copied letter for letter, with the link text in {language}. No other link."
        if links else "The paragraph has no link. Your answer has none.",
        "" if _BRACKET.search(_rest(english)) else "No square brackets outside these links.",
        "Your answer is one paragraph with no blank line in it, and no note of your own.",
    ]))


def _plain(text):
    return _LOOSE.sub(r"\1", text)


def retry_block(english, first, *, again, language, cut, lang=None, reason_of=str):
    """One more answer for a block with a link fault, and the better of the two.

    `again(note)` sends the block once more and returns `{"text", "usage"}`. When it raises, the first answer
    stands and the error comes back as `stopped`: the caller knows which errors end the run, and `reason_of` how
    to name one."""
    try:
        answer = again(retry_note(english, language))
    except Exception as error:
        note = {"kind": "no-retry", "text": reason_of(error)}
        return {**first, "notes": [*first["notes"], note], "kept": "first", "usage": None, "stopped": error}
    second = settle(english, answer["text"], cut=cut, lang=lang)
    lost_sentence = bool(sentence_faults(english, second["text"])) and not sentence_faults(english, first["text"])
    # Thai has no sentence count, and one sentence can lose most of its words: an answer under half as long as
    # the first has lost text, whatever its links.
    short = texts.length(_plain(second["text"])) * 2 < texts.length(_plain(first["text"]))
    if len(second["faults"]) >= len(first["faults"]) or lost_sentence or short:
        return {**first, "kept": "first", "usage": answer.get("usage")}
    # The reviewer must know which block holds a second answer.
    return {**second, "notes": [*second["notes"], {"kind": "kept"}], "kept": "retry", "usage": answer.get("usage")}


def check_draft(english_text, draft_text, *, cut, lang=None):
    """A model's draft, which is made block for block."""
    english, own = cut(english_text), cut(draft_text)
    if len(english) != len(own):
        split = {"kind": "split", "text": f"{len(own)} blocks for {len(english)}"}
        return {"faults": [split, *_link_faults(english_text, draft_text)],
                "notes": _latin_notes(loose_links(draft_text), lang)}
    faults, notes = [], []
    for at, (block, answer) in enumerate(zip(english, own), 1):
        checked = check_block(block, answer, cut=cut, lang=lang)
        faults += [{**fault, "block": at} for fault in checked["faults"]]
        notes += [{**note, "block": at} for note in checked["notes"]]
    return {"faults": faults, "notes": notes}


def check_page(english_text, translated_text, *, cut, lang=None):
    """A text as it stands in a book. The count of each id over the text is the fault, and a link in another
    paragraph than the English is a note: a translator may move one on purpose."""
    english, own = cut(english_text), cut(translated_text)
    notes = []
    if len(english) != len(own):
        notes.append({"kind": "blocks", "text": f"{len(own)} for {len(english)}"})
    else:
        want, got = _counts(loose_links(english_text)), _counts(loose_links(translated_text))
        for id, n in want.items():
            if got.get(id) != n:
                continue
            if any(_counts(loose_links(block))[id] != _counts(loose_links(answer))[id]
                   for block, answer in zip(english, own)):
                notes.append({"kind": "moved", "id": id})
    return {"faults": _link_faults(english_text, translated_text, "extra"),
            "notes": [*notes, *_latin_notes(loose_links(translated_text), lang)]}


_LINES = {
    "dropped": lambda item: f"link dropped: {item['id']}",
    "repeated": lambda item: f"link repeated: {item['id']}",
    "invented": lambda item: f"link invented: {item['text']}",
    "extra": lambda item: f"link not in the English: {item['text']}",
    "malformed": lambda item: f"link malformed: {item['text']}",
    "split": lambda item: f"block split: {item['text']}",
    "latin": lambda item: f"link text in Latin letters: {item['text']}",
    "moved": lambda item: f"link moved: {item['id']}",
    "blocks": lambda item: f"blocks: {item['text']}",
    "no-retry": lambda item: f"retry not made: {item['text']}",
    "kept": lambda item: "answer of the retry kept",
    "removed": lambda item: f"removed invented link {item['text']}",
}


def say(item):
    """On one line, also where the link found runs over two."""
    block = f"block {item['block']}: " if item.get("block") else ""
    return block + texts.one_line(_LINES[item["kind"]](item))
