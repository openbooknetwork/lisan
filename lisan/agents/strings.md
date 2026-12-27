# Write the strings of a language

A model wrote the page texts of this language. You write its strings: the catalogues, and nothing else. Your
task's context names what to read: `guide`, kitap's steps of a translator, and `book_rules` and
`book_instructions` where this book has its own. Read each in full first. Where they differ, the book's come
first, then this file, then kitap's guide.

Of kitap's steps, yours are 1, 2, 4 and 5: the catalogues, the names, the rest of the catalogues, the checks.
Step 3, the pages, is done: every page of the language has its text.

- **A line of a page is not yours.** You write no `text/<lang>.md` and change none. Where kitap's check names a
  fault in a page's text, leave it and say so in your report: the reviewer reads every page after you.
- **A name takes the form the book's names give it**, and the form another story of the book already uses.
  The model took people and places from the names file; a label that names the same thing takes the same form.
- **You never stamp**, and you change `story.yaml` never. Winslow does both.

Your task is done when its check passes: the story's catalogue is written and no catalogue the story uses
holds an empty value.

## Your report

How many strings you wrote, each name with no settled form in the language, and each fault of a page's text
that a check named.
