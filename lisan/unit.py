"""The unit of work: a set of English texts with their translations. A story's pages are one unit and a
glossary's entries another, so nothing that works on a unit may assume a page.

A unit keeps nothing: every answer is read from the disk at the moment it is asked, so a second run sees what
the first one left and does none of it again."""

import hashlib
from dataclasses import dataclass
from pathlib import Path

import yaml

from . import kitap, record


@dataclass(frozen=True)
class Text:
    """One English text and its place in each language. `id` is the key of its stamps. `home` is the folder
    that holds its stamps, and so the record of what a model wrote of it.

    An id is one text only inside its home: every glossary entry has the id `text`, in a home of its own. So
    whatever is kept for a text is kept by the Text itself, never by its id alone."""

    id: str
    source: Path
    home: Path

    def target(self, lang):
        return self.source.with_name(f"{lang}.md")


def stamps_file(home, lang):
    """Where kitap keeps the stamps of a folder's language."""
    return Path(home) / "i18n" / "stamps" / f"{lang}.yaml"


def stamps_of(home, lang):
    """{text id: its stamps} as the stamps file of a folder holds them, or None where the folder has no such
    file. A file that cannot be read has no key: a text is then not taken as reviewed."""
    file = stamps_file(home, lang)
    if not file.is_file():
        return None
    try:
        pages = (yaml.safe_load(file.read_text(encoding="utf-8")) or {}).get("pages")
    except (yaml.YAMLError, AttributeError):
        return {}
    if not isinstance(pages, dict):
        return {}
    return {str(key): [str(stamp) for stamp in value] if isinstance(value, list) else None
            for key, value in pages.items()}


def stamped(home, lang):
    """The text ids that have a key in the stamps file of a folder, or None where the folder has no such file."""
    found = stamps_of(home, lang)
    return None if found is None else set(found)


class Unit:
    # Names the unit's lock, so two runs on one unit never pay for the same text.
    name: str
    # The book's folder.
    root: Path
    # What a model is told it translates. A book that was measured with other words gives its own.
    what = "a text of a book"
    # True for a unit that translates the entries a text binds with `[word](#id)`. While a workflow has no such
    # unit, a story with a binding is refused: its entries would stay in English with nobody to say so.
    covers_bindings = False

    def texts(self):
        raise NotImplementedError

    def held(self, lang):
        """{Text: reason} of the texts that cannot be worked on now. A held text stops itself alone."""
        return {}

    def awaited(self, lang):
        """The texts an agent's work will free for a model in this run: held now, and a model's once the agent
        has ended, as an entry of a glossary is once its term is found. None by default.

        The gates count them beside the texts that are left: a language that has one is not drafted whole, so
        no later language starts, and the run is stopped where the day cannot take them. The agent is paid once
        for all of them, so the day is asked room for all of them together, each by its ceiling."""
        return []

    def default_language(self):
        """The language the unit's English stands for in the book, or None where the unit cannot know. A run
        never translates into it."""
        return None

    def homes(self):
        """The folders that hold the stamps and the record of the unit's texts, each once, in order."""
        return list(dict.fromkeys(text.home for text in self.texts()))

    def missing(self, lang):
        held = self.held(lang)
        return [text for text in self.texts() if text not in held and not text.target(lang).exists()]

    def changed(self, lang, stamps):
        """The texts a model drafted from an English that has changed since, as (again, edited): those nobody
        touched, which are drafted again, and those somebody edited, which are kept and named to the reviewer.
        `stamps(text)` gives kitap's stamp of each block."""
        held = self.held(lang)
        return record.changed([text for text in self.texts() if text not in held], lang, stamps)

    def catalogues(self, lang):
        """The files that hold the unit's strings in the language, those that exist."""
        return []

    def owns(self, lang, problem):
        """True where a problem of kitap's check, `{"where", "kind", "line"}`, lies in this unit's work. In a
        run of two units each has a reviewer of its own, and a problem goes to the reviewer of the unit that
        owns it. What no unit of the run owns goes to every reviewer, so no problem is left with nobody asked.
        A unit reads `where` and `kind` alone, never the sentence."""
        return False

    def accepts(self, lang, problem):
        """True for a problem of kitap's check that stands by a decision the unit can read from the disk, and so
        asks no reviewer and holds no stamp. None by default."""
        return False

    def at_rest(self, lang):
        """True where the unit gives its own reviewer nothing to read in this run. In a run of two units a
        fault in a unit at rest is asked of the reviewer that still works: the stamp holds it all the same, and
        a fault that is asked of nobody ends a run with no way on. A unit with other work than its texts, such
        as a word to bind, says so here."""
        return self.settled(lang)

    def unready(self):
        """Why no run can work on the unit as it stands, as one line, or None. It is asked before any call, so
        what is known at the start costs nothing: a run that met it later would have paid for the texts before
        it."""
        return None

    def extra_fingerprint(self, lang):
        """What a stamp of kitap cannot see of the unit's work in the language and its check still reads, as a
        digest, or nothing. It is held beside the fingerprint of the work an answer of kitap is kept for."""
        return ""

    def strings_lacking(self, lang):
        """What the unit's strings still lack in the language, a line each."""
        return []

    def names_lacking(self, lang):
        """The names with no form in the language yet, a line each. A book that keeps name forms gives its own.
        Where it cannot know the names it raises a LookupError with the reason, and never answers with nothing:
        nothing would read as "every name has its form", and a line would be counted as a name and given to a
        finder that can find nothing. The gates block every task that waits for the names with the reason."""
        return []

    def rules(self, lang):
        """The writing rules a model gets for the language."""
        return ""

    def names_in(self, text, lang):
        """The name forms that stand in a text, as (English, form) pairs. Looking a form up is the book's:
        a model cannot."""
        return []

    def listed(self, lang):
        """True where the book shows the unit in the language."""
        return True

    def list_language(self, lang):
        """Makes the book show the unit in the language."""

    def note_models(self, lang, lines):
        """Keeps which model wrote the language and when, in a file git holds: the record itself is removed
        once the language is stamped."""

    @property
    def binary(self):
        """The book's kitap command. A book that wraps kitap in a command of its own names that one."""
        return self.root / "node_modules" / ".bin" / "kitap"

    @property
    def stamps_module(self):
        return kitap.stamps_module(self.root)

    def recorded(self, lang):
        """{Text: the line of its draft} over the unit: the texts a model wrote that no reviewer passed yet."""
        found, out = {}, {}
        for text in self.texts():
            if text.home not in found:
                found[text.home] = record.drafts(text.home, lang)
            if text.id in found[text.home]:
                out[text] = found[text.home][text.id]
        return out

    def begun(self, lang):
        """True where a record of the language stands in a home of the unit: the language was given to a
        model, and no stamp has ended that yet."""
        return any(record.begun(home, lang) for home in self.homes())

    def stale(self, lang, stamps):
        """The stamped texts whose English is not what their stamp was made of. kitap's stamp writes a
        language's whole stamps file again from the English as it is, so a stamp of such a language would
        mark each of them as up to date with nobody having read it."""
        held, out = {}, []
        for text in self.texts():
            if text.home not in held:
                held[text.home] = stamps_of(text.home, lang) or {}
            kept = held[text.home].get(text.id)
            if kept is not None and kept != [str(stamp) for stamp in stamps(text.source.read_text(encoding="utf-8"))]:
                out.append(text)
        return out

    def unstamped(self, lang):
        """The texts that are not held and have no key in the stamps file of their folder."""
        held, keys = self.held(lang), {}
        out = []
        for text in self.texts():
            if text in held:
                continue
            if text.home not in keys:
                keys[text.home] = stamped(text.home, lang)
            if keys[text.home] is None or text.id not in keys[text.home]:
                out.append(text)
        return out

    def settled(self, lang):
        """True when nothing of the language is left for this workflow: every text that is not held has its
        translation and a key in the stamps of its folder, and no record names it.

        It reads files alone, and asks no build and no hash. So a new checkout pays no second review of a
        stamped language, and a language whose English changed after its stamp stays settled: bringing it up to
        date is another piece of work, which a person starts. A text with a line in the record is never settled,
        so nothing a model wrote is stamped before a reviewer read it."""
        if self.missing(lang) or self.unstamped(lang):
            return False
        return not self.recorded(lang)

    def fingerprint(self, lang, stamps, parts=("texts", "strings")):
        """A digest that changes when the work of the language changes. `texts`: kitap's stamps of each English
        text and of each translation. `strings`: the bytes of the catalogues.

        A stamp reads a text with its glossary bindings taken out and its lines joined, so binding a word in a
        reviewed text opens no review again. That is kitap's rule, used through `stamps`."""
        digest = hashlib.sha256()

        def add(*values):
            for value in values:
                digest.update(str(value).encode() + b"\0")

        if "texts" in parts:
            for text in self.texts():
                target = text.target(lang)
                # with its home: two texts of one unit can have the same id
                home = text.home.relative_to(self.root) if text.home.is_relative_to(self.root) else text.home
                add(home.as_posix(), text.id, *stamps(text.source.read_text(encoding="utf-8")), "|",
                    *(stamps(target.read_text(encoding="utf-8")) if target.exists() else ["-"]), "\n")
        if "strings" in parts:
            for file in self.catalogues(lang):
                add(file.relative_to(self.root).as_posix(), hashlib.sha256(file.read_bytes()).hexdigest())
        return digest.hexdigest()
