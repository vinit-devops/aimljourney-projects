# Find the missing search result

## The problem

Search a help centre with DuckDB. Change the shortlist depth and the weight of editorial verification separately, then use independent judgments to explain why the right article disappeared.

## What you will learn

- Count misses in the denominator.
- Identify a retrieval failure.
- Compare discounted gains.
- Check individual losses.
- Verify the top result.
- Keep ranking inside its shortlist.

## Architecture

```mermaid
flowchart LR
  Q[Words] --> C[Shortlist] --> R[Editorial boost] --> S[Scores]
  J[Judgments] --> S
```

[Search](sql/search.sql) counts distinct shared words, keeps a shortlist and adds a bonus to verified articles. It reads [judgments](judgments.csv) only after ranking. Each query has one useful result, so NDCG is 1/log2(rank + 1), or zero for a miss. The report uses rank zero for a miss. The baseline uses the same depth as the reranker.

## Tools and versions

DuckDB 2.0.1, MIT. The [service definitions](../compose.yaml) pin the images by digest.

## Set up

From the repository root with Docker Compose v2, inspect the download sizes. Skip the second command if the files are already cached.

```sh
sh low-code/lab.sh setup week-35
sh low-code/lab.sh setup week-35 --download
```

## Run it

```sh
sh low-code/lab.sh check week-35
```

Read the files in `low-code/.lab/week-35-find-the-missing-result/out/` before the next run replaces them. In [scores.csv](expected/scores.csv), queries a and b move from second to first. Query c already had the right answer.

## Experiments

Make edits in this guide's folder. Run `sh low-code/lab.sh run week-35` after an edit and restore the original before the next experiment.

### Remove the boost

Run the no-boost fault. Compare the ranks for reset password and cancel plan.

**Done when:** You can show which query never needed reranking.

### Remove the candidate

Run the too-narrow fault. Look up the missing IDs in [articles.csv](articles.csv).

**Done when:** You can explain why even a large bonus cannot recover the discarded articles.

### Find the tie

Set boost to 1 in [settings](sql/settings.sql). Add the bonus by hand for query a.

**Done when:** You can predict the winner using the ID tie breaker.

### Challenge the signal

Mark the archive article as verified too. Keep the original judgments.

**Done when:** You can point to the regression concealed by assuming verification always means relevance.

## Failure modes

Each command injects a temporary fault. The runner compares the failures with the exact list in that fault's folder.

- `sh low-code/lab.sh break week-35 no-boost` tests whether the boost improves mean NDCG and whether every first result solves the task.
- `sh low-code/lab.sh break week-35 too-narrow` tests whether the shortlist contains every relevant article and whether the boost improves mean NDCG and whether every first result solves the task.

## Verify your work

Restore your edits. Compare the baseline with [the checks](expected/checks.csv), then run all faults together.

```sh
sh low-code/lab.sh check week-35
sh low-code/lab.sh break week-35
```

## What is real and what is simulated

**Real:** DuckDB computes overlap, ranks, discounted gains and regression checks.

**Simulated:** The articles, search terms and judgments are synthetic. The score is a hand-written rule with no training or live clicks.

## Cost, data and cleanup

No cloud account or paid calls. Setup uses bandwidth and local disk. Keep the fixtures synthetic. Remove the scratch copy and lab services with `sh low-code/lab.sh stop week-35`. Cached downloads remain.

## References

- [Window functions](https://duckdb.org/docs/stable/sql/functions/window_functions)
- [Text functions](https://duckdb.org/docs/stable/sql/functions/text)
