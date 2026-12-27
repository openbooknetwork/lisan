"""What a text needs around a model's call: its blocks cut to the model's size, the answer of a chat model
cleaned, and its sentences counted. Nothing here knows of a provider or of a book.

The rules were made and measured in JavaScript, so two things are kept as JavaScript has them. A length is the
count of UTF-16 units, so that a ceiling of the budget is never lower than the one that was measured. And white
space is JavaScript's set, which differs from Python's `\\s` in a few characters."""

import regex

# JavaScript's `\s`, for use inside a character class.
SPACE = r"\t\n\x0b\x0c\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
_SPACES = "\t\n\x0b\x0c\r \u00a0\u1680\u2028\u2029\u202f\u205f\u3000\ufeff" + "".join(map(chr, range(0x2000, 0x200B)))

_LINK = regex.compile(rf"\[([^\]]+)\]\((@[^){SPACE}]+)\)")
_SENTENCE_BREAK = regex.compile(rf"(?<=[.!?…])[{SPACE}]+")
# Chinese and Japanese end a sentence with no space after the mark.
_SENTENCE_END = regex.compile(rf"[.!?…։۔।]+(?=[{SPACE}]|\Z|[\"”»」)])|[。！？]+")
_THAI = regex.compile(r"[\u0E00-\u0E7F]")
_THINKING = regex.compile(r"<think>.*?</think>", regex.DOTALL)
_PAGE_TAG = regex.compile(r"</?page>")
_FENCE = regex.compile(r"^```[a-z]*\n(.*?)\n```\Z", regex.DOTALL)
_QUOTES = (('"', '"'), ("“", "”"), ("«", "»"), ("「", "」"))


def length(text):
    return len(text.encode("utf-16-le")) // 2


def trim(text):
    return text.strip(_SPACES)


def one_line(text):
    return regex.sub(rf"[{SPACE}]+", " ", text)


def is_mark(block):
    """True for a block that is one comment and nothing else, `<!-- life -->`: a mark that a book's tools read
    and no reader sees. No model is ever given one: it travels in no call, not even beside other blocks, and
    stands in the translation at the place among the blocks that it has in the English."""
    return regex.fullmatch(r"<!--(?:(?!-->).)*-->", trim(block), regex.DOTALL) is not None


def is_copied(block):
    """An `@image` line and a mark are copied as they stand, and no model reads one that goes alone."""
    return regex.match(rf"@image[{SPACE}]", block) is not None or is_mark(block)


def chunks_of(block, size):
    """A sentence longer than `size` stays whole: a cut inside a sentence would be translated as two."""
    if length(block) <= size:
        return [block]
    out, current = [], ""
    for sentence in _SENTENCE_BREAK.split(block):
        if current and length(current) + 1 + length(sentence) > size:
            out.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}" if current else sentence
    if current:
        out.append(current)
    return out


def clean(answer):
    """A chat model may think aloud, or wrap its answer in the page's tags, a code fence or quotes.

    No line is cut by its words: whether a first line is the model's own or the text's is a question of meaning.
    An opening line of the model's own is one block too many, which the block count finds."""
    text = trim(_PAGE_TAG.sub("", _THINKING.sub("", answer)))
    text = trim(_FENCE.sub(r"\1", text))
    for opening, closing in _QUOTES:
        if text.startswith(opening) and text.endswith(closing) and opening not in text[1:-1]:
            text = trim(text[1:-1])
    return text


def _sentences(text):
    return len(_SENTENCE_END.findall(_LINK.sub(r"\1", text)))


def sentence_faults(source, translated):
    """A model drops a sentence now and then and says nothing. Thai marks no end of a sentence, so it has no
    count."""
    if _THAI.search(translated):
        return []
    want, got = _sentences(source), _sentences(translated)
    if got >= want:
        return []
    return [f'sentences lost: the English has {want}, the translation {got}: "{translated[:40]}…"']
