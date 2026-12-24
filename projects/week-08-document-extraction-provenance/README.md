# Week 8: Read scanned PDFs and prove where each value came from

**Level:** advanced · **Time:** 5 to 8 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

A warehouse gets a PDF with every delivery. Page 1 is a typed delivery note, page 2 a typed inspection report and page 3 a scan of a weighbridge ticket. Someone retypes 12 values from it into a stock system.

The team tried a tool that reads all three pages and returns plain text. It worked until a seal number came back with an 8 where the paper said B. Nobody noticed for two weeks, and nobody could say which page the wrong value came from.

A good result reads what it can, says how sure it is, and points to the page and box for every value. When it's unsure, it asks a person and shows them exactly where to look. It also refuses broken or hostile files, because these PDFs arrive by email.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| PDF structure | Follow a file from its index to its objects, streams and pages | `pdf.py` |
| Text layout | Run text operators and work out where each letter lands | `layout.py` |
| Reading a scan | Find lines, split characters and match shapes | `ocr.py`, `font.py` |
| Provenance | Carry a page and a box through to the answer | `fields.py` |
| Human review | Route doubtful values and keep the original reading | `fields.py` |
| Measurement | See what a review threshold costs and prevents | `experiment.py` |

Read the files in this order: `sample.py`, `pdf.py`, `layout.py`, `ocr.py`, `fields.py`, `experiment.py`.

## Architecture

```mermaid
flowchart LR
  file[PDF bytes<br>untrusted] --> pdf[pdf.py<br>limits, objects, streams]
  pdf -->|text operators| layout[layout.py<br>place each letter]
  pdf -->|grey pixels| ocr[ocr.py<br>match shapes]
  ocr -->|pixel boxes| layout
  layout --> words[words<br>text, page, box, confidence]
  words --> fields[fields.py<br>labels, shapes, sums]
  fields -->|sure| answer[answer with<br>page and box]
  fields -->|unsure| person[person checks<br>the cited box]
  person --> answer
```

Typed and scanned pages both end up as a list of words with the same four facts. Everything after that point works the same way for both.

The sample PDF is built by `sample.py`, one byte sequence at a time, and opens in a normal viewer. Its page 3 has a thin scratch across the B in the seal number.

## Design decisions and trade-offs

**Write a small, strict reader.** A library such as pypdf handles far more files. Writing the subset yourself shows what a PDF is: numbered objects, an index at the end, and drawing instructions. There are no paragraphs in the file. The reader refuses anything it doesn't fully understand, such as fonts whose letter widths it doesn't know, because guessed widths would give wrong boxes.

**Match shapes instead of training a model.** The scan uses the same dot font the reader knows, so this OCR (optical character recognition) is a teaching model. It would fail on real paper. What carries over is everything around it: normalizing, line finding, confidence and measurement.

**Define confidence before using it.** Here it's how clearly the best letter beat the runner-up, scaled so that a clean letter scores 1. A field gets the score of its weakest letter, since one wrong digit ruins a number. This isn't a probability. A score of 0.6 doesn't mean "right 60% of the time", and the noise experiment shows how far apart the two are.

**Add checks that don't depend on confidence.** A forged ticket can be perfectly sharp. So fields must have the right shape, gross minus tare must equal net, and the ticket must agree with the report. When a sum fails, all its fields go to review, because the check can't tell which one is wrong.

**Never answer with an unchecked value.** The reply says what's waiting and where to look. A looser version could show the value with a warning, which suits search but not stock records.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-08-document-extraction-provenance
```

## Run it

```bash
uv run python -m w08_doc_extraction demo
```

The full output is in [expected/demo.txt](expected/demo.txt). Eleven of the 12 fields are accepted. The last one isn't:

```text
  seal_number         808316          ocr    0.57  p3 [162,418,241,434]  REVIEW: confidence 0.57 is below 0.60; value has the wrong shape
```

The scratch removed the B's left edge, so it reads as an 8. Two separate checks catch it. Part 3 records a person's correction and keeps the machine's reading beside it.

Part 4 adds simulated noise to clean copies of the ticket and measures the result. With a threshold of 0.6, a noise level of 0.20 sends every scanned field to a person although only 0.1% of characters were misread. With a threshold of 0, noise of 0.30 lets one wrong field through out of 100, while 18 other wrong readings are stopped by the shape and sum checks.

Try something in between:

```bash
uv run python -m w08_doc_extraction noise --threshold 0.2 --levels 0.1,0.2,0.3
```

Then write a noisy file, open it in your PDF viewer and see whether you can read it better than the program:

```bash
uv run python -m w08_doc_extraction make --noise 0.3
uv run python -m w08_doc_extraction read .runs/sample.pdf --threshold 0.1
```

Boxes are in PDF points, 72 to an inch, counted from the bottom-left corner: left, bottom, right, top.

## Your tasks

### 1. Choose a threshold with numbers

Run `noise` at thresholds 0, 0.1, 0.2, 0.3 and 0.6. Before you start, predict the lowest one that lets no wrong field through. Checking a field takes a person 20 seconds. Fixing a wrong one later takes 30 minutes.

**Done when:** you have a table with the review time and the expected repair time per 100 fields at each threshold, and a choice you can defend for noise level 0.25.

### 2. Show the reviewer a picture

A person needs the picture, not four numbers. Add a `crop` command that writes the cited region of page 3 as a PGM file, a simple picture format with a one-line header. You'll need the box in pixels, so invert the mapping in `layout.py`.

**Done when:** `crop seal_number` writes a file that shows only the seal number, and a test checks its size in pixels.

### 3. Measure a different kind of damage

Flipped pixels spread evenly, but real damage doesn't. Add a coffee stain to `Damage`: a filled circle that darkens the paper by a chosen amount. Predict which fails first, line finding or letter matching.

**Done when:** you have results for four stain strengths, know which step failed first, and can explain it from how `normalize` picks its light and dark levels.

### 4. Read a second layout

Add a page rule set for a supplier that writes "Net wt." and puts weights in tonnes. Convert to kilograms, but keep the original text.

**Done when:** a test extracts the weight from a new page built with `sample.py`, the citation still points at the original words, and the sum check works across both units.

### 5. Break the parser

Write a file that should be refused and isn't, or one that raises something other than `PdfError`. Damaging bytes at random found two crashes in an early version, both from trusting that a value was present and had the right type. Overlapping text and a page with no fonts are good places to start.

**Done when:** you have one new case in `bad_files` with a clear reason, or a written list of five things you tried and what happened.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| A misread letter looks normal | The seal number in the demo | Confidence, then the expected shape |
| A sharp but false number | `test_sums_catch_a_confident_wrong_number` | Facts stated twice must agree |
| A small file expands to fill memory | "a stream that expands 1000 times" | Decompression stops at a limit |
| The threshold is so strict that everything goes to review | Threshold 0.6 at noise 0.20 | Nothing automatic. Measure it, then choose |
| A box points at the wrong place | Move a citation, then call `verify` | The cited box is read again and compared |
| Hidden text differs from what a person sees | White text on page 1 would be read as normal | Nothing here. Compare the text layer with a picture of the page |

The last row matters if a language model reads the output. Text from a document is data from a stranger, and hidden text is a known way to smuggle in instructions.

## Verify your work

```bash
uv run pytest tests
```

Then, from the repository root, `uv run python tools/validate.py week-08-document` runs the tests, every command above and the comparison with the saved output. Two tests use Hypothesis: one damages bytes at random and accepts only a clean refusal, the other checks that any text survives PDF escaping.

## Stretch challenges

- Tilt the scan by one or two degrees, measure the damage, then straighten it before reading.
- Turn the confidence score into a probability by comparing it with actual errors on 200 noisy scans.
- Read a table whose rows have no labels, using column positions.
- Run the parser in a separate process with memory and time limits, so a missed bug can't take down the service.

## Optional integrations

**Tesseract** is a free, local OCR engine that handles many real fonts. Export page 3 as a picture, run it with word boxes switched on, and map its pixel boxes through the same code. It isn't installed or tested here.

A model that accepts pictures can also read page 3, often better than either. It charges per page unless you run it yourself, a hosted one receives the document, and many models don't return reliable boxes. Keep the sum checks whichever reader you use.

## References

- [PDF 1.7 reference](https://opensource.adobe.com/dc-acrobat-sdk-docs/pdfstandards/pdfreference1.7old.pdf): file structure in chapter 3, text operators in chapter 5
- [Python zlib](https://docs.python.org/3/library/zlib.html) for bounded decompression
- [Tesseract documentation](https://tesseract-ocr.github.io/)
- [OWASP File Upload Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html)
- AIMLJourney: [multimodal document extraction](https://aimljourney.com/read/w08-multimodal-document-extraction) and [property-based testing](https://aimljourney.com/read/w08-property-based-testing-hypothesis)
