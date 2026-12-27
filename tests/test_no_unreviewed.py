"""H1: the check a book's CI runs before its build. Each case, for a page of a story and for a glossary entry."""

import subprocess
from pathlib import Path

from lisan import no_unreviewed
from lisan.no_unreviewed import exceptions_of, faults, languages_of, stamp_keys

STORY = "content/siege"
STORY_YAML = "id: siege\nlanguages: [en, tr]\ndefault_language: en\n"
STAMPS = "# written by kitap\npages:\n  metz: [aaaaaaaa, bbbbbbbb]\n  'sedan': [cccccccc]\n"
ENTRY = "content/shared/glossary/legion"
CLEAN = {
    "site.yaml": "title: A book\ndefault_language: en\n",
    f"{STORY}/story.yaml": STORY_YAML,
    f"{STORY}/pages/010-rhine/010-metz/text/en.md": "Metz.\n",
    f"{STORY}/pages/010-rhine/010-metz/text/tr.md": "Metz.\n",
    f"{STORY}/pages/020-sedan/text/en.md": "Sedan.\n",
    f"{STORY}/pages/020-sedan/text/tr.md": "Sedan.\n",
    f"{STORY}/i18n/stamps/tr.yaml": STAMPS,
    f"{STORY}/i18n/tr.yaml": "title: Kusatma\n",
    f"{ENTRY}/text/en.md": "A legion.\n",
    f"{ENTRY}/text/tr.md": "Bir lejyon.\n",
    f"{ENTRY}/i18n/stamps/tr.yaml": "pages:\n  text: [dddddddd]\n",
}


def found(files, exceptions=()):
    return faults(list(files), files.__getitem__, exceptions)


def without(*paths, **changed):
    return {**{path: text for path, text in CLEAN.items() if path not in paths}, **changed}


def test_H1_a_reviewed_book_passes():
    assert found(CLEAN) == []
    assert found(without(f"{STORY}/pages/020-sedan/text/tr.md")) == [], "a text that is not written is no fault"


def test_H1_a_page_with_no_stamp():
    stamps = f"{STORY}/i18n/stamps/tr.yaml"
    assert found(without(**{stamps: "pages:\n  metz: [aaaaaaaa]\n"})) == [
        f"{STORY}/pages/020-sedan/text/tr.md: no review stamped it: {stamps} has no key sedan"]
    # the stamps file is on the disk and not in git
    assert found(without(stamps)) == [
        f"{STORY}/pages/010-rhine/010-metz/text/tr.md: no review stamped it: {stamps} is not tracked",
        f"{STORY}/pages/020-sedan/text/tr.md: no review stamped it: {stamps} is not tracked",
        f"{STORY}/story.yaml lists tr, and {stamps} is not tracked"]


def test_H1_a_page_of_a_language_the_story_does_not_list():
    assert found(without(**{f"{STORY}/pages/020-sedan/text/de.md": "Sedan.\n"})) == [
        f"{STORY}/pages/020-sedan/text/de.md: no review stamped it: {STORY}/i18n/stamps/de.yaml is not tracked"]


def test_H1_an_entry_with_no_stamp():
    stamps = f"{ENTRY}/i18n/stamps/tr.yaml"
    assert found(without(stamps)) == [f"{ENTRY}/text/tr.md: no review stamped it: {stamps} is not tracked"]
    assert found(without(**{stamps: "pages:\n  other: [dddddddd]\n"})) == [
        f"{ENTRY}/text/tr.md: no review stamped it: {stamps} has no key text"]
    # a story's stamp of a page named `text` is no stamp of an entry
    assert found(without(stamps, **{f"{STORY}/i18n/stamps/tr.yaml": STAMPS + "  text: [eeeeeeee]\n"}))


def test_H1_a_listed_language_with_no_stamps_file():
    listed = without(**{f"{STORY}/story.yaml": "id: siege\nlanguages:\n  - en\n  - tr\n  - de  # soon\n"})
    assert found(listed) == [f"{STORY}/story.yaml lists de, and {STORY}/i18n/stamps/de.yaml is not tracked"]


def test_H1_a_file_named_story_yaml_in_a_working_folder_is_no_story():
    """A story's plan can hold a list of faults under that name. Taken for a story, its `languages`, were it to
    have the word, would be held against stamps that nobody writes there."""
    faults_list = f"{STORY}/.plan/faults/story.yaml"
    assert found(without(**{faults_list: "languages: [en, de]\n"})) == []
    # the story above it is still read as before
    assert found(without(f"{STORY}/i18n/stamps/tr.yaml", **{faults_list: "languages: [en, de]\n"}))[-1] == (
        f"{STORY}/story.yaml lists tr, and {STORY}/i18n/stamps/tr.yaml is not tracked")


def test_H1_the_record_of_a_model_is_never_tracked():
    assert found(without(**{f"{STORY}/i18n/machine/tr.yaml": "- {}\n", f"{ENTRY}/i18n/machine/tr.yaml": "- {}\n"})) == [
        f"{ENTRY}/i18n/machine/tr.yaml: the record of a model's drafts is tracked: it is never committed",
        f"{STORY}/i18n/machine/tr.yaml: the record of a model's drafts is tracked: it is never committed"]


def test_H1_the_default_language_needs_no_stamp():
    german = without("site.yaml", **{f"{STORY}/story.yaml": "languages: [de, tr]\ndefault_language: de\n",
                                     f"{STORY}/pages/020-sedan/text/de.md": "Sedan.\n"})
    assert found(german) == [f"{STORY}/pages/020-sedan/text/en.md: no review stamped it: "
                             f"{STORY}/i18n/stamps/en.yaml is not tracked",
                             f"{STORY}/pages/010-rhine/010-metz/text/en.md: no review stamped it: "
                             f"{STORY}/i18n/stamps/en.yaml is not tracked"][::-1]
    # an entry takes the site's default
    site = without(**{"site.yaml": "default_language: tr\n", f"{ENTRY}/i18n/stamps/en.yaml": "pages:\n  text: [a]\n"})
    assert [line for line in found(site) if line.startswith(ENTRY)] == []


def test_H1_an_exception_is_named_and_only_gets_shorter():
    stamps = f"{STORY}/i18n/stamps/tr.yaml"
    old = without(stamps)
    assert found(old, {(STORY, "tr"): 2}) == []
    assert len(found(old, {(STORY, "de"): 2})) == 4
    # a new page of the story and the language is not hidden behind the old ones
    new = {**old, f"{STORY}/pages/030-paris/text/en.md": "Paris.\n", f"{STORY}/pages/030-paris/text/tr.md": "Paris.\n"}
    assert found(new, {(STORY, "tr"): 2}) == [
        f"{STORY} tr: 3 texts have no stamp, and no_unreviewed.exceptions excuses 2: a new text is reviewed and "
        "stamped before it is committed"]
    # and the count only goes down
    assert found(old, {(STORY, "tr"): 5}) == [
        f"no_unreviewed.exceptions excuses 5 texts of {STORY} tr, and 2 are left: write 2"]
    assert found(CLEAN, {(STORY, "tr"): 2}) == [
        f"no_unreviewed.exceptions lists {STORY} tr, which has every stamp: take the line out"]
    # an entry has no exception: its folder is not a story's
    assert found(without(f"{ENTRY}/i18n/stamps/tr.yaml"), {(ENTRY, "tr"): 1})
    listed = f"# stories from before the stamps\n{STORY} tr 80\n\n{STORY} de  # no count\nbad line here too\n"
    assert exceptions_of(listed) == {(STORY, "tr"): 80, (STORY, "de"): 0}
    assert found(old, exceptions_of(f"{STORY} tr\n")) == [
        f"{STORY} tr: 2 texts have no stamp, and no_unreviewed.exceptions excuses 0: a new text is reviewed and "
        "stamped before it is committed"]


def test_H1_the_files_are_read_by_the_form_of_their_lines():
    assert stamp_keys(STAMPS) == {"metz", "sedan"}
    mixed = "version: 1\npages:\n  # a comment\n  \"a-b\": [x]\n\n  c: [y]\nother:\n  d: [z]\n"
    assert stamp_keys(mixed) == {"a-b", "c"}
    assert stamp_keys("pages: {}\n") == set() and stamp_keys("") == set()
    assert languages_of("languages: ['en', \"tr\", de]\n") == ["en", "tr", "de"]
    assert languages_of("id: x\n") == []


def git(root, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args], cwd=root, check=True,
                   capture_output=True)


def test_H1_it_reads_what_git_tracks(tmp_path, capsys, monkeypatch):
    """The script as CI runs it, on a repo: a text on the disk that git does not track is nobody's fault yet,
    and the same text once added fails the run."""
    root = tmp_path / "repo"
    for path, text in CLEAN.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    git(root, "init", "-q")
    git(root, "add", ".")
    draft = root / STORY / "pages/020-sedan/text/de.md"
    draft.write_text("Sedan.\n")
    assert no_unreviewed.main(root) == 0 and capsys.readouterr().out == ""
    git(root, "add", str(draft))
    assert no_unreviewed.main(root) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith(f"{STORY}/pages/020-sedan/text/de.md: no review stamped it")
    assert out[-1] == "1 faults: a translated text goes into git with its review's stamp, and not before"
    # the exceptions lie beside the script
    script = tmp_path / "scripts" / "no_unreviewed.py"
    script.parent.mkdir()
    script.write_text(Path(no_unreviewed.__file__).read_text())
    (script.parent / "no_unreviewed.exceptions").write_text(f"{STORY} de 1\n")
    ran = subprocess.run(["python3", str(script), str(root)], capture_output=True, text=True)
    assert (ran.returncode, ran.stdout) == (0, "")


def test_H1_the_books_copy_is_the_packages_file():
    template = Path(__file__).parents[1] / "book" / "scripts" / "no_unreviewed.py"
    assert template.read_bytes() == Path(no_unreviewed.__file__).read_bytes()
    imports = [line for line in template.read_text().splitlines() if line.startswith(("import ", "from "))]
    assert imports == ["import re", "import subprocess", "import sys", "from pathlib import Path, PurePosixPath"]
