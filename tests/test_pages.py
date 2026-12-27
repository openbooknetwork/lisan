"""A story's pages as a unit, by kitap's layout."""

import pytest

from lisan.pages import StoryPages, stories, story_dir


@pytest.fixture
def book(tmp_path):
    for story, pages in {"a-story": ["010-sea/020-ecnomus", "010-sea/010-mylae", "020-land/010-zama"],
                         "ottoman/ottoman-osman": ["010-bapheus"]}.items():
        folder = tmp_path / "content" / story
        folder.mkdir(parents=True)
        (folder / "story.yaml").write_text("title: x\n")
        for page in pages:
            (folder / "pages" / page / "text").mkdir(parents=True)
            (folder / "pages" / page / "text" / "en.md").write_text("A text.\n")
    (tmp_path / "content" / "shared" / "glossary").mkdir(parents=True)
    (tmp_path / "content" / "a-story" / "pages" / "010-sea" / "010-mylae" / "text" / "tr.md").write_text("Bir metin.\n")
    return tmp_path


def test_a_page_is_named_by_its_folder_without_the_number_in_the_order_of_the_story(book):
    unit = StoryPages(book, "a-story")
    assert [text.id for text in unit.texts()] == ["mylae", "ecnomus", "zama"]
    mylae = unit.texts()[0]
    assert mylae.home == book / "content" / "a-story"
    assert mylae.target("tr") == mylae.source.with_name("tr.md")
    assert [text.id for text in unit.missing("tr")] == ["ecnomus", "zama"]
    assert unit.name == "a-story" and unit.root == book


def test_a_story_a_folder_deeper_is_found_and_shared_is_no_story(book):
    assert story_dir(book, "ottoman-osman") == book / "content" / "ottoman" / "ottoman-osman"
    assert StoryPages(book, "ottoman-osman").texts()[0].id == "bapheus"
    assert [folder.name for folder in stories(book)] == ["a-story", "ottoman-osman"]
    for name in ("glossary", "nowhere"):
        with pytest.raises(LookupError, match=f'no story "{name}"'):
            StoryPages(book, name)


def test_the_rules_are_kitaps_without_their_sources(book):
    writing = book / "node_modules" / "@openbooknetwork" / "kitap" / "writing"
    writing.mkdir(parents=True)
    (writing / "tr.md").write_text("# Turkish\n\nWrite short sentences.\n\n## Sources\n\n- a book\n- a site\n")
    unit = StoryPages(book, "a-story")
    assert unit.rules("tr") == "# Turkish\n\nWrite short sentences."
    assert unit.rules("de") == ""
    assert unit.names_in("A text.", "tr") == [] and unit.held("tr") == {}
