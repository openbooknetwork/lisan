"""The one door to kitap. A text's blocks and their stamps are kitap's own code, run through blocks.mjs: a
second copy of the rule in Python would differ from kitap's one day, on a character that JavaScript and Python
do not both take as white space, and then every stamp of a language is wrong and nobody sees why."""

import json
import select
import shutil
import subprocess
import threading
from pathlib import Path

from .cloudflare import env_without_token, safe

SCRIPT = Path(__file__).with_name("blocks.mjs")
# A text is cut in a few milliseconds. A Node that says nothing for this long hangs, and every thread of a run
# waits behind it with the unit's lock held.
ANSWER_WITHIN = 30


class KitapError(Exception):
    pass


# A check or a stamp builds the story: half a minute for a small one, over half an hour for a big one in one
# language. Past this the command hangs.
COMMAND_WITHIN = 2 * 60 * 60
KINDS = frozenset(["text", "images", "links", "terms", "paragraphs", "headings", "years", "catalogue"])


def _run(binary, args, root, within):
    """kitap builds the book with the book's own engine and packages. That code gets no token: its environment
    is this process's without it. And what it prints passes `safe` before anything here reads it, so no line of
    it can carry the token into an error, a log, a kept answer or a task's message."""
    try:
        done = subprocess.run([str(binary), *args], cwd=root, capture_output=True, encoding="utf-8",
                              errors="replace", timeout=within, env=env_without_token())
        done.stdout, done.stderr = safe(done.stdout or ""), safe(done.stderr or "")
        return done
    except FileNotFoundError:
        raise KitapError(f"{binary} cannot be found: run npm install in the book") from None
    except subprocess.TimeoutExpired:
        raise KitapError(f"{Path(binary).name} {' '.join(args)} did not end within {within // 60} minutes") from None


def _last_line(done):
    said = (done.stderr or done.stdout or "").strip().splitlines()
    return said[-1] if said else "it printed nothing"


def check(binary, lang, story, root, within=COMMAND_WITHIN):
    """kitap's check of one language of a story, as a list of `{"where", "kind", "line"}`. No sentence of
    kitap's is read here: the answer is JSON or it is no answer. A kitap from before the flag prints text, and
    a text taken for "no problem" would let a language be stamped with its problems."""
    args = ["i18n", lang, "--story", story, "--check", "--json"]
    done = _run(binary, args, root, within)
    try:
        problems = json.loads(done.stdout)
    except ValueError:
        problems = None
    sound = isinstance(problems, list) and all(
        isinstance(problem, dict) and all(isinstance(problem.get(key), str) for key in ("where", "kind", "line"))
        for problem in problems)
    if not sound:
        raise KitapError(f"{Path(binary).name} {' '.join(args)} gave no list of problems as JSON "
                         f"({_last_line(done)}): the book's kitap is older than the flag --json")
    return problems


def stamp(binary, lang, story, root, within=COMMAND_WITHIN):
    """kitap's stamps of one language of a story and of every folder the story shows."""
    args = ["i18n", lang, "--story", story, "--stamp"]
    done = _run(binary, args, root, within)
    if done.returncode != 0:
        raise KitapError(f"{Path(binary).name} {' '.join(args)} ended with {done.returncode}: {_last_line(done)}")


def _version(folder):
    """The version of the package a file belongs to: the nearest package.json above it."""
    for parent in [folder, *folder.parents]:
        try:
            return str(json.loads((parent / "package.json").read_text(encoding="utf-8")).get("version"))
        except (OSError, ValueError, AttributeError):
            continue
    return None


def versions(root, binary):
    """The versions of kitap and of the book's command. An answer of a check is kept only for the code that
    gave it: a new kitap can find what the old one did not."""
    command = Path(binary)
    return {"kitap": _version(stamps_module(root).parent),
            "binary": _version(command.resolve().parent) if command.exists() else None}


def stamps_module(root):
    """kitap's stamps.mjs as a book installs it."""
    return Path(root) / "node_modules" / "@openbooknetwork" / "kitap" / "src" / "stamps.mjs"


class Blocks:
    """One Node process for as long as it is open: a process for each text would add about 25 minutes to a
    story in 21 languages."""

    def __init__(self, module, node=None, within=ANSWER_WITHIN):
        self.module, self.node, self.within = Path(module), node, within
        self._process, self._lock = None, threading.Lock()

    def _start(self):
        node = self.node or shutil.which("node")
        if not node:
            raise KitapError("node is not on the PATH: a text's blocks are cut by kitap's own code")
        if not self.module.is_file():
            raise KitapError(f"kitap's stamps.mjs is not at {self.module}: run npm install in the book")
        # No token for Node either: the module it loads is the book's installed kitap.
        self._process = subprocess.Popen([node, str(SCRIPT), str(self.module)], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8",
                                         env=env_without_token())

    def read(self, text):
        with self._lock:
            if self._process is None:
                self._start()
            try:
                # ensure_ascii, so no character can end the line early for Node's line reader
                self._process.stdin.write(json.dumps(text) + "\n")
                self._process.stdin.flush()
                ready, _, _ = select.select([self._process.stdout], [], [], self.within)
                line = self._process.stdout.readline() if ready else None
            except OSError:
                line = ""
            if not line:
                process, self._process = self._process, None
                process.kill()
                _, said = process.communicate()
                said = safe(said or "").strip().splitlines()
                if line is None:
                    raise KitapError(f"blocks.mjs gave no answer in {self.within} seconds: it was ended")
                raise KitapError(f"blocks.mjs ended with no answer: {said[-1] if said else 'no message'}")
            return json.loads(line)

    def cut(self, text):
        return self.read(text)["blocks"]

    def stamps(self, text):
        return self.read(text)["stamps"]

    def close(self):
        with self._lock:
            if self._process is not None:
                self._process.stdin.close()
                self._process.wait(timeout=10)
                self._process.stdout.close()
                self._process.stderr.close()
                self._process = None

    def __enter__(self):
        return self

    def __exit__(self, *error):
        self.close()
