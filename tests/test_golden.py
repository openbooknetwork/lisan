"""The Python port against what the Node prototype answered. tests/golden/make.mjs wrote the cases by running
the prototype itself, so a pattern that was ported wrong fails here, also where no other test names the case."""

import json
from pathlib import Path

import pytest

from helpers import cut
from lisan import budget, cloudflare, languages, links, models, text

GOLDEN = Path(__file__).parent / "golden"
LINKS, TEXT, CALL = (json.loads((GOLDEN / f"{name}.json").read_text()) for name in ("links", "text", "call"))


def case_id(case):
    return json.dumps([case.get(key) for key in ("english", "answer", "second", "source", "translated") if key in case],
                      ensure_ascii=True)[:60]


@pytest.mark.parametrize("case", LINKS["pairs"], ids=case_id)
def test_golden_a_block_and_its_answer(case):
    english, answer, lang = case["english"], case["answer"], case["lang"]
    assert links.loose_links(answer) == case["looseLinks"]
    assert links.repair_links(english, answer) == case["repairLinks"]
    assert links.check_block(english, answer, cut=cut, lang=lang) == case["checkBlock"]
    settled = links.settle(english, answer, cut=cut, lang=lang)
    assert settled == case["settle"]
    assert [links.say(item) for key in ("faults", "notes", "repairs") for item in settled[key]] == case["said"]


@pytest.mark.parametrize("case", LINKS["texts"], ids=case_id)
def test_golden_a_whole_text_as_a_draft_and_as_a_page(case):
    english, answer, lang = case["english"], case["answer"], case["lang"]
    assert links.check_draft(english, answer, cut=cut, lang=lang) == case["checkDraft"]
    assert links.check_page(english, answer, cut=cut, lang=lang) == case["checkPage"]


@pytest.mark.parametrize("case", LINKS["retries"], ids=case_id)
def test_golden_a_retry_and_its_note(case):
    english, lang, notes = case["english"], case["lang"], []

    def again(note):
        notes.append(note)
        return {"text": case["second"], "usage": None}

    first = links.settle(english, case["first"], cut=cut, lang=lang)
    kept = links.retry_block(english, first, again=again, language=case["language"], cut=cut, lang=lang)
    assert notes == [case["note"]]
    assert kept.pop("usage") is None
    assert kept == case["kept"]


@pytest.mark.parametrize("case", TEXT["sentenceFaults"], ids=case_id)
def test_golden_sentences_lost(case):
    got = text.sentence_faults(case["source"], case["translated"])
    # The line quotes the first 40 units of the text. JavaScript may cut a character outside the basic plane in
    # two there, which no Python string holds: the count is what is held.
    assert [line[:60] for line in got] == [line[:60] for line in case["answer"]]


@pytest.mark.parametrize("case", TEXT["clean"], ids=lambda case: repr(case["answer"])[:40])
def test_golden_a_chat_answer_is_cleaned(case):
    assert text.clean(case["answer"]) == case["cleaned"]


def test_golden_chunks_and_image_lines():
    for case in TEXT["chunksOf"]:
        assert text.chunks_of(case["block"], case["size"]) == case["answer"], case
    for case in TEXT["isCopied"]:
        assert text.is_copied(case["block"]) is case["answer"], case


def test_golden_tokens_requests_and_ceilings():
    for case in CALL["tokensIn"]:
        assert budget.tokens_in(case["text"]) == case["answer"], case
    for case in CALL["requests"]:
        model = models.resolve(case["alias"])
        body = cloudflare.request_body(model, case["input"])
        assert body == case["body"], case["alias"]
        if case["ceiling"] is not None:
            assert budget.ceiling(model, body) == case["ceiling"]
    for case in CALL["costOf"]:
        assert budget.cost_of(models.resolve("gemma-4"), case["usage"], None) == case["answer"]
    for case in CALL["num"]:
        assert budget.num(case["n"]) == case["answer"], case
    for case in CALL["raiseLine"]:
        assert budget.raise_line(case["limit"]) == case["answer"]


def test_golden_languages_and_models():
    for case in CALL["languageFor"]:
        assert languages.heading_of(case["lang"]) == case["heading"]
        assert languages.uses_latin(case["lang"]) is case["latin"]
        if "error" in case:
            with pytest.raises(ValueError, match="no mapping"):
                languages.language_for(case["lang"])
        else:
            assert languages.language_for(case["lang"]) == case["answer"]
    for case in CALL["resolveModel"]:
        if case["model"] is None:
            # An id the registry does not hold: the prototype asked for its shape, and the port has one shape.
            with pytest.raises(LookupError):
                models.resolve(case["name"])
            continue
        model = models.resolve(case["name"])
        neurons = list(model.neurons) if model.neurons else None
        assert {"alias": model.alias, "id": model.id, "chunk": model.chunk, "neurons": neurons,
                "params": model.params} == case["model"]
