"""Lisan, the translation of a book that kitap builds.

A model of Cloudflare Workers AI writes a first draft of a text, under a daily budget that stops the work before
money is spent, and a check holds the links of each draft against its English. Nothing here stamps a text or
shows it: a draft waits for a reviewer.

Nothing here knows one book from another, or a story's page from a glossary's entry: the work is on a unit
(lisan.unit), and a book says what its units are."""

from pathlib import Path

# The notes every book's agents share. A task's signal names the file of its work.
AGENTS = Path(__file__).parent / "agents"
