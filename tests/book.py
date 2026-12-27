"""A small book in a temporary folder, the template's workflow loaded in Winslow for it, and stand-ins for
everything a run reaches: Cloudflare, the day's ledger, kitap's command, the agents and a launcher's rounds.

The launcher of a book is not here: `Rounds` does what its rounds do, in the same order, on a live workflow
object with no server and no process. An agent is a function that is called with the book and its task."""

import json
import logging
import shutil
import stat
import sys
from pathlib import Path

from winslow.orchestrator import Orchestrator
from winslow.review import Reviewer
from winslow.session import Session
from winslow.task.status import unsatisfied

from helpers import GEMMA, T0, Cutter, failing, figure, good, patient
from lisan import budget, cloudflare, constraints, doors, launch, models, record
from lisan.pages import StoryPages

TEMPLATE = Path(__file__).parents[1] / "book"
# What stands for the token in the server's environment. No request leaves a test: tests/conftest.py refuses one.
TOKEN = "FAKE-TOKEN-0123456789"
STORY = "a-story"
PAGES = {
    "010-rhine/010-metz": "## The siege of [Metz](@metz)\n\nThe army reached the town. It waited there.\n",
    "010-rhine/020-sedan": "The road to [Sedan](@sedan) was open.\n\nThe king rode north with his guard.\n",
    "020-paris": "@image paris-walls\n\nThe city held its walls for a winter.\n",
}
# The stand-in for the book's kitap command, with what the real one does that a test can lean on:
# - `--check --json` ends with a line and no JSON where story.yaml does not list the language; else it prints a
#   problem of the kind `text` for each page with no text in the language, and the problems a test wrote.
# - `--stamp` writes kitap's stamps of the English for each page that has a text with as many blocks as its
#   English, and nothing where the language is not listed; it ends well in both cases, as the real one does.
# A test can make it fail, print a file's text, print its environment, or write a text while it stamps.
BINARY = '''#!@PYTHON@
import json, os, re, sys
from pathlib import Path
sys.path.insert(0, "@TESTS@")
from helpers import Cutter
args = sys.argv[1:]
lang, story = args[1], args[args.index("--story") + 1]
fake, folder = Path(".fake"), Path("content") / story
fake.mkdir(exist_ok=True)
with (fake / "calls").open("a") as calls:
    calls.write(" ".join(args) + "\\n")
if (fake / "says").exists():
    sys.exit((fake / "says").read_text())
if (fake / "print-env").exists():
    sys.exit("\\n".join(f"{name}={value}" for name, value in os.environ.items()))
listed = re.search(r"^languages: \\[(.*?)\\]", (folder / "story.yaml").read_text(), re.M).group(1).split(", ")
pages = sorted(file.parent.parent for file in folder.glob("pages/**/text/en.md"))
if "--check" in args:
    if lang not in listed:
        sys.exit(f"add {lang} to languages in story.yaml")
    answer = fake / "check.txt"
    if answer.exists() and not answer.read_text().lstrip().startswith("["):
        print(answer.read_text())
        sys.exit(0)
    problems = [{"where": str(page.relative_to(folder)), "kind": "text", "line": f"no text/{lang}.md"}
                for page in pages if not (page / "text" / f"{lang}.md").exists()]
    print(json.dumps(problems + (json.loads(answer.read_text()) if answer.exists() else [])))
elif "--stamp" in args:
    if (fake / "no-stamp").exists():
        sys.exit("the store has no upload of the story")
    if (fake / "during-stamp").exists():
        path, text = (fake / "during-stamp").read_text().split("\\n", 1)
        Path(path).write_text(text)
    if lang not in listed:
        sys.exit(0)
    lines = []
    for page in pages:
        english, text = (page / "text" / "en.md").read_text(), page / "text" / f"{lang}.md"
        if text.exists() and len(Cutter.cut(text.read_text())) == len(Cutter.cut(english)):
            lines.append(f"  {re.sub(r'^[0-9]+-', '', page.name)}: [{', '.join(Cutter.stamps(english))}]\\n")
    out = folder / "i18n" / "stamps" / f"{lang}.yaml"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("# stamps\\npages:\\n" + "".join(lines) + "strings: []\\n")
'''.replace("@PYTHON@", sys.executable).replace("@TESTS@", str(Path(__file__).parent))
NAME_FINDER = '''from lisan import tasks
from lisan.tasks import BookTask


class FindNameForms(tasks.FindNameFormsTask, BookTask):
    pass
'''


class Lines(logging.Handler):
    def __init__(self, lines):
        super().__init__()
        self.lines = lines

    def emit(self, record):
        self.lines.append(record.getMessage())


class Book:
    """`names`: the book keeps name forms, and each language lacks one until its finder wrote it. `used` is
    the day's figure as Cloudflare gives it. `cost` is what each call to a model costs: by default its whole
    ceiling, so a test knows to the text where a day's room ends."""

    def __init__(self, tmp_path, monkeypatch, pages=None, names=False, used=0, cost=None):
        self.root, self.ledger, self.monkeypatch = tmp_path / "book", tmp_path / "ledger", monkeypatch
        self.folder = self.root / "content" / STORY
        self.clock, self.used, self.cost, self.calls, self.figures = T0, used, cost, [], 0
        # What a model answers for a text, and a failure to give in the place of an answer.
        self.answer, self.fails, self.logged = (lambda english: english), None, []
        shutil.copytree(TEMPLATE / "workflows", self.root / "workflows")
        if names:
            finder = self.root / "workflows" / "translation" / "tasks" / "name_finder"
            finder.mkdir()
            (finder / "tasks.py").write_text(NAME_FINDER)
            monkeypatch.setattr(StoryPages, "names_lacking", lambda unit, lang: (
                [] if (unit.folder / "names" / lang).exists() else ["Bazaine has no form"]))
        for page, english in (pages or PAGES).items():
            file = self.folder / "pages" / page / "text" / "en.md"
            file.parent.mkdir(parents=True)
            file.write_text(english)
        (self.folder / "story.yaml").write_text(
            f"# One story.\nid: {STORY}\nlanguages: [en]   # as the author left it\ndefault_language: en\n")
        binary = self.root / "node_modules" / ".bin" / "kitap"
        binary.parent.mkdir(parents=True)
        binary.write_text(BINARY)
        binary.chmod(binary.stat().st_mode | stat.S_IXUSR)
        # The package routes one language. The tests of a run in two languages route a second one here.
        monkeypatch.setitem(models.ROUTES, "de", "gemma-4")
        monkeypatch.setenv(cloudflare.TOKEN_VARIABLE, TOKEN)
        # What the tasks log, the guard's lines among it: `logged` holds each line.
        log = logging.getLogger("winslow.runs.task")
        monkeypatch.setattr(log, "handlers", [*log.handlers, Lines(self.logged)])
        monkeypatch.setattr(log, "level", logging.INFO)
        monkeypatch.chdir(self.root)
        monkeypatch.setattr(doors, "budget", self.budget)
        monkeypatch.setattr(doors, "blocks", lambda unit: Cutter)
        monkeypatch.setattr(doors, "send", self.send)
        # No review waits for its work to be quiet, but in the test of that gate.
        monkeypatch.setattr(constraints, "QUIET", 0)

    # the doors -------------------------------------------------------------------------------------------------

    def budget(self, card=None):
        return budget.Budget(session=card or doors.card_name(self.root, STORY), dir=self.ledger,
                             now=lambda: self.clock, send=self.send, wait=patient(), warn=self.logged.append)

    def send(self, url, **kwargs):
        if url.endswith("/graphql"):
            self.figures += 1
            if isinstance(self.used, Exception):
                raise self.used
            return figure(self.used)
        english = kwargs["json"]["messages"][1]["content"].removeprefix("<page>\n").removesuffix("\n</page>")
        self.calls.append(english)
        cost = budget.ceiling(GEMMA, kwargs["json"]) if self.cost is None else self.cost
        return (self.fails(english) if self.fails else None) or good(cost, answer=self.answer(english))

    def unit(self):
        return StoryPages(self.root, STORY)

    def most(self, lang="tr"):
        """The ceiling of each text of the language, in the unit's order."""
        unit = self.unit()
        return [constraints.most(unit, text, lang, doors.blocks) for text in unit.texts()]

    def room_for(self, **texts):
        """Sets the day's figure so that so many texts of each language fit, `tr=3, de=1`, and no more."""
        self.used = 10000 - sum(sum(self.most(lang)[:count]) for lang, count in texts.items()) - 0.5

    # the disk --------------------------------------------------------------------------------------------------

    def text(self, id, lang):
        return next(text for text in self.unit().texts() if text.id == id).target(lang)

    def write(self, lang, ids=None, by=lambda english: english):
        """Texts as a person or an agent writes them: no line of the record."""
        for text in self.unit().texts():
            if ids is None or text.id in ids:
                text.target(lang).write_text(by(text.source.read_text()))

    def stamps(self, lang, ids=None):
        file = self.folder / "i18n" / "stamps" / f"{lang}.yaml"
        file.parent.mkdir(parents=True, exist_ok=True)
        texts = [text for text in self.unit().texts() if ids is None or text.id in ids]
        file.write_text("pages:\n" + "".join(
            f"  {text.id}: [{', '.join(Cutter.stamps(text.source.read_text()))}]\n" for text in texts))

    def record(self, lang):
        return record.lines(self.folder, lang)

    def languages(self):
        return self.unit()._story()["languages"]

    def commands(self):
        calls = self.root / ".fake" / "calls"
        return calls.read_text().splitlines() if calls.exists() else []

    def kitap_finds(self, problems):
        fake = self.root / ".fake"
        fake.mkdir(exist_ok=True)
        (fake / "check.txt").write_text(problems if isinstance(problems, str) else json.dumps(problems))

    # Winslow ---------------------------------------------------------------------------------------------------

    def load(self, source, *languages, into_stamped=False):
        """The workflow for a run, as `winslow show --initialize` builds it: a new session on the same disk."""
        for name in [name for name in sys.modules if name == "workflows" or name.startswith("workflows.")]:
            del sys.modules[name]
        argv = ["winslow", "show", "--workflow", "translation", "--initialize", "--story", STORY,
                "--source", source, "--languages", *languages, *(["--into-stamped"] if into_stamped else [])]
        self.monkeypatch.setattr(sys, "argv", argv)
        base, unknown = Orchestrator.parse_args()
        orchestrator = Orchestrator(base, unknown_args=unknown)
        orchestrator.workflow_registry.collect_classes(orchestrator.directory)
        orchestrator._collect_caches()
        kind = orchestrator.workflow_registry["translation"]
        workflow = kind(orchestrator.orchestrator_config, orchestrator._parse_workflow_args(kind),
                        root_dir=orchestrator.directory)
        workflow.initialize_tasks()
        Session(workflow)
        workflow.runner.check_eligibility(workflow.tasks)
        return workflow

    def rounds(self, source, *languages, agents=None, limit=None, **options):
        return Rounds(self, self.load(source, *languages, **options), source, languages, agents or AGENTS, limit)


def label(task):
    lang = getattr(task, "lang", None)
    return f"{task.get_name()}-{lang}" if lang else task.get_name()


class Rounds:
    """One run of a launcher: its rounds on a session, with its run card.

    A round checks every task, runs each FAILED task that nothing holds, checks again where it ran one, asks
    lisan.launch.before_agents, and then starts an agent for each agent name with a task that asks. `recheck`
    and `ask` switch the two steps of the stop off, for the tests that show what each is for.

    It is not a book's launcher, and differs from one where a test cannot follow: an agent here is a function
    that ends before the next step, so no two agents work at once and none is at work when a stop comes; an
    agent name is started once for the same ask; the launcher and the server are one process, with one
    environment and one folder; and the card is ticked once a round on a clock that a test moves."""

    def __init__(self, book, workflow, source, languages, agents, limit=None):
        self.book, self.workflow, self.source, self.languages = book, workflow, source, list(languages)
        self.agents, self.started, self.ran, self.last, self.said = agents, [], [], {}, None
        self.recheck = self.ask = True
        self.asked, self.waits = {}, {}
        self.card = launch.Card(book.root, STORY, limit, dir=book.ledger, now=lambda: book.clock).open()

    def tasks(self):
        return {label(task): task for task in self.workflow.tasks}

    def batch(self, mode, tasks):
        said, runner = {}, type(self.workflow.runner)
        original = runner.set_status

        def set_status(inner, task, status, batch_uuid, *args, **more):
            said[task.identity_key] = (more.get("message"), more.get("context"))
            return original(inner, task, status, batch_uuid, *args, **more)

        runner.set_status = set_status
        try:
            getattr(self.workflow.runner, mode)(tasks)
        finally:
            runner.set_status = original
        for task in tasks:
            message, context = said.get(task.identity_key, (None, None))
            self.last[label(task)] = (str(self.workflow.store[task]), message, context)
        return self.last

    def check(self):
        """One check of every task: {label: (status, message, context)}."""
        self.last = {}
        return self.batch("check", list(self.workflow.tasks))

    def status(self, name):
        return self.last[name][0]

    def asking(self):
        return sorted(name for name, (status, _, _) in self.last.items() if status == "ACTION REQUIRED")

    def held(self, task):
        """Why Winslow would refuse a run of the task, as its tool `runnability` says it, or None. As a book's
        launcher reads it: only a gate that says no holds a task. One that raised does not."""
        store = self.workflow.store
        waits = unsatisfied(task.dependent_tasks, store)
        if waits:
            return f"it waits for {label(waits[0])}"
        gates, can_run = self.workflow.runner.gate_results(task)
        shut = next((gate for gate in (*gates, can_run) if gate.passed is False), None)
        return f"its gate {shut.name} refuses the run: {shut.message}" if shut else None

    def ending(self):
        """The line the launcher ends with where a task is left."""
        return launch.last_line({name: (status, message) for name, (status, message, _) in self.check().items()})

    def round(self):
        """Returns the agent names it started."""
        self.card.tick()
        self.check()
        failed = [task for name, task in self.tasks().items() if self.status(name) == "FAILED"]
        self.waits = {label(task): why for task in failed if (why := self.held(task))}
        # As a launcher does: every FAILED task that nothing holds is run, in every round, however often it
        # failed before. So a task that cannot get on must be held by a gate, or it is paid for in each round.
        free = [task for task in failed if label(task) not in self.waits]
        if free:
            self.batch("run", free)
            self.ran += [label(task) for task in free]
            if self.recheck:
                self.check()
        self.said = launch.before_agents(self.book.root, STORY, self.source, self.languages, card=self.card) \
            if self.ask else None
        if self.said:
            return []
        started = []
        for agent in dict.fromkeys(task.get_agent_name() for task in self.workflow.tasks):
            mine = [task for name, task in self.tasks().items()
                    if task.get_agent_name() == agent and self.status(name) == "ACTION REQUIRED"]
            asks = [(label(task), self.last[label(task)][1]) for task in mine]
            # As a launcher does: an agent whose tasks ask the same thing after its run is started no more.
            if not mine or self.asked.get(agent) == asks:
                continue
            self.asked[agent] = asks
            started.append(agent)
            self.agents[next(iter(mine[0].get_groups()))](self.book, mine)
        self.started += started
        return started

    def go(self, most=30):
        """Rounds until one neither runs a task nor starts an agent. Returns the statuses of the last check."""
        for _ in range(most):
            ran = len(self.ran)
            if not self.round() and len(self.ran) == ran:
                return {name: status for name, (status, _, _) in self.check().items()}
        raise AssertionError(f"the rounds do not end: ran {self.ran[-6:]}, started {self.started[-6:]}")

    def close(self):
        self.card.close()


# The agents ------------------------------------------------------------------------------------------------------

def find_names(book, tasks):
    for task in tasks:
        (book.folder / "names" / task.lang).parent.mkdir(exist_ok=True)
        (book.folder / "names" / task.lang).write_text("Bazaine = Bazaine\n")


def translate(book, tasks):
    """The translator: the catalogue, and with the task `translate-pages-strings-claude` the texts too."""
    for task in tasks:
        if task.get_name() == "translate-pages-strings-claude":
            book.write(task.lang, [text.id for text in book.unit().missing(task.lang)])
        catalogue = book.folder / "i18n" / f"{task.lang}.yaml"
        catalogue.parent.mkdir(parents=True, exist_ok=True)
        catalogue.write_text('# The siege\ntitle: "Kusatma"\n')


def review(book, tasks):
    """A reviewer that passes the work as it stands."""
    for task in tasks:
        assert isinstance(task, Reviewer)
        task.write_review({}, task.get_fingerprints())


AGENTS = {"name-finder": find_names, "translator": translate, "translation-reviewer": review}

__all__ = ["AGENTS", "Book", "PAGES", "Rounds", "STORY", "TOKEN", "failing", "label"]
