"""What the tasks and the gates reach the world through: the day's ledger, Cloudflare, and kitap's cutter of
blocks. Each is a name of this module, so a test puts its own in its place in code: a ledger in a temporary
folder, a stand-in for the HTTP layer, a cutter that needs no Node. No env variable and no file can."""

import hashlib
import threading
import time
from pathlib import Path

import requests

from . import kitap
from .budget import Budget

CLOUDFLARE = "cloudflare"
send = requests.post
# The clock of the gate that waits for a work to be quiet.
now = time.time
_open, _opening = {}, threading.Lock()


def card_name(root, story):
    """The name of the run card of a story in one checkout. A gate is asked outside any batch too, where Winslow
    gives a task no session id, so the card is named by what a gate and the launcher both know before a session
    starts: the story and the checkout's folder."""
    return f"{story}-{hashlib.sha256(str(Path(root).resolve()).encode()).hexdigest()[:8]}"


def budget(card):
    return Budget(session=card)


def blocks(unit):
    """kitap's cutter for a unit's book: one Node process for each book, for as long as this process lives. A
    process for each question would add minutes to every check of a story in many languages."""
    module = Path(unit.stamps_module)
    with _opening:
        if module not in _open:
            _open[module] = kitap.Blocks(module)
        return _open[module]
