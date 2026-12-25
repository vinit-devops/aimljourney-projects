# Week 22: Decide when an invoice needs eyes

**Level:** intermediate · **Time:** 5 to 8 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

An accounts team receives invoices from hundreds of suppliers. Some files carry clean embedded text. Some are photos of paper. A few have been altered by somebody who would like to be paid more.

Reading the embedded text costs almost nothing and gets every character right, but the layout is gone. Reading the pixels keeps the layout and costs far more, and a dirty scan turns an 8 into a 3. If you send everything one way you either pay too much or trust too much.

You'll build the part in the middle: a router that picks a way for each document, a reader that uses position to find fields, and checks that decide when a person must look. Week 8 is about where an answer came from. This project is about which way in to choose, and when to stop trusting the result.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Text and vision routing | Choose a route from cheap signals and price the choice | `router.py` |
| Reading pixels | Straighten a page, find a character grid and match shapes | `vision.py` |
| Layout reasoning | Find regions, labels and table columns by position | `layout.py` |
| Cross-checks and review | Use arithmetic and a second route to decide what needs a person | `checks.py` |
| Typed plugins | Offer the extractor to an agent with validated input and output | `plugin.py` |

Read `contracts.py` and `render.py` first, then the files above in order, then `evaluate.py`.

## Architecture

```mermaid
flowchart LR
  agent[Agent or program] --> plugin[plugin.py<br>validate the request]
  plugin --> router{router.py<br>is the text usable?}
  router -->|clean, small amount| text[text_layer.py]
  router -->|missing, broken or scrambled| vision[vision.py<br>straighten and match]
  router -->|large amount| both[read both ways]
  vision --> layout[layout.py<br>regions and labels]
  text --> checks[checks.py<br>formats and arithmetic]
  layout --> checks
  both --> checks
  checks -->|consistent| accept[Accept]
  checks -->|any problem| review[Human review]
```

`render.py` draws real pixel arrays with a small bitmap font, then rotates, dirties or alters them. The reader gets only the pixels and the text layer. It never sees the truth.

**What stands in for a model.** `vision.py` is a small optical character reader, written with numpy. It matches each cell against the same font the renderer used. A real vision model handles any font, handwriting and photos, and it makes different mistakes. The routing, layout and checking code around it is the part that carries over.

## Design decisions and trade-offs

**Look at the text before paying for pixels.** The router needs only the embedded text. It asks whether text exists, whether the characters are ordinary, whether labels still have values next to them, and whether the sums work. Each question costs microseconds.

**Labels without values mean layout matters.** The `columns` invoices store one whole column after another, as some real files do. The text says `SUBTOTAL`, `TAX`, `TOTAL` and then three numbers. A program could guess which number belongs to which label. This one refuses, and looks at the page. Real PDF libraries often give you positions as well, which opens a cheaper middle route. That's task 3.

**Find table columns by heading.** One layout prints UNIT before AMOUNT and the other does the reverse. Each cell goes to the nearest heading, so nothing depends on column order.

**Never repair a number.** `12O.00` with a letter O is an error, not 120. A silent repair would hide the evidence that reading went badly.

**Check facts, then confidence.** Confidence here is the best match's lead over the runner-up, as a share of the lead it would have on a perfect page. It's a ranking signal and not a probability. Arithmetic is stronger evidence, because a misread digit almost always breaks a sum.

**Compare both routes above an amount.** Text and pixels can disagree, and an attacker can choose what each one says. Checking everything costs more, so the default checks from 500 upward. That leaves a hole below 500, and the demo shows somebody using it.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-22-invoice-vision-route
```

## Run it

```bash
uv run python -m w22_invoice_vision demo
```

The full output is in [expected/demo.txt](expected/demo.txt). The summary, for 23 documents:

```text
Policy      Fields right  Reviewed  Wrong, accepted  Model $/doc  With review $/doc
text                 30%        16                3      0.00008              0.417
vision               86%         6                1      0.00136              0.158
both                 86%         9                1      0.00145              0.236
routed               84%         7                2      0.00128              0.184
```

"Wrong, accepted" is the column that matters most: documents the system passed without review although a field was wrong. Prices, including 0.60 per human review, are example numbers.

Read the table honestly and routing doesn't win here. It saves about 6% of model cost against reading every image, and it accepts one more bad document. Two things explain that. The document set is hand-picked to be difficult, so only three of the 23 get by on text alone. And a review costs hundreds of times more than an image, so model cost hardly matters. Routing pays when most documents are clean and volume is large. Task 1 asks you to find where.

Two failures survive:

- `hidden-text-small` has a text layer that disagrees with the page. Its total is under the threshold, so nobody compared them.
- `tampered-all` was altered consistently: line, subtotal, tax and total. Every internal check passes, under every policy. Only outside evidence would catch it, such as the purchase order.

Now look closer:

```bash
uv run python -m w22_invoice_vision inspect columns-1
uv run python -m w22_invoice_vision threshold --verify-above 0 100 500 100000
uv run python -m w22_invoice_vision noise --levels 0,0.1,0.2,0.3
uv run python -m w22_invoice_vision call '{"document_id": "tampered-total-1"}'
```

`inspect` prints the regions beside the stored text, which makes the ordering problem obvious. In the noise run, 10% flipped pixels still gives every field but sends two of six documents to review. At 20%, accuracy is 95% and all six are reviewed. At 30% nothing is readable, and nothing wrong is accepted.

## Your tasks

### 1. Find the mix where routing pays

Replace the fixture mix with one closer to real life: write a second case file with 90 clean `rows` invoices and 10 difficult ones, and pass it to `Bench`. Predict the saving before you run it. Then repeat with 50 and 50.

**Done when:** you have a table of model cost per document for `vision` and `routed` at three mixes, and one sentence saying how many documents a month would justify maintaining the router.

### 2. Tune the blank threshold without fooling yourself

`BLANK_BELOW` in `vision.py` decides when a cell is empty. Lower it to 0.26 and run the noise command with levels up to 0.3. Accuracy at 25% and 30% rises a lot. Now measure on seeds you haven't looked at, by changing the `100 + seed` in `noise_sweep`.

**Done when:** you've chosen a value, reported accuracy on both seed ranges, and checked that no wrong document is accepted at any level.

### 3. Add the middle route

Many PDF libraries return text with positions. Extend `Document` with a list of positioned spans, then build a `Grid` from them so `layout.py` works without pixels. Add a route called `positions`, priced like text.

**Done when:** `columns-1` and `columns-2` give 7 of 7 fields with no image tokens, and `unmapped-font` still goes to vision.

### 4. Catch the consistent forgery

Add a purchase-order lookup: invoice number to expected total, held outside the document. Compare after extraction, with a small tolerance.

**Done when:** `tampered-all` and `hidden-text-small` are both reviewed, no genuine document is newly sent to review, and a test covers an invoice with no purchase order.

### 5. Price the threshold

Run `threshold` with ten values from 0 to 1000. For each, add the cost of one wrongly paid invoice, using a figure you can defend.

**Done when:** you can state the cheapest threshold for your figure, and how much the figure must change before the answer moves.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| Column order separates labels from values | `inspect columns-1`, stored text | Missing values send the page to vision |
| A broken character map swaps digits | `swapped-digits` in the demo | The text fails its own arithmetic and is discarded |
| Someone alters only the total | `tampered-total-1` | Subtotal plus tax must equal the total |
| Hidden text says something else | `hidden-text-large` | Text and pixels are compared above the threshold |
| Everything is altered consistently | `tampered-all` | Nothing in this project. Use a purchase order |
| The page is rotated too far | `rotated-far`, 9 degrees against a 5 degree search | Fields go missing, so a person looks |

An instruction hidden in a document is another risk once a language model reads it. This reader can't follow instructions. A real one might, so treat extracted text as data and give the extractor no tools.

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-22-invoice` runs the tests, every command above and the demo comparison. Add `--update` only when you meant to change the demo, and read the difference.

One of the tests draws random invoices and reads them back. A clean page must always survive. Another names the exact documents that are wrongly accepted, so a change that adds a third will fail.

## Stretch challenges

- Handle invoices printed at two sizes by estimating the row pitch from the page.
- Turn confidence into something closer to a probability: bucket it, measure how often each bucket is right, and set the review limit from that.
- Send only the totals region to a more expensive reader and measure the tokens saved.
- Read a two-page invoice whose table continues on the second page.

## Optional integrations

`extract` accepts any `image_reader` function that takes a `Document` and returns a `Reading`. You could write one that calls a vision model you already have, asking for JSON that matches `Reading`. No adapter is included, so nothing here has been tested with a live model. A local model keeps documents on your machine. A hosted one charges per image and receives the whole page, so use the generated invoices and not real ones.

The token rule in `image_tokens` counts 28 by 28 pixel patches. Providers count differently and resize large images first, so check your provider's documentation before using it for a budget.

## References

- [Claude vision documentation](https://platform.claude.com/docs/en/build-with-claude/vision) on image size, tokens and known limits
- [Pydantic models](https://docs.pydantic.dev/latest/concepts/models/) for validating structured output
- [JSON Schema](https://json-schema.org/understanding-json-schema/) for the plugin's published input
- AIMLJourney: [document and vision inputs](https://aimljourney.com/read/w22-document-and-vision-inputs) and [typed plugins](https://aimljourney.com/read/w22-typed-plugins)
