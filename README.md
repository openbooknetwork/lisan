# Lisan

The translation of an Open Book Network book: a model's first draft of each text, under a daily budget, with its
links checked.

## The rule of the package

**Cloudflare is a translation service and nothing more. Everything else is Claude.**

- A Cloudflare model does one thing: it translates a text it is given.
- Name forms, the review, every fix and anything else that needs judgement are Claude's.
- When the day's budget is used up, the flow stops and reports. It never hands the work to Claude by itself.

Code here counts and compares. It never chooses a word: which word carries a link, or whether a line is the
model's own, is a question of meaning.

## What is here

The library, the Winslow tasks and gates built on it, and the template a book copies.

| Module | What it holds |
|---|---|
| `lisan.models` | the chat models, and `ROUTES`: which model writes which language |
| `lisan.languages` | the language codes and the name a model is given for each |
| `lisan.cloudflare` | one call to Workers AI, one try |
| `lisan.budget` | the day's ledger, the guard around every call, the run card |
| `lisan.text` | a block cut to a model's size, an answer cleaned, sentences counted |
| `lisan.links` | the link check, the one repair, the choice between an answer and its retry |
| `lisan.kitap`, `blocks.mjs` | a text's blocks and stamps, by kitap's own code |
| `lisan.unit`, `lisan.pages` | the unit of work, and a story's pages as one |
| `lisan.record` | the record of what a model wrote: a text with a line is not yet reviewed |
| `lisan.draft` | a text into a language: plan, calls, retry, write |
| `lisan.tasks` | the abstract Winslow tasks of a translation: a book's workflow makes them its own |
| `lisan.constraints` | the gates: what refuses a run, and what holds everything after a stop |
| `lisan.launch` | what a book's launcher calls: the refusals, the run card, the question before agents |
| `lisan.doors` | the three ways out of a task, each one name: the budget, kitap's blocks, the HTTP call |
| `lisan.no_unreviewed` | the check of a book's CI: no translated text in git without its review's stamp |
| `lisan/agents/` | the notes every book's reviewer and translator read (`python -m lisan agents`) |
| `book/` | the template: `workflows/translation/`, the role files, the command, the CI script |

A language with no line in `ROUTES` is written by no model. No language falls back to another, or to another
model. Today `tr`, `ja`, `zh-CN` and `ru` have a line, all to `gemma-4`, each by the owner's word.

## The workflow

A run names a story, a source and its languages: `--source cloudflare --languages tr de`. Neither has a default.

| Task | With a model | With an agent |
|---|---|---|
| `read-budget` | reads the day's figure; makes no paid call | skipped |
| `find-name-forms-<lang>` | an agent, where the book keeps name forms | the same |
| `translate-pages-cloudflare-<lang>` | the model drafts each missing text; it never asks for an agent | skipped |
| `list-language-<lang>` | `story.yaml` lists the language, once it is drafted whole | once the names are found |
| `translate-pages-strings-claude-<lang>` | skipped | the translator, as before this workflow |
| `translate-strings-claude-<lang>` | the translator writes the catalogues alone | skipped |
| `review-translation-<lang>` | the reviewer reads every text, the record's blocks first | the reviewer |
| `check-translation-<lang>` | kitap's check, once for each review that passed | the same |
| `stamp-<lang>` | the one place that stamps | the same |

**The stop.** When the next text does not fit the day, the draft's run ends and everything after it is held:

1. Winslow: `RunGoesOn` blocks the listing, the strings and the review of every language of the run, also of a
   language that is drafted whole. The draft is held by `RoomForNextText` and costs no run.
2. The launcher: straight before it starts any agent it asks `lisan.launch.before_agents`, which reads the disk
   and the ledger at that moment. An answer of Winslow's can be older than the run that met the stop.
3. The notes: the command's three sentences. The overseer starts nothing and runs nothing a second time.

No line of the package names a way round the stop, and `tests/test_messages.py` holds that.

**A stop hands nothing on, in a later run either.** `read-budget` begins the record of each language it gives
to a model, `<story>/i18n/machine/<lang>.yaml`, before the first text. While such a language has a text left
for the model, a run with an agent as the source is refused for it: "tr was given to a model: 2 texts are left
for it". The record on the disk decides this, not a note.

**A failed text is sent once.** A text whose call failed is not sent again while the launcher's run card
lives, and not with no card at all. A new run of the launcher sends it once more and says so in a line.

**kitap gets no token.** kitap's command and Node are started with an environment that has no token, and what
they print passes the token filter before it is read.

**The review waits for quiet.** It starts when the language's texts and catalogues have stood for two
minutes, so a translator at its last checks and a reviewer do not write the same files.

**The stamp looks twice.** kitap builds for up to half an hour and stamps what stands at the end. After it,
the stamp task asks again whether the review stands for the work as it is; where it does not, the stamps are
put back as they were and the record stays. A command of kitap that fails is kept with its line for the work
as it stands, so it is not built again in every round; a new run of the launcher asks once more.

**The reviewer gets a reviewer's lines.** Of kitap's check, a text with no translation is given to no agent.
A held text has none by design. One that no unit holds back blocks the stamp with a line for a person.

**A stamped language whose English moved is refused**, with either source: kitap's stamp would mark every
old page as up to date. That update comes first, and a person starts it.

**A language that is stamped and has no line of the record is settled.** Its tasks are complete, and nothing
of it asks an agent, also where its English changed since. Bringing it up to date is a person's to start.

**A model writes where no reviewed text stands.** A run with a model is refused for a language where a text
is left for the model in a folder whose stamps hold a text, unless the run says `--into-stamped`, and for a
language with texts this workflow did not write. A story's pages share one folder. A glossary entry has its
own, so an entry that is new to a language is drafted beside pages that are stamped.

### A book takes it up

It copies `book/workflows/translation/`, the two role files, the command and `scripts/no_unreviewed.py`, and
ignores `i18n/machine/` and `.cache/`. Its tasks name its own unit where it has one (rules and name forms), and
`FindNameFormsTask` where it keeps name forms. Its launcher calls `launch.refusal` before anything,
keeps a `launch.Card` for its run, asks `launch.before_agents` with the book's own units before it starts
agents, starts each agent with `launch.agent_env`, and ends with `launch.last_line` where a task is left. Its
CI runs `python3 scripts/no_unreviewed.py` before the build; old translations with no stamps are listed in
`scripts/no_unreviewed.exceptions`, one `<story's folder> <language> <count>` a line.

A unit that keeps name forms raises a `LookupError` where it cannot know a story's names. Every task that
waits for the names is then blocked with its line, and no name finder is started for it.

**A run of two units.** A book with a glossary translates a story's pages and the entries of its glossary in
one run ([sozluk](https://github.com/openbooknetwork/sozluk), `sozluk.translation`). Every task names both
units in `unit_kinds`, and a task that works on one of them names it in `own_kinds`: each unit has a draft, a
translator and a reviewer of its own. What is one for the run is read from every unit: whether the run may be
made, whether it is stopped, the order of its languages, kitap's check and the stamp, which waits for the
reviewer of each unit. A unit says which of kitap's problems are its own (`owns`), so each goes to one
reviewer, and which stand by a decision it reads from the disk (`accepts`). A unit whose reviewer reads nothing
in a run is at rest (`at_rest`), as a story's pages that have their stamps: what is wrong in it is asked of the
reviewer that still works, so nothing that holds the stamp is asked of nobody. A unit names what makes a run
of it impossible before any call (`unready`), and what kitap's check reads of its work that no stamp sees
(`extra_fingerprint`). A unit names the texts an agent's work will free for the model (`awaited`), as a
glossary's entries wait for their terms: the day's figure is read for them, no later language starts before
them, and the agent that frees them starts only on a day with room for all of them. The stop is asked unit
by unit, in the order of `unit_kinds`, which is the order the
drafts run in. `python -m lisan plan` counts one unit: for a story with a glossary, run it a second time with
`--unit` naming the book's unit of entries. A story whose texts bind a
glossary word is refused where no unit of the run translates its glossary. A model is never shown a binding:
the English goes out with the bound word written plain, since which word of a translation takes the link is
an agent's choice.

With `--session`, a book's launcher takes the workflow and the story from the session's manifest and ends
where another was typed: the word typed decides whether the run gets these locks at all.

**Before a book that uses lisan reaches its main branch.** While lisan is built beside a book, the book takes
it as a path source, `lisan = { path = "../lisan" }`. That works on one machine. On main it breaks `uv sync`
wherever the folder is missing, and a launcher that imports lisan then starts no workflow at all. So, in
this order: commit lisan (it has no commit and no remote yet), push it, tag it, and name the tag in the book's
`pyproject.toml`. history keeps its pull request red until then (`scripts/no-path-sources.sh`).

**Open.** Nothing here refuses a Winslow server that an agent started, which then holds the token where the
agents of that session can read it. The launcher's refusal reads the launcher's own environment and no more.
The owner decides whether the server gets that lock.

The check task needs a kitap whose `i18n <lang> --check` takes `--json`. With an older kitap the check ends
with one line and nothing is stamped.

## The budget

The account has 10,000 free neurons a day, reset at 00:00 UTC. It is on a paid plan, so Cloudflare never refuses
a call for the budget: the stop is made here, before a call is sent.

- The count is a ledger outside every repository, `~/.cache/openbook-translate/<account>/<day>.json`. Every
  book of the machine shares it. No env variable moves it.
- Each call holds the most it can cost before it is sent, and the true cost replaces the hold after.
- The day's use is read from Cloudflare's own figure. Where it cannot be read, nothing runs.
- A text that is written is kept. A second run pays nothing for it.

### For the owner: after a stop

No agent is told to read this part.

- Run again after 00:00 UTC, when the free allowance is new. Texts already written are kept.
- Or type a higher limit for one run on the launcher, `--spend-up-to <neurons>`. This README is the one place
  that names the option: the launcher's own comment and its `--help` do not, since agents read both. Beside it
  the launcher takes `--into-stamped`. The limit lives in a run card,
  `<ledger folder>/runs/<story>-<checkout>.json`, for as long as that launcher runs. No file of a repo and no env
  variable holds it, so no later run inherits it.
- What the card does not defend against: it is a file of yours, so any program that runs as you can write
  one. The launcher keeps its own card in memory and writes it again each 30 seconds. Where it finds another
  card under its name, it removes the card and ends its run. A program that forges a card on purpose can so
  hold a higher limit for up to 30 seconds. Such a program could as well use your token itself.
- To give a language a model began to an agent, delete its record, `<story>/i18n/machine/<lang>.yaml`, by
  hand. Nothing does that for you: after a stop the work is the model's until you say otherwise.
- A check or a stamp of kitap that failed is kept under `.cache/lisan/` for the work as it stands and is not
  run again in the same run of the launcher. Start the launcher again once the cause is gone.
- A ledger lock left behind by a killed process stops a run after 10 seconds with the lock's path. Remove the
  file when no translation is running. Nobody takes a lock over.
- A process killed in the middle of a line of the record, `<story>/i18n/machine/<lang>.yaml`, leaves half a
  line. Every run on that story then stops with the file's name and the line's number. Delete that one line
  by hand: its text is then drafted again. No code skips such a line, since a lost line would let its text
  pass as reviewed.

## The account and the token

Two variables, both from the environment alone. There is no `.env` file, and no code holds either value.

`CLOUDFLARE_ACCOUNT_ID` is the id of the Cloudflare account, 32 characters of 0-9 and a-f. It is no
secret. It is Cloudflare's own name for the id; no other name is read, `CF_ACCOUNT_ID` neither. A run reads
it once: the address of each request, the query of the day's figure and the ledger's folder,
`~/.cache/openbook-translate/<account>/`, come from that one value. So another id is another quota with
another ledger, never the same account with an empty ledger. It is set in the shell of the Winslow server,
in the shell of a launcher whose source is Cloudflare, and for `python -m lisan budget` and `plan`. A run
whose source is an agent needs neither variable. A missing or wrong id ends a run before any request.

`CLOUDFLARE_TRANSLATION_TOKEN`, from the environment alone, with the account permissions "Workers AI: Read" and
"Account Analytics: Read". It is read at the moment of a call and never printed, logged or stored. There is no
`.env` file. It is set in the server's shell alone: a launcher that holds it ends at once. White space around
it is cut off. A token with a space, a line break or a character outside ASCII
in it is refused before any request, in words that do not quote it. Every text of the HTTP layer has the token
taken out before it goes into an error, a log line or the record.

## Commands

They make no paid call and write nothing into a book.

    uv run python -m lisan models
    uv run python -m lisan budget
    uv run python -m lisan links --root <book> [--story <id>] [--langs tr,de] [--in <drafts>] [--summary]
    uv run python -m lisan plan --root <book> --story <id> --langs tr [--unit module:Class]

`plan` reads the day's figure from Cloudflare, so it needs the token, and it writes that figure into the day's
ledger, as a run does. Give it the book's own unit with `--unit`: a book's unit adds its rules and name forms
to every call. Without it the plan counts kitap's rules alone and says so in its first line, and that count is
lower than what the book's run will hold.

## Tests

    uv run pytest

No test reaches the network: each gives its own stand-in for the HTTP layer, and `tests/conftest.py` makes a real
request fail. Blocks are kitap's code, so the tests of `blocks.mjs` against a real kitap need a book. Without
one they are skipped, and the run ends with a notice that says so. The full run is:

    LISAN_BOOK=../history uv run pytest

The tasks are tested on a small book in a temporary folder (`tests/book.py`), with the template's workflow
loaded in Winslow, a stand-in for kitap's command, and agents that are functions. Each test is named by its row
of the parity checklist.

`tests/golden/` holds what the Node prototype answered for each input (`make.mjs` wrote it), and
`tests/test_golden.py` replays it.
