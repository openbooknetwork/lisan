"""A text into a language by a model: the plan of its calls, the calls, the one retry of a block with a link
fault, and the write.

A draft is a first translation that waits for a reviewer. So a text with a link fault left is still written, with
the fault in its line of the record (lisan.record). What a run never does: pay twice for a text that stands,
send a failed call again, or go on after the budget's stop.

Blocks are cut by `blocks`, which is kitap's own code in a run (lisan.kitap.Blocks) and a stand-in in tests."""

import contextvars
import logging
import os
import secrets
import threading
from dataclasses import dataclass, field
from pathlib import Path

import requests

from . import cloudflare, links, record
from . import text as texts
from .budget import StopError, ceiling, day_of, is_alive, num, raise_line, rates_of
from .cloudflare import QuotaError, request_body
from .languages import language_for
from .text import chunks_of, clean, is_copied, sentence_faults

log = logging.getLogger("lisan")
# Texts drafted side by side. Each can hold three ceilings at once, and a stop lets those on their way end.
WORKERS = 3


def system_prompt(what, language, rules, names, note=None):
    """The text goes between <page> tags and the rules are named as reference: a model with no system role of
    its own (Gemma and those built on it) reads rules and text as one, and translated the rules too in a test."""
    named = "\n".join(f"{english} = {form}" for english, form in names)
    return "\n\n".join(filter(None, [
        f"You translate {what} from English into {language}.",
        "The page stands between <page> and </page>. Translate what is between them and nothing else. Your "
        "answer starts with the first word of the translated page and ends with its last line: no heading, no "
        "note, no tags, no English.",
        "Keep each link as [text](@id): translate the text, copy (@id) unchanged. Add no link the English does "
        "not have. Leave nothing out and add nothing.",
        "Keep the paragraphs as they are, a blank line between them. Copy a line that starts with @image "
        "unchanged, on its own line.",
        rules and f"<reference>\nRules for writing {language}. Follow them. Never translate them and never "
                  f"repeat them.\n\n{rules}\n</reference>",
        named and f"<names>\nThe form of each proper name in {language}. Use the form for the name itself, and "
                  "still translate any common word beside it, such as forest, river or army.\n"
                  f"{named}\n</names>",
        note,
    ]))


def english_of(text):
    """The English of a text as a model is given it: without its glossary bindings. Which word of a translation
    takes a binding is a choice of meaning, so it is an agent's and never a model's, and a model that was shown
    `[word](#id)` would make the choice."""
    return links.unbound(text.source.read_text(encoding="utf-8"))


def paged(text):
    return f"<page>\n{text}\n</page>"


@dataclass
class _Work:
    """What every call of one language shares."""

    unit: object
    lang: str
    model: object
    cut: object
    call: object = None
    language: str = ""
    rules: str = ""

    def __post_init__(self):
        self.language = language_for(self.lang)
        self.rules = self.unit.rules(self.lang)

    def input(self, text, note=None):
        names = self.unit.names_in(text, self.lang)
        return {"text": paged(text), "system": system_prompt(self.unit.what, self.language, self.rules, names, note)}

    def ask(self, text, note=None):
        answer = clean(self.call(self.model, self.input(text, note)).text)
        if not answer:
            # A heading has no sentence and no link, so no later check would count it as lost: an answer with
            # nothing in it once the model's own notes are cut is a failed text, as an empty answer is.
            raise cloudflare.ProviderError(f"{self.model.id}: the answer is empty once it is cleaned")
        return answer


def groups_of(blocks, chunk):
    """The blocks of a text as they travel: as many in one call as the model's chunk holds, so the rules travel
    once."""
    groups = []
    for block in blocks:
        last = groups[-1] if groups else None
        # A mark is a group of its own, and so is never sent: a model that is shown a comment drops it,
        # translates it or answers it. The blocks on each side of it travel apart, so the mark keeps its place
        # whatever comes back for them.
        apart = texts.is_mark(block) or (last and texts.is_mark(last[-1]))
        if last and not apart and texts.length("\n\n".join(last)) + 2 + texts.length(block) <= chunk:
            last.append(block)
        else:
            groups.append([block])
    return groups


def plan_of(blocks, work):
    """The request of each call a text will make where no block has to go again: what a plan counts, and what
    the budget is asked room for before the text starts."""
    bodies = []
    for group in groups_of(blocks, work.model.chunk):
        if len(group) > 1:
            sent = ["\n\n".join(group)]
        else:
            sent = [] if is_copied(group[0]) else chunks_of(group[0], work.model.chunk)
        bodies += [request_body(work.model, work.input(text)) for text in sent]
    return bodies


def most_of(bodies, model):
    return sum(ceiling(model, body) for body in bodies)


def _settled(block, answer, work, pieces=1):
    # pieces: a block cut into more than one gets no retry, since the note of a retry names the links of the
    # whole block.
    link = links.settle(block, answer, cut=work.cut, lang=work.lang)
    return {"text": link["text"], "faults": sentence_faults(block, link["text"]), "link": link, "pieces": pieces}


def _block(block, work):
    if is_copied(block):
        return {"text": block, "faults": [], "link": None, "pieces": 1}
    parts = [work.ask(piece) for piece in chunks_of(block, work.model.chunk)]
    return _settled(block, " ".join(parts), work, len(parts))


def _first_answers(blocks, work):
    """Where the answer of a group does not come back block for block, each block of the group goes again
    alone."""
    out = []
    for group in groups_of(blocks, work.model.chunk):
        if len(group) == 1:
            out.append(_block(group[0], work))
            continue
        got = work.cut(work.ask("\n\n".join(group)))
        whole = len(got) == len(group) and all(not is_copied(b) or got[i] == b for i, b in enumerate(group))
        if not whole:
            alone = [_block(block, work) for block in group]
            alone[0]["resent"] = (f"the text came back as {len(got)} blocks for {len(group)}: each block was "
                                  "sent again alone")
            out += alone
            continue
        out += [{"text": got[i], "faults": [], "link": None, "pieces": 1} if is_copied(block)
                else _settled(block, got[i], work) for i, block in enumerate(group)]
    return out


def _retry_faults(source, blocks, work):
    """Each block with a link fault left, sent once more. It runs when every block has its first answer, so a
    retry the budget refuses costs no text: the error comes back, and the text is written before the run stops.

    Returns the calls sent, with or without an answer (a retry the guard refused was never sent), and the stop."""
    made = 0
    for at, block in enumerate(blocks):
        if not block["link"] or not block["link"]["faults"] or block["pieces"] != 1:
            continue

        def again(note):
            nonlocal made
            try:
                answer = work.ask(source[at], note)
            except StopError as error:
                # a stop found in the answer of a call: that call was sent and is paid
                made += getattr(error, "sent", False)
                raise
            except Exception:
                made += 1
                raise
            made += 1
            return {"text": answer, "usage": None}

        def reason_of(error):
            # The run says the guard's own line once: the note of a block needs the reason only.
            if getattr(error, "sent", False):
                return "the retry was sent, and its answer was not used: the run stopped on it"
            return "budget" if isinstance(error, (StopError, QuotaError)) else str(error)

        tried = links.retry_block(source[at], block["link"], again=again, language=work.language, cut=work.cut,
                                  lang=work.lang, reason_of=reason_of)
        block["link"], block["text"] = tried, tried["text"]
        block["faults"] = sentence_faults(source[at], tried["text"])
        if isinstance(tried.get("stopped"), (StopError, QuotaError)):
            return made, tried["stopped"]
    return made, None


def _line_of(text, blocks, english, written, retries, work, day):
    def said(key):
        return [links.say({**item, "block": at}) for at, block in enumerate(blocks, 1)
                for item in (block["link"] or {}).get(key, [])]

    sentences = [f"block {at}: {fault}" for at, block in enumerate(blocks, 1) for fault in block["faults"]]
    resent = [block["resent"] for block in blocks if block.get("resent")]
    return {"text": text.id, "model": work.model.id, "day": day, "english": english,
            "sha": record.sha(written.encode()), "faults": [*sentences, *said("faults")],
            "notes": [*resent, *said("notes")], "repairs": said("repairs"), "retries": retries}


def _write(text, lang, written, line, standing):
    """A text is written whole, once. `standing` is the line of the draft this one replaces, or None.

    A new text: first its line, then the file, joined to its place with a link, which fails where a file stands.
    A process that dies between the two leaves a line with no file, and the text is drafted again: no text ever
    stands without its line. A redraft deletes nothing first, so a stop before this point leaves the old text."""
    target = text.target(lang)
    tmp = target.with_name(f".{target.name}.{os.getpid()}.{secrets.token_hex(3)}.tmp")
    tmp.write_text(written, encoding="utf-8")
    try:
        if standing is not None and target.exists():
            if record.sha(target.read_bytes()) != standing.get("sha"):
                return "kept"
            # The file first: a process that dies here leaves the new text with the old line, whose `sha` no
            # longer fits, so the reviewer is told of it. The line first would pass the old text off as new.
            os.replace(tmp, target)
            record.add(text.home, lang, line)
            return "written"
        record.add(text.home, lang, line)
        try:
            os.link(tmp, target)
        except FileExistsError:
            # A text was put there while this one's calls were on their way: by a person, or by a run on
            # another unit that shares the text. It stays, and the line above must not name it.
            record.add(text.home, lang, {"text": text.id, "withdrawn": "a text was written meanwhile"})
            return "meanwhile"
        return "written"
    finally:
        tmp.unlink(missing_ok=True)


@dataclass
class Outcome:
    written: list = field(default_factory=list)
    # Written with a link fault left, which the reviewer finds in the record.
    faulty: list = field(default_factory=list)
    failed: dict = field(default_factory=dict)
    # Kept as they stand: their English changed and somebody edited the draft since, or a text was written in
    # their place while the run went on.
    kept: list = field(default_factory=list)
    stopped: str | None = None


def _take(lock, alive):
    """The lock of a unit. Returns None when it is taken, else the process id that holds it.

    A lock whose process is gone is taken over by a rename, which one process wins. The file gets its process id
    before it gets its name, so no reader ever finds a lock that names nobody."""
    lock.parent.mkdir(parents=True, exist_ok=True)
    mine = lock.with_name(f"{lock.name}.{os.getpid()}.{secrets.token_hex(3)}")
    mine.write_text(str(os.getpid()), encoding="utf-8")

    def holder_of(file):
        try:
            return int(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    try:
        for _ in range(3):
            try:
                os.link(mine, lock)
                return None
            except FileExistsError:
                pass
            holder = holder_of(lock)
            if holder is None:
                continue
            if alive(holder):
                return holder
            gone = mine.with_name(f"{mine.name}.gone")
            try:
                os.rename(lock, gone)
            except FileNotFoundError:
                continue
            # Between the look and the rename another run may have taken the lock over: then it is that run's,
            # and it goes back.
            stolen = holder_of(gone)
            if stolen != holder:
                try:
                    os.link(gone, lock)
                except FileExistsError:
                    # A third run took the name in between. Two runs now think they hold the unit, which no
                    # step here can undo: the texts stay safe, since each is written by a link that fails
                    # where a file stands.
                    pass
                gone.unlink()
                return stolen
            gone.unlink()
        return holder_of(lock) or 0
    finally:
        mine.unlink(missing_ok=True)


def _clear_old(texts, alive=is_alive):
    """A process killed between a text's temporary file and its name leaves the file in the text's folder for
    good. Those of processes that are gone are removed, under the unit's lock."""
    for folder in {text.source.parent for text in texts}:
        for old in folder.glob(".*.md.*.tmp"):
            pid = old.name.split(".")[-3]
            if pid.isdigit() and not alive(int(pid)):
                old.unlink(missing_ok=True)


def lock_of(unit):
    return Path(unit.root) / ".cache" / "lisan" / "locks" / f"{unit.name}.lock"


def _todo(unit, lang, blocks, skip=lambda text: False):
    """The texts a run works on, in the unit's order: the missing ones, and those whose English changed and
    that nobody edited. Returns them as (text, the standing line or None), and the edited ones."""
    held, all_texts = unit.held(lang), unit.texts()
    again, edited = record.changed([text for text in all_texts if text not in held], lang, blocks.stamps)
    standing = {text: record.drafts(text.home, lang)[text.id] for text in again}
    missing = set(unit.missing(lang))
    wanted = [text for text in all_texts if text in missing or text in standing]
    todo = [(text, standing.get(text)) for text in wanted if not skip(text)]
    return todo, edited


def run(unit, lang, model, budget, send=requests.post, *, blocks, token=None, log=log.info, workers=WORKERS,
        alive=is_alive):
    """Drafts every text of the unit that the language lacks. It raises nothing for a stop: it says the guard's
    line once, and returns it in `Outcome.stopped`."""
    outcome = Outcome()

    def stop(line):
        budget.warn(line)
        outcome.stopped = line
        return outcome

    lock = lock_of(unit)
    holder = _take(lock, alive)
    if holder is not None:
        return stop(f"stopped: another run is drafting {unit.name}, process {holder} by its lock {lock}. This "
                    "one makes no call.")
    try:
        try:
            rates_of(model)
            budget.ready()
            raised = raise_line(budget.limit)
            if raised:
                budget.warn(raised)
            budget.check()
        except StopError as error:
            return stop(str(error))

        work = _Work(unit, lang, model, blocks.cut)
        # The one guarded call of a run. A call sent again goes through it too, so the budget holds and counts
        # it.
        work.call = budget.wrap(lambda model, input: cloudflare.run(model, input, token, send, account=budget.account))
        run_id, not_again, tried = budget.run_id, {}, {}

        def waits_for_a_new_run(text):
            if text.home not in not_again:
                not_again[text.home] = record.failed(text.home, lang, run_id)
            return text.id in not_again[text.home]

        todo, edited = _todo(unit, lang, blocks, waits_for_a_new_run)
        for text, _ in todo:
            if text.home not in tried:
                tried[text.home] = record.failed_before(text.home, lang)
        again = [text.id for text, _ in todo if text.id in tried[text.home]]
        if again:
            # Said, since it is paid a second time: the one reason a failed text is sent again.
            budget.warn(f"{len(again)} texts of {lang} that failed in an earlier run are sent again: this is a new "
                        "run of the launcher")
        outcome.kept += [text.id for text in edited]
        results = threading.Lock()
        _clear_old(text for text, _ in todo)

        class Meanwhile(Exception):
            pass

        def look(text, standing):
            # Asked before each paid step: a text that stands by now needs no call.
            if standing is None and text.target(lang).exists():
                raise Meanwhile

        def draft(item):
            text, standing = item
            try:
                look(text, standing)
                # The stamps of the record are those of the file as it stands, which a later look compares
                # them with: kitap's stamp reads a text without its bindings by itself.
                english = text.source.read_text(encoding="utf-8")
                source = blocks.cut(english_of(text))
                budget.ready()
                with budget.text(most_of(plan_of(source, work), model)):
                    answers = _first_answers(source, work)
                    look(text, standing)
                    retries, refused = _retry_faults(source, answers, work)
                written = "\n\n".join(block["text"] for block in answers) + "\n"
                line = _line_of(text, answers, blocks.stamps(english), written, retries, work, day_of(budget.now()))
                how = _write(text, lang, written, line, standing)
                if how == "meanwhile":
                    raise Meanwhile
            except Meanwhile:
                with results:
                    outcome.kept.append(text.id)
                log(f"{text.id} {lang}: kept, a text was written meanwhile")
                return
            except (StopError, QuotaError):
                raise
            except Exception as error:
                known = isinstance(error, cloudflare.ProviderError)
                # An error of this package was made with the token taken out. Any other may quote what it was
                # given, so it passes the same filter before it reaches the record, the log or the outcome.
                reason = cloudflare.safe(str(error) if known else f"{type(error).__name__}: {error}", token)
                record.add(text.home, lang, {"text": text.id, "failed": reason, "run": run_id})
                with results:
                    outcome.failed[text.id] = reason
                log(f"{text.id} {lang}: failed, {reason}")
                return
            with results:
                if how == "kept":
                    outcome.kept.append(text.id)
                else:
                    outcome.written.append(text.id)
                    if any(block["link"] and block["link"]["faults"] for block in answers):
                        outcome.faulty.append(text.id)
            faults = f", {len(line['faults'])} faults" if line["faults"] else ""
            log(f"{text.id} {lang}: {'kept, it was edited since its draft' if how == 'kept' else 'written'}{faults}")
            if refused:
                raise refused

        stopped = _pool(todo, workers, draft)
        if isinstance(stopped, QuotaError):
            try:
                budget.quota_reached()
            except StopError:
                # The ledger could not be written: the run still ends on Cloudflare's own stop, said below.
                pass
            return stop(f"stopped: Cloudflare's free allowance for today is used up ({stopped}). Nothing else "
                        "takes over. Texts already written are kept.")
        if stopped:
            return stop(str(stopped))
        return outcome
    finally:
        lock.unlink(missing_ok=True)


def _pool(items, workers, work):
    """When one text meets a stop, no new text starts and the texts on their way end first: each of them meets
    the same stop, and one whose blocks all have an answer is written before the run ends. Returns the stop."""
    turn, stops, state = threading.Lock(), [], {"next": 0}

    def worker():
        while True:
            with turn:
                if stops or state["next"] >= len(items):
                    return
                item = items[state["next"]]
                state["next"] += 1
            try:
                work(item)
            except Exception as error:
                with turn:
                    stops.append(error)

    # A copy of the context for each thread: the log scope of whoever started the run is a context variable,
    # and a plain thread would lose it.
    threads = [threading.Thread(target=contextvars.copy_context().run, args=(worker,))
               for _ in range(max(1, min(workers, len(items))))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    if stops and not isinstance(stops[0], (StopError, QuotaError)):
        raise stops[0]
    return stops[0] if stops else None


@dataclass
class Plan:
    lines: list
    todo: int
    calls: int
    most: float | None
    fit: int | None


def plan(unit, lang, model, budget, *, blocks):
    """What a run would cost against what is left today. It reads the day's figure, and makes no paid call."""
    work = _Work(unit, lang, model, blocks.cut)
    todo, _ = _todo(unit, lang, blocks)
    plans = [plan_of(blocks.cut(english_of(text)), work) for text, _ in todo]
    most = [most_of(bodies, model) for bodies in plans] if model.neurons else None
    calls = sum(map(len, plans))
    cost = (f"at most {num(sum(most))} neurons" if most is not None
            else "no rates in lisan/models.py: the cost is not known, and a real run is refused")
    said = [f"{unit.name} {lang} with {model.alias} ({model.id}): {len(todo)} of {len(unit.texts())} texts to "
            f"draft, {calls} calls, {cost}"]
    fit = None
    try:
        budget.ready()
        state = budget.state()
    except StopError as error:
        said.append(f"What is left today is not known: {str(error).removeprefix('stopped: ')}")
        return Plan(said, len(todo), calls, sum(most) if most is not None else None, None)
    left = f"{num(state['left'])} left" if state["left"] > 0 else "nothing left"
    today = f"Today: {num(state['used'])} of {num(state['limit'])} used, {left}."
    if most is None:
        said.append(today)
    else:
        fit, total = 0, 0
        for each in most:
            if total + each > state["left"]:
                break
            total, fit = total + each, fit + 1
        stop = f"It does NOT fit: the run would stop after {fit} of {len(most)} texts."
        fits = "It fits." if fit == len(most) else stop
        said.append(f"{today} {fits}")
    return Plan(said, len(todo), calls, sum(most) if most is not None else None, fit)
