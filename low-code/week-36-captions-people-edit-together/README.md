# Clean, share and delete a caption library

**Week 36: Collaboration and multimedia product systems**

## The problem

A town archive collects sound recordings and pictures. Records arrive from phones, a scanner and an old spreadsheet, and each spells "English" differently. Three volunteers correct the captions, often on a train without a connection. Last month a caption that named a private person was deleted, and a week later it was back, because an old import arrived late.

A good result is a clean list anyone can reproduce, captions that merge without a fight, and a delete that holds in every copy.

## What you will learn

- Clean messy records by clicking, and save the clicks as a recipe.
- Notice when a cleaning step succeeds and is still wrong.
- Merge text that several people edited offline, without a central referee.
- Keep a deleted item deleted when old copies arrive late.
- Judge a transcript by its error rate, and know what that number can't see.

## Architecture

```mermaid
flowchart LR
  M[24 messy records] --> O[OpenRefine<br/>recipe of 9 steps] --> C[Cleaned list]
  C --> K{Agreed words?<br/>Possible dates?<br/>Matches the sample?}
  E[Edits by Ana,<br/>Bea and Cal] --> G[Merge by edit id,<br/>not by arrival] --> T[One caption<br/>for everyone]
  V[Changes with versions] --> S[Library, search index,<br/>subtitle files]
  S --> D{Highest version wins.<br/>A delete is a version.}
  A[Transcripts] --> W{Too many<br/>wrong words?} -- yes --> P[Person]
```

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| An edit names the word it follows | An edit names a position such as "word 3" | One person edits at a time. Positions shift as soon as two do. |
| Every device merges by the same rule | A server puts edits in order | Everyone is always online, or a wrong merge is expensive. |
| A delete leaves a small tombstone | Remove the row completely | No old copy can ever arrive again. That is hard to promise. |
| OpenRefine recipe | A SQL script | The same clean-up runs every night without a person looking. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [OpenRefine](https://openrefine.org/docs/manual/running) | 3.10.1 | BSD-3-Clause | Cleaning by clicking |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Merging, deleting, scoring and checks |

## Set up

You need Docker with Compose v2. From the repository root:

```sh
sh low-code/lab.sh setup week-36             # shows what would be downloaded
sh low-code/lab.sh setup week-36 --download  # downloads it, about 33 MB
```

For the cleaning part, get OpenRefine 3.10.1 for your system from its [download page](https://openrefine.org/download). It runs on your computer and opens in your browser. The Linux file is 149 MB. You can do the rest of the lab without it, because the cleaned list is included.

## Run it

```sh
sh low-code/lab.sh check week-36
```

Then do the visual part yourself:

1. Start OpenRefine and create a project from `fixtures/messy.csv`. Turn off "Trim leading & trailing whitespace" and "Attempt to parse cell text into numbers", so you see the data as it is.
2. On the column **language**, choose **Facet**, then **Text facet**. Count the different spellings of two languages.
3. Open **Undo / Redo**, choose **Apply**, and paste `openrefine/recipe.json`. Click back and forth through the nine steps.
4. Export as comma-separated values, save it over `openrefine/cleaned.csv` and run the lab again.

Now look at the results:

- `expected/screens.csv` shows what each person sees after every edit. On Bea's screen, "today" arrives before "sharp", the word it follows. It waits for two steps and then appears.
- All three end with **the last first tram leaves at ten sharp today**. They agree, although nobody would write that. Merging makes people see the same text. It doesn't make the text good.
- `expected/stores.csv` shows caption M07 as a tombstone in all three stores. In every store, an old copy of it arrived after the delete.

| Transcript | Wrong characters | Wrong words | Next step |
| --- | --- | --- | --- |
| M05 "first floor" heard as "third floor" | 11.8% | 12.5% | Person |
| M06 "on friday" heard as "friday" | 9.4% | 14.3% | Person |
| M08 "walk along the river to the old bridge" heard as "talk a long the river to the cold ridge" | 10.5% | 62.5% | Person |
| M15 "before you jump in" heard as "before you jump in now" | 12.5% | 14.3% | Person |

| File | What it is |
| --- | --- |
| `fixtures/messy.csv` | The records as they arrived |
| `openrefine/recipe.json` | The nine cleaning steps |
| `openrefine/cleaned.csv` | What OpenRefine exported after that recipe |
| `fixtures/edits.csv`, `arrivals.csv` | Who changed what, and when it reached each person |
| `fixtures/changes.csv`, `deliveries.csv` | Saves and deletes, and the order each store got them |
| `sql/merge.sql`, `sql/stores.sql` | The two merge rules |
| `sql/report.sql` | Error rates and checks |

## Experiments

Change a file, then use `sh low-code/lab.sh run week-36`. Results are in `low-code/.lab/week-36-captions-people-edit-together/out/`.

### 1. Clean it without the recipe

Start a new OpenRefine project and clean the list yourself. Use text facets, **Cluster and edit**, and common transforms before you write any expression. Export it over `openrefine/cleaned.csv`.

**Done when:** the first four checks pass with your export, and you have saved your own steps with **Extract**. `still_wrong.csv` lists the cells that differ.

### 2. Find an error that raises no error

Apply `breaks/month-read-as-day/openrefine/recipe.json` to a new project. It reads 13/03/2026 with the month first. OpenRefine reports success.

**Done when:** you can explain why eight dates are wrong, but only five of them lie in the future. Then name a check that would catch the other three without an answer key.

### 3. Save the reviewer some time

In `sql/report.sql`, raise the word limit from 0.10 to 0.13.

**Done when:** you can say which transcript is now published without review, and why that is the most harmful mistake in the file. Then write a rule that error rates can't express, such as "numbers, floors and times always go to a person".

### 4. Repair the caption together

Nobody wants "the last first tram". Add an edit to `fixtures/edits.csv` in which Ana deletes the word "last", with the id `10a`. Add it to `arrivals.csv` for all three people, at a different position for each.

**Done when:** everyone ends with "the first tram leaves at ten sharp today". Then give the edit to only two people, and predict which check fails.

## Failure modes

```sh
sh low-code/lab.sh break week-36 month-read-as-day
sh low-code/lab.sh break week-36 order-of-arrival
sh low-code/lab.sh break week-36 tombstone-thrown-away
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `month-read-as-day` | OpenRefine turns 13/03/2026 into a day in 2027, without a warning | The check on future dates, and the comparison with a checked sample |
| `order-of-arrival` | Each device puts the newest arrival first. Every screen looks fine by itself. | The comparison between people |
| `tombstone-thrown-away` | The delete is forgotten once it is done, and an old import brings the caption back | The check on M07 in every store |

## Verify your work

- `sh low-code/lab.sh check week-36` ends with "all checks passed".
- Someone else can apply your recipe to `messy.csv` and get your file.
- You can explain why an edit may have to wait, using Bea's screen.
- You can say what a tombstone still reveals about a deleted item.

## What is real and what is simulated

**Real:** the cleaned files. The recipe and its faulty version were applied by OpenRefine 3.10.1, without internet access, through the interface it offers to programs. The merge, the versions, the error rates and the checks run on your computer.

**Simulated:** the records, the volunteers and the transcripts. No sound or picture is processed, and no speech or image model runs. The people and the stores are rows in tables, so there is no network that can fail.

Nobody clicked through OpenRefine's screens to test this guide, so a menu may be named slightly differently. If the program shows its version as "3.10-SNAPSHOT", it is still the 3.10.1 release.

`fixtures/changes.csv` still contains the text of the deleted caption, because it is the history of all changes. A real system must also erase it there, and in its backups. The checked sample covers all 24 records, which only works for a list this small.

## Cost, data and cleanup

Everything runs on your computer without accounts or keys. All records are made up.

```sh
sh low-code/lab.sh stop week-36
```

OpenRefine keeps its projects in its own folder. Delete them on its **Open project** page, then remove the program if you no longer need it.

## References

- [OpenRefine: transforming data](https://openrefine.org/docs/manual/transforming)
- [OpenRefine: expression functions](https://openrefine.org/docs/manual/grelfunctions)
- [DuckDB: text functions, including edit distance](https://duckdb.org/docs/stable/sql/functions/text)
- [Research papers on conflict-free replicated data types](https://crdt.tech/papers.html)
