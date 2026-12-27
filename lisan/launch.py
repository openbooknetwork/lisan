"""What a book's launcher calls for a translation run. A launcher starts the agents of a Winslow session; this
is the part of the stop that only it can hold.

When the day's budget is used up the run stops, and nothing takes the work over. Winslow holds that with the
gates of lisan.constraints. A launcher can still get round it without meaning to: it starts agents from a check
made before the tasks it then ran, so a draft that met the stop in a round would be followed by agents the
gates no longer allow. So a launcher asks `before_agents` each time, straight before it starts any agent.

The launcher also owns the run card, the one thing that can raise the day's limit, and it is the process whose
environment every agent inherits.

Nothing here reads the environment: the launcher gives its own."""

import threading
import time
from pathlib import Path

from . import doors
from .budget import CARD_REFRESH, CardError, refresh_card, remove_card, write_card
from .cloudflare import ACCOUNT_VARIABLE, TOKEN_VARIABLE, ProviderError, read_account
from .constraints import STOPPED, stop_line
from .pages import StoryPages

TOKEN_IN_SHELL = ("the token is in this shell, which agents share: the owner starts the Winslow server from a "
                  "shell of its own")
NO_ACCOUNT = (f"{ACCOUNT_VARIABLE} is not in this shell: with Cloudflare as the source the launcher reads the day's "
              "ledger of that account before it starts an agent. Set it to the id of the Cloudflare account, here "
              "and in the shell of the Winslow server. It is no secret; the token stays out of this shell")
ON_MAIN = "a translation is run on a branch of its own, in the story's worktree: this is main"


def _same(typed, held):
    """Winslow writes into a session's manifest only the options the session was started with. So an option
    the manifest does not hold stands at its default there, and an option left out now, False, or an empty
    list are all the same word."""
    as_list = lambda value: value.replace(",", " ").split() if isinstance(value, str) else value  # noqa: E731
    typed, held = as_list(typed), as_list(held)
    return typed == held or (not typed and not held)


def refusal(env, branch=None, typed=None, held=None):
    """Why a launcher must end before it starts anything, as one line, or None.

    - Its environment holds the token. Every agent it starts inherits that environment, and so would hold the
      token too. It is no test that the session which started the launcher has no token: a launcher
      started with the variable taken out passes, while that session still holds it. No code holds that
      yet: it waits for the owner's decision (finding 1 of the phase 2b review).
    - The source is Cloudflare and its environment has no id of the account, or one that is none. The id is
      no secret, and agents may inherit it. A run with an agent as its source needs none.
    - The branch is `main`.
    - `typed`, the options of this command, differ from `held`, the options the session was started with (its
      manifest's `workflow_values`). A session keeps what it started with, so a different word typed now would
      change nothing and say nothing."""
    if env.get(TOKEN_VARIABLE):
        return TOKEN_IN_SHELL
    if branch == "main":
        return ON_MAIN
    for name, value in (typed or {}).items():
        if held is not None and not _same(value, held.get(name)):
            return (f"{name} was typed as {value!r}, and the session was started with {held.get(name)!r}: a "
                    "session keeps what it started with, so nothing is started")
    # last: the other lines name a graver fault, and a wrong option may be the source itself
    if (typed or {}).get("source") == doors.CLOUDFLARE:
        try:
            read_account((env.get(ACCOUNT_VARIABLE) or "").strip())
        except ProviderError as error:
            return NO_ACCOUNT if "is not set" in str(error) else str(error)
    return None


def agent_env(env):
    """The environment a launcher gives an agent: its own without the token. `refusal` ends a launcher that
    holds the token; this is the second lock on the same door. The account's id stays: it is no secret."""
    return {name: value for name, value in env.items() if name != TOKEN_VARIABLE}


class Card:
    """The run card of one run of a launcher, kept in memory. The file is never read back to be believed: each
    refresh writes this card again, and where the file names another run, process or limit the refresh removes
    it and the launcher's run ends (lisan.budget).

    A card lives two minutes past its last refresh, and a task of Winslow can run for half an hour while the
    launcher waits for it. So the card is refreshed on a timer of its own, each 30 seconds, and not once a
    round: `keep()` starts it, and `tick()` is the same step for a launcher that would call it from its loops.

    `limit` is what the owner typed for this run, as a whole number, or None."""

    def __init__(self, root, story, limit=None, *, dir=None, now=time.time):
        self.name, self.limit, self.dir, self.now = doors.card_name(root, story), limit, dir, now
        self.card = self.written = self.fault = None
        self._stop, self._thread, self._lock = threading.Event(), None, threading.Lock()

    def open(self):
        self.card = write_card(self.name, self.limit, dir=self.dir, now=self.now)
        self.written = self.now()
        return self

    def tick(self):
        """Writes the card again where 30 seconds have passed. Raises CardError, with the line to end the run
        on, where the card on disk is not this launcher's any more."""
        with self._lock:
            if self.fault:
                raise CardError(self.fault)
            if self.card is None or self.now() - self.written < CARD_REFRESH:
                return
            try:
                refresh_card(self.name, self.card, dir=self.dir, now=self.now)
            except CardError as error:
                self.fault = str(error)
                raise
            except Exception as error:
                # Any other error too, a folder that cannot be written among them: a card that is not written
                # again is dead two minutes later, and a launcher that went on would not know it.
                self.fault = (f"stopped: the run card cannot be written again ({type(error).__name__}: {error}). "
                              "This run ends.")
                raise CardError(self.fault) from None
            self.written = self.now()

    def keep(self, every=1.0):
        """Starts the timer: a thread that ends with the launcher. A fault it meets is kept in `fault`, which
        `before_agents` gives back, so the launcher ends its run on it."""
        def beat():
            while not self._stop.wait(every):
                try:
                    self.tick()
                except CardError:
                    return

        self._thread = threading.Thread(target=beat, daemon=True)
        self._thread.start()
        return self

    def close(self):
        """Removes the card, so the limit ends with the run that typed it. After a fault the file is another
        process's, and stays."""
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        if self.card is not None and not self.fault:
            remove_card(self.name, dir=self.dir)
        self.card = None

    def __enter__(self):
        return self.open()

    def __exit__(self, *error):
        self.close()


_DONE = ("COMPLETED", "COMPLETED PREVIOUSLY", "SKIPPED")


def last_line(outcomes):
    """The line a launcher ends a translation with where a task is left, or None where every task is done.
    `outcomes` is {task key: (status, message)} of the last check.

    A run that is refused, and one a reviewer's failure of a draft holds, leave every task BLOCKED and none
    FAILED: a launcher would then print no line that starts with `waits:`, and the overseer's notes bind it
    by that word. So the word is said here, for any task that is not done."""
    left = [(key, message) for key, (status, message) in outcomes.items()
            if str(status).replace("_", " ").upper() not in _DONE]
    if not left:
        return None
    key, message = left[0]
    return (f"waits: {len(left)} tasks of the translation are not completed, and nothing is started for them: "
            f"the first is {key}: {message or 'it says no more'}")


def before_agents(root, story, source, languages, *, card=None, unit_kinds=(StoryPages,)):
    """Asked straight before a launcher starts any agent: the line to say where it must start none, or None.

    It reads the disk and the ledger at this moment, as the gate RunGoesOn does, and asks Winslow nothing: an
    answer of a check can be older than the run that met the stop. `unit_kinds` are the units of the book's
    workflow, as its tasks name them."""
    if card is not None and card.fault:
        return card.fault
    if source != doors.CLOUDFLARE:
        return None
    try:
        units = [kind(Path(root), story) for kind in unit_kinds]
    except LookupError as error:
        # What cannot be read is no leave to start: the answer is on the safe side.
        return f"{STOPPED}: {error}"
    line = stop_line(units, list(languages), doors.budget(doors.card_name(root, story)), doors.blocks)
    return f"{STOPPED}: {line}" if line else None
