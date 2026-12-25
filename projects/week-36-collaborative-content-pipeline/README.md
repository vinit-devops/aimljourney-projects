# Week 36: Merge edits, read images and tones, and delete for good

**Level:** advanced · **Time:** 7 to 10 hours · **Needs:** Python 3.12 and uv

## The problem

Tidewater Pumps, an invented maintenance company, keeps its site notes in one app. Technicians edit the same note in cellars without reception. They add photos of labels and short recordings. Everything should be searchable an hour later.

Three complaints keep coming back. Two people edited a note offline and one of them lost their text. A search for pump P-18 found nothing, because the reader had turned it into P-13. And a customer asked for a photo to be deleted, got a confirmation, and found it in the search results the next morning. A slow worker had finished after the deletion and put it back.

You'll build the parts that fix these: text that merges, readers whose errors are measured, and a pipeline in which deletion wins.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Shared editing | Merge edits that arrive late, twice or in the wrong order | `crdt.py` |
| Reading media | Decode a bitmap font and pairs of tones | `media.py` |
| Error rates | Compute character and word error rate, and count wrong numbers | `evaluate.py` |
| Storage interface | Hide the storage behind four functions with one contract test | `storage.py` |
| Versions and deletion | Refuse blind overwrites and keep deleted things deleted | `pipeline.py` |

The files don't depend on each other much. If time is short, take `crdt.py` and `pipeline.py`.

## Architecture

```mermaid
flowchart LR
  ana[Replica Ana] <-->|edits, any order| ben[Replica Ben]
  ana --> save[save<br>with expected version]
  photo[Image file] --> save
  tones[WAV file] --> save
  save -->|1. content| blobs[(Blobs<br>memory or folder)]
  save -->|2. version and job| db[(SQLite)]
  db --> worker[Worker<br>claims with a lease]
  blobs --> worker
  worker -->|text and confidence| db
  db --> search[Search<br>living documents,<br>newest version]
  delete[delete] -->|tombstone| db
```

A **CRDT** (conflict-free replicated data type) is a data structure that several copies can change separately and still merge to the same result. The one here is a replicated growable array. Each character has a permanent name made of a counter and the replica's name. An edit says "insert after the character named X", so it still makes sense after others have typed.

## Design decisions and trade-offs

**A CRDT, not operational transformation (OT).** OT adjusts positions for edits that came in between. It keeps less data and normally relies on a server that decides the order. A CRDT needs no such server, which suits people in cellars. It pays with memory: every character carries a name, and deleted characters stay as tombstones, since somebody may still be typing after them. If your users are always online, a central server with OT or plain "last saved version wins, with a warning" is less to build.

**Convergence isn't agreement.** All replicas show the same text. That doesn't make it a sensible text. If two people correct the same word, you get both corrections. A CRDT prevents lost work, and people still have to read the result.

**Report numbers separately.** One wrong character in fifteen sounds harmless. If that character is in a part number, the whole note is useless. So the evaluation has a column just for words with digits.

**Save content first, then the database row.** If the process dies in between, an unused file stays behind and `purge` removes it later. The other order could leave a version whose content is missing.

**Deletion leaves a mark.** The document's row stays, with a deleted flag and without its text. That mark cancels waiting jobs, makes late results worthless and refuses a new upload under the same id. File contents are removed by `purge`, which first checks that no other document uses the same content.

**When this would be wrong.** SQLite as a queue is good for one machine. With many workers on several machines, use PostgreSQL with `SKIP LOCKED` or a queue service. The versions, the tombstones and the check before publishing stay the same.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-36-collaborative-content-pipeline
```

## Run it

```bash
uv run python -m w36_content_pipeline demo
```

The full output is in [expected/demo.txt](expected/demo.txt). Two parts deserve your time:

```text
  by position, Ana sees: OLD  LEAKSPUMP
  by position, Ben sees: OLD PUMP LEAKS
  with a CRDT: OLD PUMP LEAKS and OLD PUMP LEAKS
```

```text
  noise   characters wrong  words wrong  numbers wrong  confidence
    0.3               2.4%        12.6%           3.3%        0.35
    0.4              10.1%        42.1%          21.7%        0.22
```

At noise 0.4, one wrong character in ten means that more than two words in five are wrong. The audio table shows a word error rate of 101.8% at the highest noise. That's no bug. A misread character can turn into a space and split a word in two, and extra words count as errors too.

**What these readers are.** The files are real PGM images and WAV recordings, and the decoding is real computation. But I made both the files and the readers. The image reader knows one font on a straight line. In the recordings nobody speaks: each character is a pair of tones, as on a telephone keypad. That isn't speech recognition. It teaches you to measure a reader, and these rates tell you nothing about real scans or voices.

Vary things:

```bash
uv run python -m w36_content_pipeline sync --people 8 --edits 1000
uv run python -m w36_content_pipeline errors --kind image --noise 0.2,0.3,0.4
uv run python -m w36_content_pipeline errors --kind audio --noise 2,3,4 --copies 5
```

## Your tasks

### 1. Break convergence

In `Replica._apply`, remove the `while` loop that skips larger names. Predict what the demo prints, then run it and the tests.

**Done when:** you have the smallest failing example that Hypothesis finds, you can draw it on paper, and the loop is back.

### 2. Clean up the image before reading it

Write a function that averages several photos of the same note, or one that smooths a single photo. Predict the effect on character errors at noise 0.4. Averaging and smoothing do not behave alike, because letters are only a pixel wide.

**Done when:** you have a table with characters, words and numbers wrong, before and after, for at least three noise levels.

### 3. Choose a confidence limit

Low confidence should send a note to a person. Using `errors`, pick a limit for images and one for recordings. Then add a `needs_review` flag to `Hit`.

**Done when:** you can say what share of notes a person would have to check at noise 0.3, how many wrong numbers still slip through, and why the two limits differ.

### 4. Add a third storage class

Write `SqliteBlobs`, which keeps contents in a table. Add it to the `blobs` fixture in the tests.

**Done when:** all contract and pipeline tests pass for the new class without changes to `pipeline.py`.

### 5. Measure the price of tombstones

Run `sync` with 200, 1,000 and 2,000 edits and note the tombstones. Then design a safe way to drop them. When can you be sure that nobody will still refer to a deleted character?

**Done when:** you have the measurements and a written rule, including what happens to a replica that was offline for a month.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| Offline edits end in different texts | "By position" in the demo | Names in place of positions |
| An edit arrives before the text it belongs to | `test_edits_wait_for_the_character_they_depend_on` | It waits. If its partner never comes, `waiting` stays above zero, so watch it |
| Someone saves over a version they never saw | `test_saving_over_an_unseen_version_is_refused` | `expected` version, checked in the transaction |
| A late worker revives a deleted document | "Late result" in the demo | Publishing succeeds only if the claim is still valid |
| A worker dies halfway | `test_job_survives_a_killed_worker` | The lease runs out and another worker takes over |
| A broken file blocks the queue | `broken-scan` in the demo | Three attempts, then `failed` with the reason |
| A purge removes a file during its upload | Not tested, read `purge` | Nothing yet. Run it alone, or spare files younger than an hour |

Deletion here covers the database rows and the stored files. Backups, logs, copies on phones and the text inside other people's replicas need their own plan. SQLite can also leave deleted bytes in free pages of its file until they are overwritten.

## Verify your work

```bash
uv run pytest tests
```

Hypothesis produces edits from three people, delivers them shuffled and repeated, and demands one common text. One test kills a real worker process between reading and publishing. From the repository root, `uv run python tools/validate.py week-36` also checks the commands and the saved output.

## Stretch challenges

- Replace one-character edits with runs, as Yjs does. Measure how many objects 1,000 typed characters need before and after.
- Add bold text to the CRDT. Decide what happens when one person makes a word bold while another extends it.
- Rotate the images by two degrees, watch the reader fail and straighten them first.
- Give each document an owner, and prove that search never shows a hit to anyone else.

## Optional integrations

For real files, try Tesseract for images and Whisper for speech on your own machine. Both are free to run locally and keep the files private, and they plug in as new entries in `READERS`. Hosted services charge per page or minute and receive the content. Measure either one with `error_rates` on your own files, with truth typed by a person. This project was not tested with any of them.

## References

- [Yjs documentation](https://docs.yjs.dev/) and [Automerge](https://automerge.org/), CRDT libraries used in production
- [Conflict-free replicated data types](https://crdt.tech/), a collection of papers and introductions
- [Tesseract documentation](https://tesseract-ocr.github.io/tessdoc/) on improving input quality
- [Python `wave` module](https://docs.python.org/3/library/wave.html)
- [SQLite transactions](https://www.sqlite.org/lang_transaction.html)
- AIMLJourney: [document sync and collaboration](https://aimljourney.com/read/w36-document-sync-and-collaboration) and [OCR and audio ingestion](https://aimljourney.com/read/w36-ocr-and-audio-ingestion)
