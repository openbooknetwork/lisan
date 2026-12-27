"""Row W27 of the parity checklist, for the library: no line of the package tells whoever reads it how to get
round a stop. When the budget is used up the work stops, and no message may name a higher limit's flag or
another source: an agent that reads its notes would follow the hint."""

from pathlib import Path

import pytest

from helpers import GEMMA, INPUT, card, stated
from lisan import budget

PACKAGE = Path(__file__).parents[1] / "lisan"
WAYS_ROUND = ("spend-up-to", "spend_up_to", "--source", "claude", "--limit", "higher limit", "another source")
# Names that hold the word of the other source and are no hint to it: the two tasks an agent has, which the
# owner named after who writes what, in each form a file writes them.
NO_HINT = ("translate-pages-strings-claude", "translate_pages_strings_claude", "translatepagesstringsclaude",
           "translate-strings-claude", "translate_strings_claude", "translatestringsclaude")


def without_names(text):
    """A text in small letters, with the names taken out that hold the other source's word and hint at nothing.
    The longer name first: the shorter one is no part of it, but a rule that rests on that would break in
    silence with the next name."""
    text = text.lower()
    for name in sorted(NO_HINT, key=len, reverse=True):
        text = text.replace(name, "")
    return text


def test_W27_no_way_round_in_a_message():
    files = [*PACKAGE.rglob("*.py"), *PACKAGE.rglob("*.mjs"), *PACKAGE.rglob("*.md")]
    assert len(files) >= 10
    for file in files:
        text = without_names(file.read_text())
        for way in WAYS_ROUND:
            assert way not in text, f"{file.name} names {way}"


def test_W27_a_task_name_is_no_leave_to_name_the_other_source():
    assert "claude" not in without_names("the task `translate-strings-claude` of TranslateStringsClaudeTask")
    for hint in ("type --source claude", "give it to Claude", "claude takes the rest"):
        assert "claude" in without_names(hint)


def test_W27_a_stop_names_no_way_on(tmp_path):
    stops = []
    full = stated(tmp_path / "a", 10000)
    for refused in (full.check, lambda: full.room(5), lambda: full.hold(5),
                    lambda: full.wrap(lambda model, input: None)(GEMMA, INPUT)):
        with pytest.raises(budget.BudgetError) as stop:
            refused()
        stops.append(str(stop.value))
    raised = stated(tmp_path / "b", 20000, session=card(tmp_path / "b", 20000))
    with pytest.raises(budget.BudgetError) as stop:
        raised.check()
    stops.append(str(stop.value))
    with pytest.raises(ValueError) as wrong:
        budget.parse_limit("many")
    for said in [*stops, str(wrong.value)]:
        assert "--" not in said and "Run again" not in said and "limit for" not in said
    assert all(said.endswith("Nothing else takes over. Texts already written are kept.") for said in stops)
    assert stops[1] == ("stopped: today's neuron budget is used up: 10,000 of 10,000 used, and the next text can cost "
                        "up to 5. Nothing else takes over. Texts already written are kept.")
