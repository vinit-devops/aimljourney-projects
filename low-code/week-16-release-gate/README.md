# Build a release gate that can say "we don't know"

**Week 16: Advanced agent evaluations and statistical rigor**

## The problem

A team evaluates its agent on 120 cases before each release. This week there are three candidates: a reworded prompt, a cheaper model and a new planner. The averages all look about the same, so someone suggests shipping all three. One of them would break the hardest third of the work.

A good gate finds that one, lets the harmless one through, and says clearly when 120 cases can't settle the question.

## What you will learn

- Grade a run by the path it took, not only by its answer.
- Measure whether an automatic judge agrees with people before relying on it.
- Compare two versions on the same cases with a paired bootstrap.
- Tell "worse", "fine" and "we don't know" apart, and give each its own decision.
- See how one average hides a regression.

## Architecture

```mermaid
flowchart LR
  R[480 recorded runs] --> G[Grade the path<br/>and the answer]
  H[20 replies labelled<br/>by a person and the judge] --> K[Kappa]
  G --> P[Pair each candidate<br/>with the baseline] --> B[Bootstrap<br/>per group]
  B --> V{Interval of<br/>the change}
  V -- all below zero --> X[Block]
  V -- low end within<br/>the tolerance --> J{Judge<br/>trusted?}
  V -- anything else --> W[Hold]
  K --> J
  J -- yes --> S[Pass]
  J -- no --> W
```

A candidate gets one decision. One bad group is enough to block it, and one unclear group is enough to hold it.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Pair by case | Compare two separate pass rates | The two versions ran on different cases. You will then need many more. |
| Bootstrap | An exact test on the cases that changed, such as McNemar's | You only need a yes or no for pass/fail results. The bootstrap also works for scores and costs. |
| Hold when unclear | Pass unless proven worse | Rolling back is instant and harmless. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Everything: grading, kappa, bootstrap, intervals, decisions |

## Set up

You need Docker with Compose v2. The only download is 33 MB. From the repository root:

```sh
sh low-code/lab.sh setup week-16             # shows what would be downloaded
sh low-code/lab.sh setup week-16 --download
```

## Run it

```sh
sh low-code/lab.sh check week-16
```

The decisions, from `expected/decisions.csv` and `expected/slices.csv`:

| Candidate | Multi-step tasks: lost / gained of 40 | Change and 95% interval | Decision |
| --- | --- | --- | --- |
| reworded-prompt | 1 / 1 | 0.0 points (−7.5 to 7.5) | Pass |
| cheaper-model | 11 / 2 | −22.5 points (−37.5 to −7.5) | Block |
| new-planner | 5 / 2 | −7.5 points (−20 to 5) | Hold |

Then read `expected/backlog.csv`. It lists why cases that used to pass now fail. For the cheaper model the first reason is "too many steps".

| File | What it is |
| --- | --- |
| `settings.csv` | Confidence, tolerance, grouping and what to do when unclear |
| `fixtures/cases.csv` | What each case requires: tools, limit on steps, answer |
| `fixtures/runs.csv` | What each version did |
| `fixtures/calibration.csv` | 20 replies labelled by a person and by the judge |
| `sql/grade.sql`, `gate.sql` | Grading and decisions |

## Experiments

Change one setting at a time and use `sh low-code/lab.sh run week-16`.

### 1. Ask for more certainty than you have

Set `tolerance` to 0.05, so that a version may be at most 5 points worse.

**Done when:** you can say why the harmless reworded prompt is now held, and what the team would have to do to release anything under this rule.

### 2. Report one number

Run `sh low-code/lab.sh break week-16 one-pooled-number` and read `out/slices.csv` in `low-code/.lab/week-16-release-gate/`. The cheaper model loses 12 cases, gains 9, and passes.

**Done when:** you can explain to a manager, without statistics, how a version that fails 11 multi-step tasks that used to work can look only 2.5 points worse.

### 3. Work out how many cases you need

The new planner looks 7.5 points worse on 40 multi-step tasks. If that is its true effect, more cases would prove it. The spread of the change per case is about 0.41, so the interval reaches about 1.96 × 0.41 / √n on each side.

**Done when:** you have the smallest n for which that distance is below 0.075 (about 115 to 120), and a recommendation: run more cases, or drop the change.

### 4. Raise the bar for the judge

The judge and the person agree on 17 of 20 replies, and kappa is 0.681. Set `minimum_kappa` to 0.75. Then look at the replies in `fixtures/calibration.csv` where the judge was too kind and compare their length with the others.

**Done when:** you know what the judge gets wrong, you can explain why the cheaper model is still blocked while the rest is held, and you can say whether you agree with that order.

## Failure modes

```sh
sh low-code/lab.sh break week-16 judge-says-yes-to-everything
sh low-code/lab.sh break week-16 one-pooled-number
sh low-code/lab.sh break week-16 inconclusive-passes
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `judge-says-yes-to-everything` | Agreement is still 65%, but kappa is 0 | The gate stops passing anything |
| `one-pooled-number` | All three candidates pass | The checks for the blocked and the held candidate |
| `inconclusive-passes` | The new planner ships on evidence that proves nothing | The check for the held candidate |

## Verify your work

- `sh low-code/lab.sh check week-16` ends with "all checks passed".
- Work out kappa by hand from the counts in `expected/judge.csv`: agreement 0.85, expected by chance 0.53.
- For each decision you can name the group and the interval behind it.

## What is real and what is simulated

**Real:** the grading rules, kappa, the bootstrap, the intervals and the decisions. The resamples come from a hash of the seed, so everyone gets the same ones.

**Simulated:** the runs. They were generated with known differences, so you can see whether the gate finds them. No agent or model was run.

Two limits to remember. Twenty labels are few: kappa measured on them is itself uncertain. And three groups with three candidates give nine intervals at 95%, so now and then one will be wrong by chance. A gate that runs often needs a stricter confidence level or a second look before blocking.

The Wilson intervals in `expected/rates.csv` describe one pass rate at a time. Don't compare two versions by checking whether those intervals overlap. That ignores the pairing.

## Cost, data and cleanup

Everything runs on your computer without accounts or keys. All data is made up.

```sh
sh low-code/lab.sh stop week-16
```

This removes the container and the scratch files. The downloaded image stays.

## References

- [NIST handbook: confidence intervals for a proportion](https://www.itl.nist.gov/div898/handbook/prc/section2/prc241.htm), including the Wilson interval
- [DuckDB: window functions](https://duckdb.org/docs/stable/sql/functions/window_functions)
- [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents), on evaluating before adding complexity
