"""The gates that two or more tasks of a translation share, and what they read.

Winslow holds back only a run for a dependency: a task without `run` is checked at once. So every ordering of
the workflow is a gate here or in a task's own `can_check`, and each reads the disk.

A gate never raises. The guard's own errors, a record that cannot be read and a kitap that does not answer all
come out as a rejection with their line: a gate that raises ends as ERROR, and a launcher takes such a task as
free to run.

The gates of the model's side pass where the texts are written by an agent: then there is no budget and no
draft to wait for.

What the gates read is read once for a batch of Winslow (`memo`): every task of a run asks the same questions
of every language, and a story read anew for each gate of each task costs the square of the languages."""

import functools
import json
import os
import threading
from pathlib import Path

from winslow import Constraint, ConstraintType
from winslow.cache import phase_cache
from winslow.exceptions import ConstraintRejection, ReviewCycleError, TaskSignal
from winslow.review import Reviewer, ReviewState
from winslow.task.context import get_execution_context

from . import doors, draft, links, record
from .budget import Budget, StopError
from .kitap import KitapError, versions
from .models import NoRoute, route
from .unit import stamped

STOPPED = "the run is stopped: nothing starts"
# What a gate turns into a rejection. Any other error is a defect of the code and stays one.
FAULTS = (StopError, KitapError, LookupError, ValueError, OSError)
# A review starts when the work it reads has stood this many seconds. An agent that still works on the
# language, a translator at its last checks, writes into the files a reviewer would read and fix.
QUIET = 120
# The kind kitap's check gives a text that has no translation.
NO_TEXT = "text"


def plain(line):
    """A line of the guard as a gate says it: the launcher puts its own first word before it."""
    return str(line).removeprefix("stopped: ")


def first(lines, count=40):
    """The first lines of a list, and how many more there are: a signal's context has a size limit."""
    more = len(lines) - count
    return lines[:count] + ([f"and {more} more"] if more > 0 else [])


def guarded(apply):
    @functools.wraps(apply)
    def gate(self, task):
        try:
            return apply(self, task)
        except (ConstraintRejection, TaskSignal):
            raise
        except FAULTS as error:
            self.reject(plain(error))
    return gate


# Read once for a batch ---------------------------------------------------------------------------------------------

_MEMO = "lisan.constraints"
# Winslow checks tasks side by side. Without the lock each of them would read the same thing at the same
# moment, before any had kept it.
_reading = threading.RLock()


def _held():
    """What was read in this batch of Winslow, or None outside one. Winslow drops it when the batch ends."""
    context = get_execution_context()
    batch = getattr(context, "batch_uuid", None)
    return phase_cache(_MEMO, batch) if batch else None


def memo(key, read):
    """`read()`, once for a batch. Outside a batch nothing is kept: a launcher's question and a test read the
    disk as it is. An error is never kept."""
    held = _held()
    if held is None:
        return read()
    with _reading:
        if key not in held:
            held[key] = read()
        return held[key]


def forget():
    """A run of a task changes what the gates read, the texts or the ledger: whatever was read before it in
    its batch is read again. Every task of a translation calls this around its `run` (lisan.tasks)."""
    held = _held()
    if held is not None:
        held.clear()


def _of(units):
    return tuple((type(unit), str(unit.root), unit.name) for unit in units)


# What the gates read ---------------------------------------------------------------------------------------------

def todo(unit, lang, blocks, budget=None):
    """The texts a draft of the language would work on, in the unit's order: the missing ones, and those
    whose English changed since a draft nobody edited. With `budget`, only those it would send now: a text
    whose last try failed waits for another run of the launcher (lisan.record.failed)."""
    waits, run = {}, budget.run_id if budget else None

    def skip(text):
        if budget is None:
            return False
        if text.home not in waits:
            waits[text.home] = record.failed(text.home, lang, run)
        return text.id in waits[text.home]

    return [text for text, _ in draft._todo(unit, lang, blocks(unit), skip)[0]]


def left(units, lang, blocks, budget=None):
    """(unit, text) of everything a model still has to write of the language; with `budget`, of what a run
    would send now."""
    return memo(("left", _of(units), lang, budget is not None),
                lambda: [(unit, text) for unit in units for text in todo(unit, lang, blocks, budget)])


def awaited(units, lang):
    """(unit, text) of everything an agent's work will free for a model in the language (Unit.awaited)."""
    return memo(("awaited", _of(units), lang),
                lambda: [(unit, text) for unit in units for text in unit.awaited(lang)])


def ahead(units, lang, blocks):
    """True while a model still has work in the language: a text that is left, or one an agent will free."""
    return bool(left(units, lang, blocks) or awaited(units, lang))


def settled(units, lang):
    return memo(("settled", _of(units), lang), lambda: all(unit.settled(lang) for unit in units))


def most(unit, text, lang, blocks):
    """The ceiling of a text's planned calls: what the budget is asked room for before the text starts."""
    def read():
        model, cutter = route(lang), blocks(unit)
        work = draft._Work(unit, lang, model, cutter.cut)
        return draft.most_of(draft.plan_of(cutter.cut(draft.english_of(text)), work), model)
    return memo(("most", _of([unit]), text, lang), read)


def no_room(budget, need, what="text"):
    """The guard's line where `need` does not fit what is left of the day, or the day has no count. It reads
    the ledger's files alone and waits for nothing: a hold of a call still on its way shrinks when it is settled,
    and the run waits for it by itself."""
    ledger = budget.read()
    if not Budget._counted(ledger):
        return plain(Budget._no_count())
    return plain(budget._used_up(ledger, need, what)) if budget._fits(ledger, need) == "no" else None


def no_start(unit, lang, blocks, budget):
    """Why a model cannot go on with a unit's language now, as the guard's line, or None where it can. Asked
    of a unit that has work ahead in the language (`ahead`).

    Where an agent's work will free texts for the model, the day is asked room for all of them and for every
    text of the unit that is left beside them, each by its ceiling: the agent is paid once for them all, so it
    does not start on a day that cannot take what it frees. Else the question is the next text alone."""
    waits = [text for _, text in awaited([unit], lang)]
    if waits:
        texts = list(dict.fromkeys([*waits, *(text for _, text in left([unit], lang, blocks))]))
        need = sum(most(unit, text, lang, blocks) for text in texts)
        return no_room(budget, need, f"{len(texts)} texts that an agent's work frees")
    now = left([unit], lang, blocks, budget)
    if not now:
        return all_failed(lang)
    return no_room(budget, most(unit, now[0][1], lang, blocks))


def all_failed(lang):
    return f"every text of {lang} that is left failed: a failed text waits for a new run of the launcher"


def stop_line(units, languages, budget, blocks):
    """Why the run is stopped, or None where it goes on.

    The run is stopped while the first language that still has a text for the model cannot get it now: the
    day's figure is not read, the text does not fit what is left, or every such text failed and waits for a
    new run. A text an agent's work will free counts as one that is left (Unit.awaited): the language that
    has it is the first, and no later language is asked. When every language is drafted it goes on and needs
    no ledger: what is left is the agents' work."""
    def read():
        try:
            for lang in languages:
                # Unit by unit, in the order a run drafts them: the draft of a later unit waits for the one
                # before it. So where every text left of a unit failed, nothing of the language is sent in
                # this run, whatever a later unit still has that would fit.
                for unit in units:
                    if ahead([unit], lang, blocks):
                        return no_start(unit, lang, blocks, budget)
        except FAULTS as error:
            return plain(error)
        return None
    return memo(("stop", _of(units), tuple(languages)), read)


def refusal(units, languages, cf, into_stamped, blocks):
    """Why a run may not be made at all, as one line, or None. See RunAllowed."""
    for unit in units:
        line = unit.unready()
        if line:
            return line
    if not any(unit.covers_bindings for unit in units):
        # Counted by the mark of a binding alone, `](#`: which word is bound is nobody's question here.
        bound = [text for unit in units for text in unit.texts() if "](#" in text.source.read_text(encoding="utf-8")]
        if bound:
            return f"{len(bound)} texts bind a glossary word, and no task of this run translates the story's glossary"
    for lang in languages:
        if any(unit.default_language() == lang for unit in units):
            return f"{lang} is the language the story is written in: nothing is translated into it"
    if cf:
        for lang in languages:
            try:
                route(lang)
            except NoRoute as error:
                return str(error)
    for lang in languages:
        if all(unit.settled(lang) for unit in units):
            continue
        # kitap's stamp writes the whole stamps file again from the English as it is now. A language with a
        # text whose English moved after its stamp would come out of this run marked up to date all over,
        # and the update, which is a person's to start, would be lost without a line.
        stale = [text for unit in units for text in unit.stale(lang, blocks(unit).stamps)]
        if stale:
            # The first is named: an entry of a glossary is shared, and the English that moved can be one
            # that another story's work changed.
            return (f"{lang} has {len(stale)} texts whose English changed since their stamp, the first is "
                    f"{_shown(stale[0].source, units[0].root)}: that update comes first")
        todo_ = left(units, lang, blocks)
        if not cf:
            # The record on the disk says a model was given this language. While a text of it is still the
            # model's to write, no agent gets the language: a stop never hands the work on.
            if todo_ and any(unit.begun(lang) for unit in units):
                return f"{lang} was given to a model: {len(todo_)} texts are left for it"
            continue
        # A model writes where no reviewed text stands. A folder whose stamps hold a text was reviewed once,
        # and a draft laid into it needs its owner's word. It is asked of the folder of each text that is
        # left: a story's pages share one folder, and a glossary entry has its own, so an entry that is new
        # to a language is drafted beside entries and pages that are stamped. With nothing left for a model
        # the language is only being finished, as after a stamp that was cut short, and the question does
        # not come up.
        stamps = any(stamped(home, lang) for home in dict.fromkeys(text.home for _, text in todo_))
        if stamps and not into_stamped:
            return f"{lang} has stamps"
        # A text with neither a stamp nor a line of the record was written by somebody this workflow knows
        # nothing of: a review of the model's drafts would pass it unread.
        unknown = [text for unit in units for text in _unknown(unit, lang)]
        if unknown:
            return f"{len(unknown)} texts of {lang} were not written by this workflow"
    return None


def _shown(path, root):
    return str(path.relative_to(root)) if path.is_relative_to(root) else str(path)


def _unknown(unit, lang):
    """The translations that stand with no stamp and no line of the record."""
    recorded = unit.recorded(lang)
    return [text for text in unit.unstamped(lang) if text.target(lang).exists() and text not in recorded]


def link_lines(units, lang, blocks):
    """The link faults of the language's texts as they stand on the disk, a line each. Here a text is read as
    a page: the count of each id over the whole text is the fault, since a reviewer may move a link to another
    paragraph on purpose."""
    lines = []
    for unit in units:
        cut = blocks(unit).cut
        for text in unit.texts():
            target = text.target(lang)
            if not target.exists():
                continue
            found = links.check_page(text.source.read_text(encoding="utf-8"), target.read_text(encoding="utf-8"),
                                     cut=cut, lang=lang)
            lines += [f"{target.relative_to(unit.root)}: {links.say(fault)}" for fault in found["faults"]]
    return lines


def fingerprint(units, lang, blocks, parts=("texts", "strings")):
    return "\n".join(unit.fingerprint(lang, blocks(unit).stamps, parts) for unit in units)


def newest_change(units, lang):
    """When the language's texts and catalogues were last written, in seconds, or None where it has none."""
    files = [text.target(lang) for unit in units for text in unit.texts()]
    files += [file for unit in units for file in unit.catalogues(lang)]
    times = [file.stat().st_mtime for file in files if file.exists()]
    return max(times) if times else None


# What kitap answered, kept ---------------------------------------------------------------------------------------

def reviewers(task):
    """Every reviewer of the task's language that the task can see: itself, and those it depends on. A reviewer
    that is no task of this run is not among them, as the reviewer of a glossary where the story has none."""
    return [seen for seen in (task, *task.dependent_tasks) if isinstance(seen, Reviewer) and seen.is_eligible()]


def binaries(units):
    """The commands of the units' books, each once."""
    return list(dict.fromkeys(unit.binary for unit in units))


def kept_file(root, story, lang, what="check"):
    return Path(root) / ".cache" / "lisan" / what / story / f"{lang}.json"


def work_key(task):
    """What a kept answer of kitap is good for: the work as it stands, the code that answered, and the last
    round of each reviewer. kitap reads more than a unit can list, the site's file and shared folders among
    it, so no digest here can see every change. The rounds stand for those: after each review that is
    written, kitap is asked again."""
    units = task.run_units()
    # What a stamp cannot see and kitap's check reads, such as which words are bound. A unit that has none adds
    # nothing, so the key of a story's pages alone is what it was.
    unseen = [extra for unit in units if (extra := unit.extra_fingerprint(task.lang))]
    return {"fingerprint": "\n".join([fingerprint(units, task.lang, task.blocks), *unseen]),
            "rounds": {seen.get_name(): seen.review_folder.last_round for seen in reviewers(task)},
            "versions": [versions(task.root, binary) for binary in binaries(units)]}


def keep(task, what, key, **answer):
    file = kept_file(task.root, task.story_name, task.lang, what)
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_name(f"{file.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps({**key, **answer}, indent=1) + "\n", encoding="utf-8")
    os.replace(tmp, file)


def kept(task, what="check"):
    """The answer kept for the work as it stands, or None. A reviewer sees its own round alone, and the answer
    holds the round of every reviewer: so each task compares the rounds it can see."""
    def read():
        try:
            found = json.loads(kept_file(task.root, task.story_name, task.lang, what).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(found, dict) or not isinstance(found.get("rounds"), dict):
            return None
        key = work_key(task)
        same = (found.get("fingerprint") == key["fingerprint"] and found.get("versions") == key["versions"]
                and all(found["rounds"].get(name) == round for name, round in key["rounds"].items()))
        return found if same else None
    return memo(("kept", what, task.story_name, task.lang, task.get_name()), read)


def kept_problems(task):
    """The problems kitap's check found for the work as it stands, or None where no answer is kept for it."""
    found = kept(task)
    return found["problems"] if found and isinstance(found.get("problems"), list) else None


def kept_failure(task, what):
    """The line kitap's command failed with for the work as it stands, in this run of the launcher, or None.
    A build takes up to half an hour and its answer for the same work is the same: a launcher runs a failed
    task in every round, so the failure is kept and holds the task. A new run of the launcher asks once more."""
    found = kept(task, what)
    if found and isinstance(found.get("failed"), str) and found.get("run") == task.budget().run_id:
        return found["failed"]
    return None


def for_a_reviewer(problems, units, lang):
    """kitap's problems that a reviewer can fix, for the units of a run. A text with no translation is never
    among them: writing a text is the model's work or the translator's, and a review that wrote one would be
    the work handed over. Nor is a problem a unit accepts as it stands (Unit.accepts)."""
    return [problem for problem in problems
            if problem["kind"] != NO_TEXT and not any(unit.accepts(lang, problem) for unit in units)]


def owned(task, problems):
    """Of kitap's problems, those of this task's reviewer: what a unit it answers for owns, its own and each
    unit at rest (LanguageTask.answers_for), and what no unit of the run owns (Unit.owns)."""
    own, every = task.answers_for(), task.run_units()
    return [problem for problem in for_a_reviewer(problems, every, task.lang)
            if any(unit.owns(task.lang, problem) for unit in own)
            or not any(unit.owns(task.lang, problem) for unit in every)]


def unknown_gaps(units, lang, problems):
    """Why the texts kitap finds with no translation hold the stamp, as a line, or None. A held text has no
    translation by its unit's own word, so a gap in the folder of a held text is in order. Any other is a text
    this run does not know of, and nobody is asked to write it: a person looks. The gaps are compared by their
    place and not by their count: kitap names only what the story shows, so a held text it does not name
    would leave room for a text nobody holds. kitap names a page from its story's folder and any other folder
    from the book's."""
    held = [text for unit in units for text in unit.held(lang)]
    folders = {text.source.parent.parent for text in held}
    bases = {*(unit.root for unit in units), *(text.home for text in held)}
    gaps = [problem for problem in problems if problem["kind"] == NO_TEXT
            and not any(base / problem["where"] in folders for base in bases)]
    if gaps:
        return (f"kitap's check names {len(gaps)} texts of {lang} with no translation that this run does not "
                f"hold back: the first is {gaps[0]['where']}")
    return None


def review_passed(seen):
    """True when each reviewer passed each producer it reviews, as the work stands now. No reviewer is no
    review that passed. Nor is a reviewer that reviews nothing, but where its own work is settled: a session
    gives such a reviewer nothing to read, as the reviewer of pages that are stamped in a run that translates
    the glossary they bind."""
    if not seen:
        return False
    try:
        for reviewer in seen:
            found = reviewer.review_states()
            if not found and not reviewer.settled():
                return False
            if any(review.state is not ReviewState.PASSED for review in found):
                return False
    except ReviewCycleError:
        return False
    return True


# The gates ---------------------------------------------------------------------------------------------------------

class RunAllowed(Constraint):
    """Refuses a run at its start, with one line, before any agent and any call. It holds every task of the
    run, so a run that may not be made does nothing at all. The answer is one for the run, read once for a
    batch."""

    valid_types = ConstraintType.CHECKABILITY

    @guarded
    def apply(self, task):
        units = task.run_units()
        line = memo(("allowed", _of(units), tuple(task.languages), task.cf, task.into_stamped),
                    lambda: refusal(units, task.languages, task.cf, task.into_stamped, task.blocks))
        self.reject_if(line, line)
        return True


class StartsToday(Constraint):
    """Holds a language's finder, of names or of a glossary's terms, until the model can start on its work
    today: the day's figure is read, every language named before it is drafted whole, and its first text fits
    what is left, or every text the finder frees does (`no_start`). So no agent is paid for a language whose
    texts cannot follow. It reads files alone."""

    valid_types = ConstraintType.CHECKABILITY

    @guarded
    def apply(self, task):
        units = task.units()
        if not task.cf or not ahead(units, task.lang, task.blocks):
            return True
        budget = task.budget()
        ledger = budget.read()
        self.reject_if(not Budget._counted(ledger), plain(Budget._no_count()))
        earlier = task.languages[:task.languages.index(task.lang)]
        # every unit of the run: a language is whole when its pages and its entries are
        for lang in earlier:
            self.reject_if(ahead(task.run_units(), lang, task.blocks), f"{lang} is drafted first")
        for unit in units:
            if ahead([unit], task.lang, task.blocks):
                line = no_start(unit, task.lang, task.blocks, budget)
                self.reject_if(line, line)
                break
        return True


class RunGoesOn(Constraint):
    """After a stop nothing starts: no name is looked for, no language is listed, no strings are written and
    no review begins, also for a language that is drafted whole. What is used up is the day's budget, and an
    agent that goes on would be the work handed over in another form."""

    valid_types = ConstraintType.CHECKABILITY

    def apply(self, task):
        if not task.cf:
            return True
        lang = getattr(task, "lang", None)
        try:
            # A language that is stamped and done has nothing to start, so the stop has nothing to hold in it.
            # Asked of the task, as every other gate asks it: a task says itself when its work is done.
            if lang and task.settled():
                return True
            # The stop is one for the run: a unit that cannot go on stops the agents of the other too.
            line = stop_line(task.run_units(), task.languages, task.budget(), task.blocks)
        except FAULTS as error:
            line = plain(error)
        self.reject_if(line, STOPPED, context={"why": line})
        return True


class EarlierLanguagesDrafted(Constraint):
    """A language is drafted only when every language named before it is: so a stop leaves whole languages,
    and the order of a run is the order its languages were typed in, read from the disk."""

    valid_types = ConstraintType.RUNNABILITY

    @guarded
    def apply(self, task):
        # every unit of the run: a language is whole when its pages and its entries are
        units = task.run_units()
        earlier = task.languages[:task.languages.index(task.lang)]
        for lang in earlier:
            # also a text an agent has yet to free for the model: the language is not whole before it
            self.reject_if(ahead(units, lang, task.blocks), f"{lang} is drafted first")
        return True


class NothingFailedThisRun(Constraint):
    """Holds a draft whose texts all failed and wait for a new run of the launcher. A launcher runs a failed
    task in every round for as long as it lives, and each try that reaches the model can cost a whole ceiling
    for no text. So a held draft costs no run and no call."""

    valid_types = ConstraintType.RUNNABILITY

    @guarded
    def apply(self, task):
        units = task.units()
        every = left(units, task.lang, task.blocks)
        now = left(units, task.lang, task.blocks, task.budget())
        self.reject_if(every and not now, f"{len(every)} texts of {task.lang} failed and are not sent again: a "
                                          "failed text waits for a new run of the launcher")
        return True


class RoomForNextText(Constraint):
    """Holds a draft while the next text does not fit what is left of the day, and where the day's count is
    not known or cannot be trusted. A held task costs the launcher no run."""

    valid_types = ConstraintType.RUNNABILITY

    @guarded
    def apply(self, task):
        budget = task.budget()
        budget.ready()
        now = left(task.units(), task.lang, task.blocks, budget)
        if now:
            line = no_room(budget, most(*now[0], task.lang, task.blocks))
            self.reject_if(line, line)
        return True


class NotFailedAsItStands(Constraint):
    """Holds a task whose command of kitap failed for the work as it stands, in this run of the launcher. A
    build is not made again for an answer that cannot change. The task's `kept` names what is kept for it."""

    valid_types = ConstraintType.RUNNABILITY

    @guarded
    def apply(self, task):
        line = kept_failure(task, task.kept)
        self.reject_if(line, line)
        return True


class Quiet(Constraint):
    """Holds a review while the work it reads was written in the last QUIET seconds. The agent that wrote it
    may still be at work: a translator's last steps are two checks and their fixes. Two agents in the same
    files would undo each other, and a review reads the work at its end, so what the other wrote meanwhile
    would pass as reviewed. It only delays a review. The signal carries `quiet_in`, the seconds left."""

    valid_types = ConstraintType.CHECKABILITY

    @guarded
    def apply(self, task):
        if not QUIET or task.settled():
            return True
        try:
            asked = any(review.state is ReviewState.REVIEW for review in task.review_states())
        except ReviewCycleError:
            return True
        newest = newest_change(task.units(), task.lang) if asked else None
        age = None if newest is None else doors.now() - newest
        if age is not None and 0 <= age < QUIET:
            self.reject(f"the work on {task.lang} changed {int(age)} s ago: its review waits until it has stood "
                        f"for {QUIET // 60} minutes", context={"quiet_in": int(QUIET - age) + 1})
        return True


def asks(apply):
    """A gate of a review that asks its reviewer for work. It never fails the task: a launcher starts an agent
    for a task that asks, and runs a task that failed. What cannot be read blocks with its line."""
    @functools.wraps(apply)
    def gate(self, task):
        try:
            return apply(self, task)
        except (ConstraintRejection, TaskSignal):
            raise
        except FAULTS as error:
            task.block(plain(error))
    return gate


class LinksHold(Constraint):
    """The texts on the disk keep the links of their English."""

    valid_types = ConstraintType.SUCCESS

    @asks
    def apply(self, task):
        # A settled language is not this workflow's work: an old fault in it asks nobody.
        if task.settled():
            return True
        lines = link_lines(task.answers_for(), task.lang, task.blocks)
        if lines:
            task.require_action(f"{len(lines)} link faults in the texts of {task.lang}",
                                context={"lacks": first(lines)})
        return True


class CheckHolds(Constraint):
    """kitap's check found nothing for the reviewer in the work as it stands. It passes where no answer is
    kept for it: the check is run after a review that passed, and its answer then brings the reviewer back.
    A text with no translation is never the reviewer's (`for_a_reviewer`): the stamp's own gate holds it."""

    valid_types = ConstraintType.SUCCESS

    @asks
    def apply(self, task):
        problems = None if task.settled() else kept_problems(task)
        mine = owned(task, problems or [])
        if mine:
            lines = [f"{problem['where']}: {problem['kind']}: {problem['line']}" for problem in mine]
            task.require_action(f"kitap's check finds {len(lines)} problems in {task.lang}",
                                context={"lacks": first(lines)})
        return True
