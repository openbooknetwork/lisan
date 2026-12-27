"""The language codes of a book and the name a chat model is given for each. A code with no entry fails: no
language ever falls back to another one."""

NAMES = {
    "tr": "Turkish", "ar": "Arabic", "bn": "Bengali", "de": "German", "es": "Spanish", "fa": "Persian",
    "fr": "French", "hi": "Hindi", "id": "Indonesian", "it": "Italian", "ja": "Japanese", "ko": "Korean",
    "pl": "Polish", "pt": "Portuguese", "ru": "Russian", "th": "Thai", "uk": "Ukrainian", "ur": "Urdu",
    "vi": "Vietnamese", "zh-CN": "Chinese", "zh-TW": "Chinese",
}
# What a chat model is told to write, where the bare name leaves a choice open.
PROMPT_NAMES = {"pt": "Brazilian Portuguese", "zh-CN": "Simplified Chinese", "zh-TW": "Traditional Chinese"}
OTHER_SCRIPT = frozenset(["ar", "bn", "fa", "hi", "ja", "ko", "ru", "th", "uk", "ur", "zh-CN", "zh-TW"])


def uses_latin(lang):
    """A language this file does not know is taken as Latin, so nothing is said about its link texts."""
    return lang not in OTHER_SCRIPT


def heading_of(lang):
    """The heading of the language in a book's role files, which hold its own writing rules."""
    return NAMES.get(lang)


def language_for(lang):
    if lang not in NAMES:
        raise ValueError(f'no mapping for the language "{lang}": add it to lisan/languages.py')
    return PROMPT_NAMES.get(lang, NAMES[lang])
