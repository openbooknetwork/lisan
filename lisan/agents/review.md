# Review a translation

You review one language of one story against its English, and fix it in place. Your task's context names what
to read: `guide`, kitap's steps of every review, and `book_rules` and `book_instructions` where this book has
its own. Read each in full first. Where they differ, the book's come first, then this file, then kitap's guide.

Four things hold in this workflow:

- **You never stamp.** kitap's guide says the stamps are written by whoever dispatched you: here that is
  Winslow, after your review passed and its own checks ran. Run no command with `--stamp`.
- **You write no text that is missing.** A page with no text in the language is never yours to translate: you
  review what stands. Where you find one, say so in your report and leave it.
- **You write no file of another language**, and no English.
- **You change `story.yaml` never.** Winslow lists the language.

## When a model wrote the texts

Then the context has `records`, `drafted_by_a_model` and `read_first`. Each file under `records` is the record
of what a model wrote, one line for each text: its `faults`, `notes` and `repairs`, each with the number of its
block, a paragraph, a heading or an image line counted from 1. `read_first` holds the texts whose line names
something. Read those blocks first, then every text.

A model's draft is a first draft. A model makes faults that a person who translates does not:

- a sentence left in English, or a sentence the English does not have;
- two paragraphs joined, or one cut in two;
- a line of the model's own, joined to the first paragraph, such as a line that says what follows;
- a name in another form than the book's names give it;
- a rule of the language's writing rules not kept.

Words added inside a paragraph have no check but your reading. No code finds them.

What the record's words mean:

- `link dropped`, `link repeated`, `link invented`, `link malformed`: a link of the block is not as in the
  English. Fix it.
- `removed invented link`: code took away a link the English does not have and kept its words. Read the
  sentence: the words stay, the link does not come back.
- `answer of the retry kept`: the block is a second answer of the model. Read it as any other.
- `retry not made`: the block still has its link fault. It is yours.
- `the text came back as … blocks`: the model did not keep the paragraphs once. Check that each paragraph
  stands where the English has it.
- `sentences lost`: the block has fewer sentences than its English. Find what is missing.

`english_changed_since_the_draft` names texts whose English was changed after the model wrote them, and that
somebody edited since. Read each against the English as it is now.

## Links

`lacks` in your task's message can hold lines of the link check, such as `link dropped: @metz`. Each is yours
to fix. Which word carries a link is a question of meaning: code never chooses it, you do. A link is
`[words](@id)`: the `@id` as in the English, the words in the language.

## kitap's check

`lacks` can also hold lines of kitap's check of the language: `where: kind: line`. Winslow ran the check after
your last review, and gives you the lines a reviewer can fix. Fix each, then write a new round of your review:
Winslow runs the check again after it.

## When your task says it waits

A review starts when the language's files have stood for some minutes, so that no other agent is still at
work in them. Where your task is blocked with "its review waits", wait and check it again.

## Your review

Fix what you find, then and there, in the file where it stands, and name your change in your round as this
book's instructions say. A failure is only for what you cannot fix from where you stand.

**Never write a failure against a model's draft** (the task `translate-pages-cloudflare`). A failure asks its
producer to work again, and the producer of a draft is a model: it would write the same draft again, for money.
Fix the text yourself. What you cannot fix goes into your report, with the file and the block, for a person to decide.

## Your report

How many texts and strings you changed, the kinds of fault you found most, each thing you could not fix, and
each English sentence that reads two ways, with its page.
