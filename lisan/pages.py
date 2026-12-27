"""A story's pages as a unit, by the layout every kitap book has: content/<story>/pages/**/text/en.md."""

import os
import re
from pathlib import Path

import yaml

from .kitap import KitapError
from .unit import Text, Unit

_SOURCES = re.compile(r"^## Sources\n.*\Z", re.MULTILINE | re.DOTALL)
# The line of story.yaml that lists the languages, in the one-line form kitap's books write it in.
_LANGUAGES = re.compile(r"^languages:[ \t]*\[([^\]\n]*)\]", re.MULTILINE)


def story_dir(root, name, _dir=None):
    """A story's folder by its name, in a group folder such as content/ottoman/ too, as harita finds stories."""
    top = Path(root) / "content"
    folder = top if _dir is None else _dir
    if not folder.is_dir():
        return None
    for child in sorted(folder.iterdir()):
        if not child.is_dir() or child.name.startswith(".") or (folder == top and child.name == "shared"):
            continue
        if (child / "story.yaml").exists():
            if child.name == name:
                return child
            continue
        found = story_dir(root, name, child)
        if found:
            return found
    return None


def stories(root, _dir=None):
    top = Path(root) / "content"
    folder = top if _dir is None else _dir
    out = []
    for child in sorted(folder.iterdir()) if folder.is_dir() else []:
        if not child.is_dir() or child.name.startswith(".") or (folder == top and child.name == "shared"):
            continue
        out += [child] if (child / "story.yaml").exists() else stories(root, child)
    return out


def kitap_rules(root, lang):
    """kitap's writing rules of a language without their list of sources, which tells a model nothing."""
    file = Path(root) / "node_modules" / "@openbooknetwork" / "kitap" / "writing" / f"{lang}.md"
    return _SOURCES.sub("", file.read_text(encoding="utf-8")).strip() if file.exists() else ""


class StoryPages(Unit):
    def __init__(self, root, story):
        self.root, self.name = Path(root), story
        # A story with no story.yaml yet is still found by its plain place.
        self.folder = story_dir(root, story) or self.root / "content" / story
        if not (self.folder / "pages").is_dir():
            raise LookupError(f'no story "{story}" under content/')

    def texts(self):
        """A page's id is its folder's name without the number, as kitap names it in a stamps file."""
        pages = self.folder / "pages"
        sources = sorted(pages.rglob("text/en.md"), key=lambda file: file.relative_to(pages).as_posix())
        return [Text(re.sub(r"^[0-9]+-", "", file.parent.parent.name), file, self.folder) for file in sources]

    def rules(self, lang):
        return kitap_rules(self.root, lang)

    def _story(self):
        file = self.folder / "story.yaml"
        try:
            data = yaml.safe_load(file.read_text(encoding="utf-8")) if file.is_file() else None
        except yaml.YAMLError:
            data = None
        return data if isinstance(data, dict) else {}

    def default_language(self):
        own = self._story().get("default_language")
        if own:
            return str(own)
        try:
            site = yaml.safe_load((self.root / "site.yaml").read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            site = None
        return str(site["default_language"]) if isinstance(site, dict) and site.get("default_language") else None

    def listed(self, lang):
        return lang in [str(code) for code in self._story().get("languages") or []]

    def list_language(self, lang):
        """Adds the language to the `languages` line of story.yaml and changes nothing else of the file: its
        comments and its order are the author's. The file is put in place whole, so no reader finds half of
        it."""
        if self.listed(lang):
            return
        file = self.folder / "story.yaml"
        text = file.read_text(encoding="utf-8") if file.is_file() else ""
        match = _LANGUAGES.search(text)
        if not match:
            raise KitapError(f"{file.relative_to(self.root)} has no line `languages: [...]` to add {lang} to")
        comma = ", " if match.group(1).strip() else ""
        new = text[:match.end(1)].rstrip(" \t") + comma + lang + text[match.end(1):]
        tmp = file.with_name(f".{file.name}.{os.getpid()}.tmp")
        tmp.write_text(new, encoding="utf-8")
        os.replace(tmp, file)

    def owns(self, lang, problem):
        """A page of the story, which kitap names from the story's folder, and a catalogue under that folder.
        A binding a page lacks is not among them: the word that takes it is chosen by whoever translates the
        glossary."""
        if problem["kind"] == "terms":
            return False
        where = problem["where"]
        return where.startswith("pages/") or (self.root / where).is_relative_to(self.folder)

    def catalogues(self, lang):
        """The story's own catalogue and that of each folder under it, such as a battle's or an image's. A
        folder the story shows from outside its own is not known here: kitap's check reads those."""
        return sorted(self.folder.rglob(f"i18n/{lang}.yaml"))

    def strings_lacking(self, lang):
        own = self.folder / "i18n" / f"{lang}.yaml"
        lacks = [] if own.is_file() else [f"{own.relative_to(self.root)} is not written"]
        for file in self.catalogues(lang):
            where = file.relative_to(self.root)
            try:
                values = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
            except yaml.YAMLError:
                lacks.append(f"{where} cannot be read as YAML")
                continue
            empty = [key for key, value in values.items() if value is None or not str(value).strip()] \
                if isinstance(values, dict) else []
            if empty:
                lacks.append(f"{where}: {len(empty)} keys have no value, the first is {empty[0]}")
        return lacks

    def note_models(self, lang, lines):
        """Into the story's decisions.md, which git holds and only people read. A line that stands there is
        not added again, so a stamp that runs twice says it once."""
        file = self.folder / ".plan" / "decisions.md"
        held = file.read_text(encoding="utf-8") if file.is_file() else ""
        new = [line for line in lines if line not in held]
        if new:
            file.parent.mkdir(parents=True, exist_ok=True)
            with file.open("a", encoding="utf-8") as out:
                out.write(("" if not held or held.endswith("\n") else "\n") + "".join(f"{line}\n" for line in new))
