"""Rows T1 to T7 of the parity checklist: the text around a call, the languages and the models."""

import pytest

from lisan import languages, models
from lisan.text import chunks_of, clean, length, sentence_faults


def test_T1_a_block_is_cut_at_sentence_ends():
    assert chunks_of("One two. Three four. Five.", 12) == ["One two.", "Three four.", "Five."]
    assert chunks_of("Short.", 500) == ["Short."]
    # a sentence longer than the size stays whole
    assert chunks_of("A sentence that is far too long. B.", 5) == ["A sentence that is far too long.", "B."]


def test_T1_a_length_is_counted_as_javascript_counts_it():
    # The sizes were measured in UTF-16 units: a count of code points would cut later, and hold less.
    assert length("😀") == 2
    assert chunks_of("😀😀😀😀. 😀😀.", 8) == ["😀😀😀😀.", "😀😀."]


def test_T3_a_chat_answer_is_cleaned():
    assert clean("<think>hm</think>Olá.") == "Olá."
    assert clean("<page>\nOlá.\n</page>") == "Olá."
    assert clean("```markdown\nOlá.\n\nTchau.\n```") == "Olá.\n\nTchau."
    for quoted in ('"Olá."', "“Olá.”", "«Olá.»", "「Olá.」"):
        assert clean(quoted) == "Olá."
    assert clean("“Olá” e “tchau”") == "“Olá” e “tchau”"


def test_T4_no_line_is_cut_by_its_words():
    # Changed on purpose: the prototype cut a first line that began with "here is" or "sure". Whether such a
    # line is the model's or the text's is a question of meaning, so code leaves it, and the block count finds it.
    for answer in ("Here is the translation:\n\nOlá.", "Sure, here it is:\n\nOlá.", "Translation:\nOlá."):
        assert clean(answer) == answer
    assert clean('Here is the translation:\n\n"Olá."').startswith("Here is the translation:")


def test_T5_models_and_languages_fail_loudly():
    assert models.resolve("@cf/google/gemma-4-26b-a4b-it").alias == "gemma-4"
    with pytest.raises(LookupError, match="unknown model"):
        models.resolve("@cf/new/model")
    with pytest.raises(LookupError, match="unknown model"):
        models.resolve("m2m100")
    assert languages.language_for("pt") == "Brazilian Portuguese"
    assert languages.language_for("zh-TW") == "Traditional Chinese"
    with pytest.raises(ValueError, match="no mapping"):
        languages.language_for("xx")


def test_T5_no_language_falls_back_to_a_model():
    assert models.route("tr").alias == "gemma-4"
    assert models.ROUTES == {"tr": "gemma-4", "ja": "gemma-4", "zh-CN": "gemma-4", "ru": "gemma-4"}
    with pytest.raises(models.NoRoute, match="no model is routed for de"):
        models.route("de")
    assert "gemma-4" in models.table()


def test_T6_sentences_lost():
    assert sentence_faults("One. Two. Three.", "Um. Dois. Três.") == []
    assert sentence_faults("One. Two. Three.", "Um. Dois, três e mais um.") == [
        'sentences lost: the English has 3, the translation 2: "Um. Dois, três e mais um.…"']
    # a link's text is read without its markup
    assert sentence_faults("Take [Metz.](@metz) Then rest.", "Toma [Metz.](@metz) Descansa.") == []


def test_T7_sentences_of_other_scripts():
    assert sentence_faults("One. Two.", "หนึ่ง สอง") == []
    assert sentence_faults("One. Two! Three?", "一。二！三？") == []
    assert len(sentence_faults("One. Two.", "一。")) == 1
    assert sentence_faults("One. Two.", "いち。に。") == []
    assert sentence_faults("One. Two.", "एक। दो।") == []
