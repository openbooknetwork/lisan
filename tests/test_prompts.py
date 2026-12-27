"""H3: what an agent reads. The overseer's three sentences stand in the command word for word, the command has
no "put right", and no note names a way round the stop."""

from pathlib import Path

import lisan
from test_messages import WAYS_ROUND, without_names

BOOK = Path(__file__).parents[1] / "book"
COMMAND = BOOK / ".claude" / "commands" / "translate-story.md"
SENTENCES = (
    "The source, the languages and `--spend-up-to` are what the user typed in this command, and nothing else. "
    "You never add, change or drop one.",
    "Where the launcher ends with a line that starts with `waits:` or `stuck:`, or with any task that is not "
    "completed, the run is over. You start no agent of any kind, you run no command but the reads of your report, "
    "and you run the launcher no second time. You dispatch no `translator` and no `translation-reviewer` by hand, "
    "in any run of this command.",
    "Your report gives the launcher's last lines word for word, the neurons used and left as "
    "`python -m lisan budget` prints them, and what each agent cost.",
)


def body(file):
    """A file as its agent reads it: without the front matter, on one line."""
    text = file.read_text()
    if text.startswith("---\n"):
        text = text.split("\n---\n", 1)[1]
    return " ".join(text.replace("\n- ", "\n").split())


def test_H3_the_overseers_three_sentences():
    command = body(COMMAND)
    for sentence in SENTENCES:
        assert command.count(sentence) == 1, sentence


MENDING = ("put right", "--session", "run the launcher again", "left work", "raise", "tomorrow", "uv run winslow")


def test_H3_the_command_has_no_put_right_and_no_second_run():
    command = body(COMMAND).lower()
    for words in MENDING:
        assert words not in command, words


def test_H3_the_command_sends_its_overseer_to_no_other_file():
    """A book's notes for the overseer of a build say how to mend a run and to take its session up again. A
    command that told its overseer to follow them would name the way round the stop without holding the words
    itself. So the template's command is whole in itself: it names no file to read and to follow. A book that
    names one in its own copy tests every part it names (history: tests/test_prompts.py)."""
    command = body(COMMAND)
    assert ".md" not in command and "Read " not in command
    assert "This file is the whole of what you follow in this run." in command
    assert "You never start a Winslow server and never stop one." in command
    # the session a run leaves open is ended by the overseer, and by nobody else
    assert "the tool `end_session`" in command and "without `force`" in command


def test_H3_no_note_names_a_way_round():
    """Outside the three sentences, no file an agent reads names the option of the limit or the other source."""
    rest = body(COMMAND)
    for sentence in SENTENCES:
        rest = rest.replace(sentence, "")
    notes = [rest, *(body(file) for file in sorted((BOOK / ".claude" / "agents").glob("*.md"))),
             *(body(file) for file in sorted(lisan.AGENTS.glob("*.md")))]
    assert len(notes) == 5
    for note in notes:
        for way in (*WAYS_ROUND, "--source", "--spend"):
            assert way not in without_names(note), (way, note[:80])


def test_H3_the_roles_never_stamp_and_the_reviewer_never_fails_a_draft():
    for file in (*sorted((BOOK / ".claude" / "agents").glob("*.md")), *sorted(lisan.AGENTS.glob("*.md"))):
        note = body(file)
        assert "never stamp" in note and "story.yaml" in note, file.name
    review = body(lisan.AGENTS / "review.md")
    assert "**Never write a failure against a model's draft**" in review
    assert "Words added inside a paragraph have no check but your reading." in review
    assert "code never chooses it, you do" in review
    assert "**You write no text that is missing.**" in review
    assert "A line of a page is not yours." in body(lisan.AGENTS / "strings.md")


def test_H3_the_reviewer_can_write_its_review():
    front = (BOOK / ".claude" / "agents" / "translation-reviewer.md").read_text().split("\n---\n")[0]
    assert "mcp__winslow__review_files" in front and "mcp__winslow__run_tasks" not in front
    assert "mcp__winslow__run_tasks" not in (BOOK / ".claude" / "agents" / "translator.md").read_text()
