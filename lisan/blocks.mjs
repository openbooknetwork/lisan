// node blocks.mjs <path of kitap's src/stamps.mjs>
// A text's blocks and their stamps are kitap's rule, read by its build and its --stale and --stamp in every book. So
// this file holds no rule: it imports the book's own copy of kitap's two functions and answers with them. The path
// is an argument because a module's imports are found from the file's own folder, and lisan may lie outside the book.
// In: one JSON string a line, a text. Out: one JSON line for each, {"blocks": [...], "stamps": [...]}.
import { createInterface } from 'readline';
import { pathToFileURL } from 'url';

const { blocksOf, stampOf } = await import(pathToFileURL(process.argv[2]).href);
for await (const line of createInterface({ input: process.stdin })) {
  const blocks = blocksOf(JSON.parse(line));
  process.stdout.write(JSON.stringify({ blocks, stamps: blocks.map(stampOf) }) + '\n');
}
