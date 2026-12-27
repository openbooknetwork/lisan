"""python -m lisan <command>: commands that make no paid call and write nothing into a book.

  agents                      the folder of the notes every book's agents share
  budget                      the day's neuron count, as the ledger holds it
  models                      the models, and the languages each is routed for
  links  --root <book> [--story <id> ...] [--langs tr,de] [--page <id> ...] [--in <dir>] [--summary]
                              the links of translated texts against their English
  plan   --root <book> --story <id> --langs tr,de [--unit module:Class]
                              what a draft would cost against what is left today

`links` reads the story's own text/<lang>.md, where the count of each id over the text is the fault. With
--in <dir> it reads drafts, <dir>/<story>/<page>/<lang>.md, block for block. With no --story it reads every
story of the book. Its exit codes: 0 no fault, 1 a wrong argument or nothing to check, 2 a fault.
`budget` and `plan` need CLOUDFLARE_ACCOUNT_ID, the id of the account whose ledger they read.
`plan` reads the day's figure from Cloudflare, which needs the token too, and writes it into the day's ledger
as a run does. A book whose unit adds rules or name forms to a call names it with --unit: the class is called with
the book's folder and the story, and the module is looked for in the book's folder. Without it the plan counts
kitap's rules alone, which is less than the book's run will hold."""

import argparse
import contextlib
import importlib
import sys
from pathlib import Path

from . import AGENTS, draft, kitap, links, models
from .budget import Budget, StopError, describe
from .pages import StoryPages, stories


def _codes(value):
    return [code.strip() for code in value.split(",") if code.strip()] if value else None


def check_links(root, names, *, cut, langs=None, pages=None, drafts=None, summary=False, out=print):
    """Silence must not pass for a clean result: a language that is found on no page is an error, and so is a
    run that read nothing."""
    units = [StoryPages(root, name) for name in names] if names else [StoryPages(root, f.name) for f in stories(root)]
    tally, faulty = {}, 0

    def count(lang, key):
        tally.setdefault(lang, {})
        tally[lang][key] = tally[lang].get(key, 0) + 1

    for unit in units:
        texts = unit.texts()
        unknown = [id for id in pages or [] if names and not any(text.id == id for text in texts)]
        if unknown:
            raise LookupError(f"no page {', '.join(unknown)} with an English text in {unit.name}")
        if drafts and names and not (Path(drafts) / unit.name).is_dir():
            raise LookupError(f"no drafts of {unit.name} under {drafts}")
        for text in texts:
            if pages and text.id not in pages:
                continue
            page = text.source.parent.parent
            folder = text.source.parent
            if drafts:
                folder = Path(drafts) / unit.name / page.relative_to(unit.folder / "pages")
            if not folder.is_dir():
                continue
            english = text.source.read_text(encoding="utf-8")
            found = sorted(f.stem for f in folder.glob("*.md") if f.stem != "en" and (not langs or f.stem in langs))
            for lang in found:
                file = folder / f"{lang}.md"
                check = links.check_draft if drafts else links.check_page
                checked = check(english, file.read_text(encoding="utf-8"), cut=cut, lang=lang)
                count(lang, "pages")
                if checked["faults"]:
                    faulty += 1
                    count(lang, "pages with a fault")
                if checked["notes"]:
                    count(lang, "pages with a note")
                for fault in checked["faults"]:
                    count(lang, fault["kind"])
                for note in checked["notes"]:
                    count(lang, f"note: {note['kind']}")
                if not summary:
                    notes = [f"note: {links.say(note)}" for note in checked["notes"]]
                    for line in [*map(links.say, checked["faults"]), *notes]:
                        out(f"{file}: {line}")
    if summary:
        for lang in sorted(tally):
            out(f"{lang}: {', '.join(f'{key} {n}' for key, n in tally[lang].items())}")
    checked = sum(counts["pages"] for counts in tally.values())
    out(f"checked {checked} pages, {faulty} with a fault")
    absent = [lang for lang in langs or [] if lang not in tally]
    if absent:
        raise LookupError(f"no page in {', '.join(absent)} was found")
    if not checked:
        raise LookupError("no page was found to check")
    return 2 if faulty else 0


PLAIN_UNIT = ("plan: counted with the plain unit of a story, kitap's rules alone and no name forms. A book whose "
              "unit adds to each call is counted too low: name its unit with --unit module:Class.")


def unit_of(root, story, named):
    if not named:
        return StoryPages(root, story), PLAIN_UNIT
    module, _, name = named.partition(":")
    if not module or not name:
        raise LookupError("--unit takes module:Class")
    sys.path.insert(0, str(Path(root).resolve()))
    try:
        made = getattr(importlib.import_module(module), name)
    except (ImportError, AttributeError) as error:
        raise LookupError(f"no unit {named} in {root}: {error}") from None
    finally:
        sys.path.pop(0)
    return made(Path(root), story), None


def main(argv=None, *, budget=None, blocks=None, out=print):
    """`budget` and `blocks` are for tests, which give a ledger of their own and a stand-in cutter."""
    parser = argparse.ArgumentParser(prog="python -m lisan", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["agents", "budget", "models", "links", "plan"])
    parser.add_argument("--root", default=".")
    parser.add_argument("--story", action="append")
    parser.add_argument("--langs")
    parser.add_argument("--page", action="append")
    parser.add_argument("--in", dest="drafts")
    parser.add_argument("--summary", action="store_true")
    parser.add_argument("--unit")
    args = parser.parse_args(argv)
    try:
        if args.command == "agents":
            out(AGENTS)
            return 0
        if args.command == "models":
            out(models.table())
            return 0
        if args.command == "budget":
            out(describe(budget or Budget()))
            return 0
        if args.command == "plan" and not (args.story and len(args.story) == 1 and _codes(args.langs)):
            raise LookupError("plan takes one --story and --langs")
        with contextlib.nullcontext(blocks) if blocks else kitap.Blocks(kitap.stamps_module(args.root)) as cutter:
            if args.command == "links":
                return check_links(args.root, args.story, cut=cutter.cut, langs=_codes(args.langs), pages=args.page,
                                   drafts=args.drafts, summary=args.summary, out=out)
            unit, plain = unit_of(args.root, args.story[0], args.unit)
            if plain:
                out(plain)
            for lang in _codes(args.langs):
                for line in draft.plan(unit, lang, models.route(lang), budget or Budget(), blocks=cutter).lines:
                    out(line)
        return 0
    except (StopError, LookupError, ValueError, kitap.KitapError) as error:
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
