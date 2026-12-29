# Release a dataset, then take a file back

**Week 18: AI data provenance, supply chain and governance**

## The problem

A partner sent a file of customer messages, and it went into a training dataset. Now the partner wants it back. The team deleted the file from the shared folder and made a new release. Nobody could say which models had learned from it, or prove that nothing else had changed. A month later, the partner's rows were in the shared storage again.

A good result is a dataset that anyone can rebuild exactly, a recall you can prove, and a list of the places a recall doesn't reach.

## What you will learn

- Keep the recipe in Git and the data in a store, tied together by hashes.
- Rebuild a dataset somewhere else and get the same bytes.
- Name every model that learned from one file.
- Take a file back and show that nothing else changed.
- Tell "removed from the release" from "deleted".

## Architecture

```mermaid
flowchart LR
  R[4 raw files] --> B[Build:<br/>rules, sort] --> D[Dataset]
  B --> X[Rejected rows<br/>with a reason]
  D -- hashes --> G[(Git: recipe,<br/>hashes, tags v1, v2)]
  R & D -- content --> S[(DVC store)]
  G & S --> C[Colleague's copy:<br/>pull and rebuild]
  G --> M[Which models<br/>used which file?]
```

DVC gives each file a name made from its content. Git keeps only that name, so Git stays small, and one tag describes the data and the recipe together.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Hashes in Git, data in a store | Data files in Git | They are small, and nobody will ever have to delete one. |
| Sort the rows before saving | Keep the order of arrival | The order carries meaning. Then store the order as a column. |
| Remove the file and build again | Delete rows from the finished dataset | Never here. The next build would bring them back. |
| Clean the store after a recall | Keep every old version | Rules require you to keep it, and allow you to. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [DVC](https://dvc.org/doc) | 3.67.1 | Apache-2.0 | Data versions, builds and the shared store |
| [Git](https://git-scm.com/docs) | from the n8n 3.7.6 image | GPL-2.0 | The recipe, hashes and release tags |

Node.js runs the checks.

## Set up

You need Docker with Compose v2. From the repository root:

```sh
sh low-code/lab.sh setup week-18-release             # shows what would be downloaded
sh low-code/lab.sh setup week-18-release --download  # downloads it, at most 470 MB
```

The second command also builds a small DVC image on your computer from pinned packages.

## Run it

```sh
sh low-code/lab.sh check week-18-release
```

Read `steps.txt` next to the results. It is the whole story in Git and DVC commands. Results are in `low-code/.lab/week-18-release-and-recall-a-dataset/`.

1. Open `repo/raw/tickets.csv.dvc`. This small text file is all that Git knows about the data.
2. Open `out/rejected.csv`. Four rows from the partner broke a rule, and each has a reason.
3. `out/rebuild.txt` is empty. The colleague built the dataset again, and Git found no difference.
4. Compare the two releases:

| File | Rows in v1 | Rows in v2 |
| --- | --- | --- |
| `forum.csv` | 12 | 12 |
| `generated.csv` | 8 | 8 |
| `partner.csv` | 11 | – |
| `tickets.csv` | 14 | 14 |

5. `out/v1-raw.txt` lists the partner's file and `out/v2-raw.txt` doesn't. With `fixtures/models.csv`, this names the two models that learned from it: `sorter-1` and `sorter-1-small`.
6. Open `out/after-cleaning.txt`. The shared store no longer has the partner's file or the first dataset. Before the cleaning, one command could still fetch both.
7. Now open `repo/colleague/raw/partner.csv`. It is still there.

| File | What it is |
| --- | --- |
| `steps.txt` | The releases, the recall and the cleaning |
| `repo/dvc.yaml` | The recipe: what the dataset is made from |
| `repo/build.sh` | The supplied build script with the rules for rows |
| `repo/raw/` | Four raw files, one with four broken rows |
| `repo/.dvc/config` | Where the shared store is |
| `fixtures/models.csv` | Which model was trained on which release |

## Experiments

Change a file, then use `sh low-code/lab.sh run week-18-release`. `git checkout low-code/week-18-release-and-recall-a-dataset` puts the originals back.

### 1. Recall another file

In `steps.txt`, remove `raw/forum.csv.dvc` instead of the partner's file.

**Done when:** `v2-files.csv` has no `forum.csv`, and you can explain the four checks that fail. They still look for the partner's file. Say how you would write them for any file.

### 2. Do the work once

Add `save second.txt dvc repro` after the first `dvc repro`.

**Done when:** `second.txt` says that nothing changed and the stage was skipped. Name everything DVC compared to decide that, and one input that `dvc.yaml` doesn't list.

### 3. Bring the rows back by accident

Before `check checks.json`, add these three steps:

```text
fails dvc get . data/dataset.csv --rev v1 -o out/late.csv
dvc --cd colleague push
dvc get . data/dataset.csv --rev v1 -o out/later.csv
```

**Done when:** you have found the partner's 11 rows in `repo/out/later.csv`. The first command fails, because the store is clean. Then a colleague pushes as usual, and everything is back. Write down who must do what so that a recall lasts.

### 4. Keep the old releases

Add `--all-tags` to the `dvc gc` step.

**Done when:** only the check on the shared store fails. Say what you would lose by cleaning, for example the proof of what `sorter-1` was trained on, and which evidence you would keep instead.

## Failure modes

```sh
sh low-code/lab.sh break week-18-release time-in-the-data
sh low-code/lab.sh break week-18-release recall-without-cleaning
sh low-code/lab.sh break week-18-release recall-without-rebuild
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `time-in-the-data` | The build writes the current time into the dataset. Every build is different, so nobody can check a release by building it again. | The colleague's rebuild |
| `recall-without-cleaning` | Release 2 is clean, but anyone can still fetch release 1 with the partner's rows | The look into the shared store |
| `recall-without-rebuild` | The file is gone, but the dataset was never built again. Release 2 still has its rows, and the store keeps them. | Three checks, from the rows to the store |

## Verify your work

- `sh low-code/lab.sh check week-18-release` ends with "all checks passed".
- You can go from a file to every model that learned from it.
- You have a list of places a recall must reach: the release, the store, every copy, and the models themselves.

## What is real and what is simulated

**Real:** Git, DVC, the hashes, the builds, the store and the cleaning.

**Simulated:** the messages, the partner and the models. No model is trained. The shared store is a folder, and the colleague is a second copy on your computer.

Removing a file from the data doesn't remove what a model learned from it. For that you must train again or retire the model. Tags and hashes also don't show who made a release. For that you need signatures, as in the other lab of this week.

## Cost, data and cleanup

Everything runs on your computer without accounts or keys. Git and DVC have no network at all here. All messages are made up.

```sh
sh low-code/lab.sh stop week-18-release
```

`stop` deletes the lab's store and both copies.

## References

- [DVC: versioning data and models](https://dvc.org/doc/use-cases/versioning-data-and-models)
- [DVC: dvc.yaml files](https://dvc.org/doc/user-guide/project-structure/dvcyaml-files)
- [DVC: gc](https://dvc.org/doc/command-reference/gc)
- [Git: tagging](https://git-scm.com/book/en/v2/Git-Basics-Tagging)
