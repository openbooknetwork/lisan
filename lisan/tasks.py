"""The tasks of a translation, for a book's own workflow to take up. Each is abstract. A book's
`workflows/translation/` names a task of its own for each, on the base its other workflows start from, and says
what depends on what (book/workflows/translation/ is a copy to start from):

    from lisan import tasks
    from lisan.tasks import BookTask          # or the book's own base

    class TranslatePagesCloudflare(tasks.TranslatePagesCloudflareTask, BookTask):
        dependencies = ReadBudget

One language is a chain of tasks, one instance for each language the run names. A page is a file and a line of
the record, never a task. The texts are written by one of two sources, which the run names: a model, in a task
with `run` that never asks for an agent, or an agent, as a translation was made before this workflow.

What orders the chain is the disk, read in each task's `can_check` and in the gates of lisan.constraints: Winslow
holds back only a run for a dependency. The dependencies a book declares give the reviewer its producers and a
run its order.

A book overrides what it does its own way: its units (`unit_kinds`), and how it judges that a review passed
(`review_passed`)."""

import functools
import inspect
from pathlib import Path

from winslow import Parameter, Producer, Reviewer, Task
from winslow.exceptions import TaskSignal

from . import AGENTS, cloudflare, constraints, doors, draft, kitap, record
from .budget import Budget, StopError
from .constraints import (FAULTS, STOPPED, CheckHolds, EarlierLanguagesDrafted, LinksHold, NotFailedAsItStands,
                          NothingFailedThisRun, Quiet, RoomForNextText, RunAllowed, RunGoesOn, StartsToday,
                          ahead, binaries, fingerprint, first, for_a_reviewer, forget, keep, kept_failure, kept_problems,
                          left, link_lines, plain, stop_line, unknown_gaps, work_key)
from .kitap import KitapError
from .models import route
from .pages import StoryPages
from .unit import stamps_file as unit_stamps_file

# kitap's guides, which every book has installed: the steps of a translation and of its review.
GUIDES = "node_modules/@openbooknetwork/kitap/agents"
NO_TOKEN = "the token is not in the server's environment: the owner starts the server from a shell that has it"
NO_ACCOUNT = (f"{cloudflare.ACCOUNT_VARIABLE} is not in the server's environment: the owner sets it to the id of the "
              "Cloudflare account, in the shell the server is started from, beside the token")
NO_FIGURE = ("today's figure is not in the ledger: where a run could not read it, the token needs the permission "
             "Account Analytics: Read")


def gate(method):
    """A `can_check` or a `check` that never raises: what the disk, the guard or kitap refuse blocks the task
    with their line. An error would end the task as ERROR, which says nothing a person can act on."""
    @functools.wraps(method)
    def guarded(self):
        try:
            return method(self)
        except TaskSignal:
            raise
        except FAULTS as error:
            self.block(plain(error))
    return guarded


def shown(path, root):
    """A path as a signal names it: from the book's folder where it lies inside, in full where it does not."""
    path, root = Path(path).resolve(), Path(root).resolve()
    return str(path.relative_to(root)) if path.is_relative_to(root) else str(path)


class BookTask(Task):
    """A base for a book that has none of its own: the book's own instructions of a task, and signals that name
    what the task's agent works on."""

    class Meta:
        abstract = True

    @property
    def instructions(self):
        """The book's own instructions of the task: the markdown file beside the task's source that has the
        task's name, `translate_strings_claude.md` for `translate-strings-claude`. Nothing where the book has none."""
        file = Path(inspect.getsourcefile(type(self))).with_name(f"{self.get_name().replace('-', '_')}.md")
        return shown(file, Path.cwd()) if file.is_file() else None

    def agent_context(self):
        return {}

    def _with_agent_context(self, context):
        try:
            own = self.agent_context()
        except Exception as error:  # noqa: BLE001 - a broken file never hides the status
            own = {"context_error": f"{type(error).__name__}: {error}"}
        return {**own, **(context or {})}

    def block(self, msg, context=None):
        super().block(msg, context=self._with_agent_context(context))

    def fail(self, msg, context=None):
        super().fail(msg, context=self._with_agent_context(context))

    def require_action(self, msg, context=None):
        super().require_action(msg, context=self._with_agent_context(context))


class TranslationTask(Task):
    """What every task of a translation has: the run's options, the units it works on, and its doors to the
    ledger and to kitap's cutter."""

    class Meta:
        abstract = True

    # The units of a story, each called with the book's folder and the story's name. A book with rules, name
    # forms or a command of its own gives its own class.
    unit_kinds = (StoryPages,)
    # Of those, the kinds this task works on, where it is not all of them: a book with a glossary has a draft,
    # a translator and a reviewer for each unit, and one budget, one check of kitap and one stamp for both.
    own_kinds = None
    checkability_constraints = RunAllowed
    # "model" for a task that exists only where a model writes the texts, "agent" for one that exists only
    # where an agent does. Winslow marks a task of the other side SKIPPED.
    side = None

    def __init_subclass__(cls, **options):
        """Whatever the gates read once for a batch is read again around a run: a run writes texts, the
        ledger or a stamp, and a gate that answered from before it would answer for a disk that is gone."""
        super().__init_subclass__(**options)
        run = cls.__dict__.get("run")
        if run is not None and not getattr(run, "_forgets", False):
            @functools.wraps(run)
            def forgetting(self, *args, **more):
                forget()
                try:
                    return run(self, *args, **more)
                finally:
                    forget()
            forgetting._forgets = True
            cls.run = forgetting

    @property
    def root(self):
        """The book's folder, where Winslow runs."""
        return Path.cwd()

    @property
    def story_name(self):
        return self.workflow_config.story

    @property
    def cf(self):
        return self.workflow_config.source == doors.CLOUDFLARE

    @property
    def languages(self):
        named = self.workflow_config.languages
        return named.replace(",", " ").split() if isinstance(named, str) else list(named)

    @property
    def into_stamped(self):
        return bool(getattr(self.workflow_config, "into_stamped", False))

    def units(self):
        """The units this task works on."""
        return [kind(self.root, self.story_name) for kind in self.own_kinds or self.unit_kinds]

    def run_units(self):
        """Every unit of the run. What is one for the run is read from these, whatever the task works on:
        whether the run may be made, whether it is stopped, the order of its languages, and the work kitap's
        answer is kept for."""
        return [kind(self.root, self.story_name) for kind in self.unit_kinds]

    def budget(self):
        return doors.budget(doors.card_name(self.root, self.story_name))

    def blocks(self, unit):
        return doors.blocks(unit)

    def is_eligible(self):
        return self.side is None or (self.side == "model") == self.cf

    def guides(self, name, shared=None):
        """What a signal names for its agent to read: kitap's guide of the role, the instructions every book
        shares, and the book's own of each where it has them. The book's come first where they differ."""
        own = getattr(self, "instructions", None)
        rules = f"agents/{name}"
        return {"guide": f"{GUIDES}/{name}",
                **({"instructions": shown(AGENTS / shared, self.root)} if shared else {}),
                **({"book_rules": rules} if (self.root / rules).is_file() else {}),
                **({"book_instructions": own} if own else {})}


class LanguageTask(TranslationTask):
    """A task of one language: one instance for each language the run names."""

    class Meta:
        abstract = True

    lang = Parameter()

    @classmethod
    def get_parameters(cls, workflow_config):
        named = workflow_config.languages
        return [{"lang": lang} for lang in (named.replace(",", " ").split() if isinstance(named, str) else named)]

    def depends_on(self, task):
        # a task of the whole story is depended on by every language, a task of a language by its own alone
        return getattr(task, "lang", self.lang) == self.lang

    def settled(self):
        """True where the language is stamped and nothing of it is left for this workflow. Such a language asks
        no agent for anything, also where its English has changed since: an update is a person's to start, and
        a task that asked would be one by the back door."""
        return constraints.settled(self.units(), self.lang)

    def answers_for(self):
        """The units whose faults this task's reviewer is asked for: its own, and each other unit of the run
        that is at rest (Unit.at_rest). The reviewer of a unit at rest reads nothing, so it cannot be asked;
        and the agents that still work are the ones that write, also into a text of the other unit, as a
        glossary's translator binds a word in a page that was stamped."""
        own = self.units()
        kinds = {type(unit) for unit in own}
        return own + [unit for unit in self.run_units() if type(unit) not in kinds and unit.at_rest(self.lang)]

    def names_lacking(self):
        # each once: two units of one story can wait for the same name
        return list(dict.fromkeys(line for unit in self.units() for line in unit.names_lacking(self.lang)))

    def left(self):
        """What a model still has to write of the language. Nothing where an agent writes the texts."""
        return left(self.units(), self.lang, self.blocks) if self.cf else []

    def listed(self):
        return all(unit.listed(self.lang) for unit in self.units())

    def review_passed(self):
        """True when every reviewer of the language passed each producer it reviews, as the work stands now.
        A unit of pages and a unit of entries can each have a reviewer: the stamp is of both, so it waits for
        both."""
        return constraints.review_passed(constraints.reviewers(self))

    def block_until_names(self):
        # A name is needed to write a text. A language with nothing left to write waits for none.
        lacks = [] if self.settled() else self.names_lacking()
        self.block_if(lacks, f"{len(lacks)} names have no form in {self.lang} yet")

    def block_until_drafted(self):
        todo = self.left()
        self.block_if(todo, f"{len(todo)} texts of {self.lang} are not drafted yet")


class ReadBudgetTask(TranslationTask):
    """The day's figure of the account is read from Cloudflare into the ledger, before any agent starts and
    before any call. No name finder starts until today's ledger holds a figure, and a draft cannot open the
    ledger first, since it waits for the names. A run with no token, or with no account's id, ends here. It
    makes no paid call."""

    class Meta:
        abstract = True

    groups = "overseer"
    agent_name = "overseer"
    side = "model"

    def not_begun(self):
        """(home, language) of each record this run still has to begin: one for each folder that holds a text
        left for the model."""
        units = self.units()
        homes = dict.fromkeys((text.home, lang) for lang in self.languages
                              for _, text in left(units, lang, self.blocks))
        return [(home, lang) for home, lang in homes if not record.begun(home, lang)]

    def calls_ahead(self):
        """True where the run has a text for a model, or will have one from an agent's work, as an entry of a
        glossary once its term is found (Unit.awaited): that agent is held until the day's figure is read, so
        it is not paid on a day the model cannot follow."""
        units = self.units()
        return any(ahead(units, lang, self.blocks) for lang in self.languages)

    @gate
    def check(self):
        # With nothing left for a model the run makes no call, so it needs no figure, no token and no account.
        if not self.calls_ahead():
            return True
        # The account first: without its id nothing says which ledger is the day's.
        try:
            cloudflare.read_account()
        except cloudflare.ProviderError as error:
            self.fail(NO_ACCOUNT if "is not set" in str(error) else str(error))
        if self.not_begun():
            return False
        if Budget._counted(self.budget().read()):
            return True
        try:
            cloudflare.read_token()
        except cloudflare.ProviderError:
            self.fail(NO_TOKEN)
        self.fail(NO_FIGURE)

    def run(self):
        # First of all, and before any call: the disk says which languages this run gives to a model. A stop
        # can come before a language's first text is written, and a later run with an agent as the source
        # must still find that the language is the model's (RunAllowed).
        for home, lang in self.not_begun():
            record.begin(home, lang)
        try:
            self.budget().ready()
        except StopError as error:
            # No signal from a run: Winslow takes one as an error. The check that follows says what is missing.
            self.logger.error(plain(error))


class FindNameFormsTask(LanguageTask):
    """The names of the story have their form in the language. Finding a form is a search in sources, so it is
    an agent's work with either source of the texts. A book that keeps name forms takes this task up and names
    its finder; its unit says which names lack."""

    class Meta:
        abstract = True

    groups = "name-finder"
    agent_name = "name-finder-{lang}"
    checkability_constraints = (RunAllowed, StartsToday, RunGoesOn)

    @gate
    def check(self):
        lacks = [] if self.settled() else self.names_lacking()
        if lacks:
            self.require_action(f"{len(lacks)} names have no form in {self.lang}", context={"lacks": first(lacks)})
        return True


class TranslatePagesCloudflareTask(Producer, LanguageTask):
    """A model writes each text the language lacks, under the day's budget (lisan.draft). It never asks for an
    agent, however its run ends: a failed check makes Winslow run it, and where it cannot run it is held. It
    names an agent because a task must name one."""

    class Meta:
        abstract = True

    groups = "overseer"
    agent_name = "overseer"
    side = "model"
    # One language at a time, so a stop leaves whole languages.
    can_run_parallel = False
    runnability_constraints = (EarlierLanguagesDrafted, NothingFailedThisRun, RoomForNextText)

    @gate
    def can_check(self):
        self.block_until_names()
        # Winslow would fail this task for a failure in a review, and a failed task with `run` is run again:
        # the model would be paid to write the same draft. What a reviewer could not fix is a person's to decide.
        failures = self.get_review_failures()
        self.block_if(failures, "the reviewer failed a model's draft: the owner decides",
                      context={"failures": failures})
        return True

    @gate
    def check(self):
        return not self.left()

    def review_fingerprint(self):
        return fingerprint(self.units(), self.lang, self.blocks, ("texts",))

    def run(self):
        budget = self.budget()
        budget.warn = self.logger.warning
        model = route(self.lang)
        for unit in self.units():
            outcome = draft.run(unit, self.lang, model, budget, doors.send, blocks=self.blocks(unit),
                                log=self.logger.info)
            if outcome.stopped:
                # Said by the guard already, once. Nothing is raised: the check that follows says FAILED, and
                # the gates of a run then hold the task.
                return


class ListLanguageTask(LanguageTask):
    """The book shows the story in the language: `story.yaml` lists it. With a model it waits until the language
    is drafted whole, so a stop adds no language that has half its texts."""

    class Meta:
        abstract = True

    groups = "overseer"
    agent_name = "overseer"
    can_run_parallel = False
    checkability_constraints = (RunAllowed, RunGoesOn)

    @gate
    def can_check(self):
        # A language that is stamped and done is shown, whatever else the run waits for.
        if not self.listed() and not self.settled():
            self.block_until_names()
            self.block_until_drafted()
        return True

    @gate
    def check(self):
        return self.listed()

    def run(self):
        # Read once more here: a draft of a later language can meet the stop in the same batch, after the gate
        # of this task was read. No signal from a run, which Winslow takes as an error: the check says the rest.
        line = stop_line(self.units(), self.languages, self.budget(), self.blocks) if self.cf else None
        if line:
            self.logger.warning(f"{STOPPED}: {self.lang} is not listed")
            return
        for unit in self.units():
            unit.list_language(self.lang)


class TranslatePagesStringsClaudeTask(Producer, LanguageTask):
    """An agent translates the story into the language, its texts and its strings, as kitap's guide says. This
    is a translation as it was made before this workflow, now started by a task."""

    class Meta:
        abstract = True

    groups = "translator"
    agent_name = "translator-{lang}"
    side = "agent"

    @gate
    def can_check(self):
        if not self.settled():
            self.block_until_names()
            self.block_if(not self.listed(), f"{self.lang} is not listed yet")
        return True

    def review_fingerprint(self):
        return fingerprint(self.units(), self.lang, self.blocks)

    def agent_context(self):
        return {"task": "translate-pages-strings-claude", "language": self.lang, **self.guides("translator.md")}

    @gate
    def check(self):
        if self.settled():
            return True
        lacks = [f"{shown(text.target(self.lang), self.root)} is not written"
                 for unit in self.units() for text in unit.missing(self.lang)]
        lacks += [line for unit in self.units() for line in unit.strings_lacking(self.lang)]
        if lacks:
            self.require_action(f"the translation into {self.lang} lacks {len(lacks)} things",
                                context={"lacks": first(lacks)})
        return True


class TranslateStringsClaudeTask(Producer, LanguageTask):
    """An agent writes the strings of the language, where a model wrote its texts: names, labels, notes and
    captions. A name takes one form across the book, which a model cannot look up. It waits until every text of
    the language stands, so kitap's check can name no missing text for this agent to write."""

    class Meta:
        abstract = True

    groups = "translator"
    agent_name = "translator-{lang}"
    side = "model"
    checkability_constraints = (RunAllowed, RunGoesOn)

    @gate
    def can_check(self):
        if not self.settled():
            self.block_until_drafted()
            self.block_if(not self.listed(), f"{self.lang} is not listed yet")
        return True

    def review_fingerprint(self):
        return fingerprint(self.units(), self.lang, self.blocks, ("strings",))

    def agent_context(self):
        return {"task": "translate-strings-claude", "language": self.lang,
                **self.guides("translator.md", "strings.md")}

    @gate
    def check(self):
        lacks = [] if self.settled() else [line for unit in self.units() for line in unit.strings_lacking(self.lang)]
        if lacks:
            self.require_action(f"the strings of {self.lang} lack {len(lacks)} things",
                                context={"lacks": first(lacks)})
        return True


class ReviewTranslationTask(Reviewer, LanguageTask):
    """The language is reviewed against the English by an agent, with either source, and fixed in place. Nothing
    a model wrote is stamped or shown before this review passed. Winslow holds it until the producers it reviews
    are complete."""

    class Meta:
        abstract = True

    groups = "translation-reviewer"
    agent_name = "translation-reviewer-{lang}"
    checkability_constraints = (RunAllowed, RunGoesOn, Quiet)
    success_constraints = (LinksHold, CheckHolds)

    def should_review(self, task):
        """Not a language that is settled: its review was made and its stamps are in git, and a new checkout,
        which has no review file, must not pay for it again. A language with a line in the record is never
        settled, so a model's text is always reviewed."""
        try:
            return not self.settled()
        except FAULTS:
            return True

    def agent_context(self):
        units, stamps = self.units(), lambda unit: self.blocks(unit).stamps
        context = {"task": "review", "language": self.lang, **self.guides("translation-reviewer.md", "review.md")}
        drafted, noted = {}, {}
        for unit in units:
            recorded = unit.recorded(self.lang)
            for text in unit.texts():
                line = recorded.get(text)
                if line:
                    file = shown(text.target(self.lang), self.root)
                    drafted[file] = line
                    found = {key: line[key] for key in ("faults", "notes", "repairs") if line.get(key)}
                    if found:
                        noted[file] = found
        if drafted:
            homes = dict.fromkeys(text.home for unit in units for text in unit.texts())
            context["records"] = [shown(record.file_of(home, self.lang), self.root) for home in homes
                                  if record.file_of(home, self.lang).is_file()]
            context["drafted_by_a_model"] = len(drafted)
            context["read_first"] = dict(list(noted.items())[:40])
        edited = [shown(text.target(self.lang), self.root) for unit in units
                  for text in unit.changed(self.lang, stamps(unit))[1]]
        if edited:
            context["english_changed_since_the_draft"] = first(edited)
        return context


class KitapTask(LanguageTask):
    """A task that runs a command of kitap for a language. The command builds the story, half a minute to half
    an hour. Where it fails, the line is kept for the work as it stands: the check then fails with that line,
    and the task is held until the work changes or a new run of the launcher asks once more. A run never
    raises: Winslow would end the task as ERROR, the launcher would run it again in every round, and the line
    would be in a log alone."""

    class Meta:
        abstract = True

    groups = "overseer"
    agent_name = "overseer"
    can_run_parallel = False
    runnability_constraints = NotFailedAsItStands
    # The name of what this task keeps under .cache/lisan/.
    kept = None

    def failed(self, key, line):
        keep(self, self.kept, key, failed=line, run=self.budget().run_id)
        self.logger.error(line)

    def fail_if_kept(self):
        line = kept_failure(self, self.kept)
        if line:
            self.fail(line)


class CheckTranslationTask(KitapTask):
    """kitap's check of the language is run once for each review that passed, and its answer is kept. The check
    is no part of every round, since it is a build. The kept answer decides only whether the reviewer is asked
    again."""

    class Meta:
        abstract = True

    kept = "check"

    @gate
    def can_check(self):
        if not self.settled():
            self.block_if(not self.review_passed(), f"waits for the review of {self.lang} to pass")
        return True

    @gate
    def check(self):
        if self.settled() or kept_problems(self) is not None:
            return True
        self.fail_if_kept()
        return False

    def run(self):
        # The key is read before the build: a text that changes while kitap builds is not what kitap read.
        key, problems = work_key(self), []
        try:
            for binary in binaries(self.units()):
                problems += kitap.check(binary, self.lang, self.story_name, self.root)
        except KitapError as error:
            return self.failed(key, str(error))
        keep(self, self.kept, key, problems=problems)
        self.logger.info(f"kitap's check of {self.lang}: {len(problems)} problems")


class StampTask(KitapTask):
    """The language is stamped: the one place that stamps, and the last task of a language. It waits for a
    review that passed for the work as it stands, texts that keep their links, and a check of kitap with no
    problem. No agent is told to stamp."""

    class Meta:
        abstract = True

    kept = "stamp"

    def link_faults(self):
        lines = link_lines(self.units(), self.lang, self.blocks)
        return f"{len(lines)} link faults in the texts of {self.lang}" if lines else None

    @gate
    def can_check(self):
        if self.settled():
            return True
        units = self.units()
        self.block_if(not self.review_passed(), f"waits for the review of {self.lang} to pass")
        faults = self.link_faults()
        self.block_if(faults, faults)
        problems = kept_problems(self)
        self.block_if(problems is None, f"waits for kitap's check of {self.lang} as it stands")
        # Asked of nobody: a text with no translation is no reviewer's to write, and by now none should lack.
        missing = [text for unit in units for text in unit.missing(self.lang)]
        self.block_if(missing, f"{len(missing)} texts of {self.lang} are not written")
        gaps = unknown_gaps(units, self.lang, problems)
        self.block_if(gaps, gaps)
        mine = for_a_reviewer(problems, units, self.lang)
        self.block_if(mine, f"kitap's check finds {len(mine)} problems in {self.lang}")
        return True

    @gate
    def check(self):
        if self.settled():
            return True
        self.fail_if_kept()
        return False

    def stamps(self):
        """The stamps files of the language as they stand, {file: its bytes or None}."""
        files = [unit_stamps_file(home, self.lang) for unit in self.units() for home in unit.homes()]
        return {file: file.read_bytes() if file.is_file() else None for file in dict.fromkeys(files)}

    def run(self):
        """In this order, and it ends at the first step that fails, so nothing is half stamped in silence."""
        units, key = self.units(), work_key(self)
        # Once more, on the files as they are now: a text can have changed since the gates read it.
        if not self.review_passed():
            return self.failed(key, f"the review of {self.lang} does not stand for the work as it is: nothing "
                                    "is stamped")
        faults = self.link_faults()
        if faults:
            return self.failed(key, f"{faults}: nothing is stamped")
        wrote, before = {}, self.stamps()
        for unit in units:
            for line in unit.recorded(self.lang).values():
                wrote.setdefault((line.get("model"), line.get("day")), []).append(line)
        try:
            for binary in binaries(units):
                kitap.stamp(binary, self.lang, self.story_name, self.root)
        except KitapError as error:
            return self.failed(key, str(error))
        # kitap built for up to half an hour and stamped what stood at the end. Where that is not the work
        # the review passed, a text was written meanwhile and nobody read it: the stamps are put back as they
        # were, so the language is not settled, and the record stays.
        forget()
        if work_key(self)["fingerprint"] != key["fingerprint"] or not self.review_passed():
            for file, held in before.items():
                if held is None:
                    file.unlink(missing_ok=True)
                else:
                    file.write_bytes(held)
            return self.failed(key, f"a text of {self.lang} changed while kitap stamped: its stamps are taken "
                                    "back, and the review reads the language first")
        bare = [shown(text.target(self.lang), self.root) for unit in units for text in unit.unstamped(self.lang)]
        if bare:
            return self.failed(key, f"{len(bare)} texts of {self.lang} have no stamp after kitap's stamp, the "
                                    f"first is {bare[0]}")
        notes = [f"- {self.lang}: {len(lines)} texts drafted by the model {model} on {day}, reviewed by an agent "
                 "and stamped." for (model, day), lines in sorted(wrote.items(), key=str)]
        # The note first, then the record: a run that dies between the two finds the record again and stamps
        # again, and the note is not written twice.
        for unit in units:
            unit.note_models(self.lang, notes)
        for unit in units:
            for home in unit.homes():
                record.file_of(home, self.lang).unlink(missing_ok=True)
