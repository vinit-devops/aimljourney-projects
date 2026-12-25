# Week 16: Build an evaluation gate you can trust

**Level:** advanced · **Time:** 6 to 9 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

A support team tests its agent before each release. Last month the score fell from 91% to 90% and the release was stopped. The next day the same version scored 92%. People started to rerun the test until it was green. Two weeks later a real problem went out: refunds for the wrong amount. The average had hardly moved, because order status had got better at the same time.

The team has two opposite faults in one gate. It stops good work because of noise, and it lets harm through because of averages. On top of that, a language model grades the tone of the answers, and nobody has checked how often it's wrong.

You'll build a gate that says "pass", "block" or "I can't tell yet", and measure how often it's mistaken.

Everything here is simulated, including the 20 "human" labels, which the author of this project wrote. The agents are scripts with known chances of making known mistakes, and the judge is a script with known habits. That's useful for learning statistics: you can compare each estimate with the truth, which real life never shows you.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Trajectory grading | Check actions and final state, not the wording | `graders.py` |
| Intervals | Say how sure a score is | `stats.py` |
| Judge calibration | Measure a judge against people and correct its rate | `judge.py`, `stats.py` |
| Strata | Look at groups that an average would hide | `gate.py` |
| CI gate | Turn all this into an exit code | `gate.py` |
| Backlog | Turn failures into ranked work | `backlog.py` |

Read `cases.py`, `agents.py` and `graders.py` first. Then `stats.py`, which holds the formulas, and `gate.py`.

## Architecture

```mermaid
flowchart LR
  cases[120 cases<br>4 strata] --> agents[Scripted agent<br>calls shop tools]
  agents --> run[Trajectory<br>calls, final state, answer]
  run --> graders[Deterministic graders]
  run --> judge[Scripted judge<br>does it say why?]
  labels[20 human labels] --> calibrate[Confusion matrix<br>kappa]
  judge --> calibrate --> corrected[Corrected rate]
  graders --> diff[Difference per case<br>candidate minus baseline]
  diff --> bootstrap[Paired bootstrap<br>overall and per stratum]
  bootstrap --> gate{pass, block or<br>inconclusive}
  graders --> backlog[Failure groups]
```

A **trajectory** is the full record of one run: which tools the agent called, what state it left behind and what it said. A **stratum** is a group of similar cases, here refunds, late refunds, status questions and handoffs to a person.

## Design decisions and trade-offs

**Compare case by case.** Both versions answer the same 120 cases, and the gate looks at the difference for each one. Hard cases are hard for both, so that shared part cancels out. In the demo, the interval is 10.3 points wide with pairing and about 11.6 without.

**Repeats aren't cases.** Each case runs three times and gets one averaged score. Counting 360 independent results would make the intervals look much better than they are. More repeats remove luck within a case. Only more cases tell you about questions you haven't asked yet.

**Three answers.** A yes-or-no gate must treat "no evidence of harm" as "safe". This one passes only when a loss above the margin of 5 points is ruled out. The cost is an awkward third state, and someone must decide what CI does with it.

**Look at strata, and pay for it.** Five looks at the data give chance five opportunities to ring the alarm. The four stratum checks therefore share one error budget (a Bonferroni correction), which makes each one less sensitive.

**Unsafe actions have no margin.** A refund that policy forbids blocks the release at a count of one. No average can buy it back.

**Bootstrap over formulas.** A bootstrap redraws the cases many times and looks at the spread. It needs few assumptions and works for scores like 0.67. It's weak for small groups, and if every difference in a group is zero, it reports a width of zero, which is false confidence.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-16-agent-evaluation-statistics
```

## Run it

```bash
uv run python -m w16_eval_stats demo
```

The full output is in [expected/demo.txt](expected/demo.txt). Start with the version called `regressed`:

```text
regressed  BLOCK         refund fell
  all cases    -3.6%  [-8.9%, +1.4%]
  refund       -21.7%  [-37.5%, -6.7%]
  status       +12.4%  [+1.9%, +25.7%]
```

The overall interval includes zero, so the average alone proves nothing. The refund group fell by a fifth.

Now the judge. It passes 48.3% of the answers. After correcting for its known mistakes, the estimate is 40.0%, close to the true 40.8%. But look at the interval: 0% to 77.5%. Twenty labels are enough to show that a judge is flawed and far too few to repair it. The point estimate being so close is partly luck.

See its mistakes, then use the gate as CI would:

```bash
uv run python -m w16_eval_stats judge
uv run python -m w16_eval_stats gate --candidate regressed  # exits with 1
uv run python -m w16_eval_stats gate --candidate same --margin 0.01  # exits with 3
```

Finally, test the gate itself. `trials` repeats the whole evaluation 200 times with new luck:

```bash
uv run python -m w16_eval_stats trials --candidate same --repeats 1
uv run python -m w16_eval_stats trials --candidate regressed --repeats 1
uv run python -m w16_eval_stats backlog --candidate unsafe
```

With one run per case and nothing changed, a gate that blocks any drop stops 32% of releases, and this one stops 2% and leaves 15% undecided. It catches the seeded regression 90% of the time.

## Your tasks

### 1. Find the cheapest reliable setting

Each repeat costs money with a real agent. Predict the false alarms and the catch rate for `--repeats` 1, 2, 3 and 8, then run `trials` for `same` and `regressed`.

**Done when:** you have a table with cost (runs per evaluation), false alarms and catch rate, and you've picked a setting and written down what you gave up.

### 2. Label more answers

Add 20 more labelled answers to `fixtures/human_labels.json`. Write them yourself, half acceptable and half not, and include some that are hard to decide. Predict how much the corrected interval will shrink.

**Done when:** `judge` reports 40 labels, you've compared the new interval with your prediction, and a second person has labelled ten of them so that you know the kappa between two people.

### 3. Improve the judge, honestly

Change `judge` so that it handles its four mistakes. Then write ten new labels it has never seen and measure again.

**Done when:** you can show both results, for the labels you tuned on and for the new ones, and explain the gap.

### 4. Hide a regression from the gate

Add a version to `VERSIONS` in `agents.py` that is worse in a way this gate misses at least half the time. Small strata and faults that no grader checks are good places to look.

**Done when:** `trials` shows a catch rate under 50%, and you've added a case, a grader or a stratum that brings it above 80%, with a test.

### 5. Turn one backlog item into work

Take the first item from `backlog`. Write a ticket with the cause, three example cases, the change you'd try and the number that would prove it worked.

**Done when:** the ticket names a metric, a target and the command that measures it.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| Noise blocks good releases | `trials --candidate same`, "any drop blocks" | Blocking only on an interval below zero |
| An average hides a damaged group | The `regressed` version | Separate intervals for each stratum |
| People rerun until it's green | Change `seed=2` in `__main__.py` a few times and keep the best `gate` result | Nothing in the code. Fix the seeds and the number of repeats in advance |
| The judge rewards politeness | `judge`, "passed, human said no" | Calibration against people |
| Labels don't look like real answers | Write 20 easy labels and compare | Nothing. The correction assumes the judge errs equally often on both sets |
| No unsafe action seen, so it's called safe | Wilson for 0 of 20: up to 16% is still possible | More late refund cases, and a check inside the refund tool |

The last row deserves care. An evaluation can find an unsafe action, but it can't prove there is none. The refund tool itself should refuse late refunds.

## Verify your work

```bash
uv run pytest tests
```

Then, from the repository root, `uv run python tools/validate.py week-16` runs the tests, every command above and the comparison with the saved output. If you changed the demo on purpose, add `--update` and review the difference.

The formulas are tested against known values: Wilson intervals from published tables, the textbook kappa example, a normal approximation for the bootstrap, and a coverage test that checks how often a 95% interval contains the truth.

## Stretch challenges

- Replace the percentile bootstrap with the BCa method and compare the coverage for a stratum of 20 cases.
- Stop early: check after 40, 80 and 120 cases without raising the false alarm rate.
- Let the gate rerun automatically when it's undecided, and measure what that does to false alarms.
- Compare your Wilson and kappa functions with `scipy` or `scikit-learn` in a separate environment.

## Optional integrations

Any model can replace the function `judge`: send it one answer and the question, and ask for yes or no. A local model costs nothing and keeps the answers on your machine. A hosted one charges per token and receives every answer, so remove personal data first. Calibrate again whenever the model or its prompt changes, because the old confusion matrix describes a different judge.

## References

- [Binomial confidence intervals](https://www.itl.nist.gov/div898/handbook/prc/section2/prc241.htm) in the NIST handbook of statistical methods
- [numpy.random.Generator](https://numpy.org/doc/stable/reference/random/generator.html), used for the bootstrap
- [Cohen's kappa](https://scikit-learn.org/stable/modules/model_evaluation.html#cohen-kappa) in the scikit-learn guide
- [Adding error bars to evals](https://arxiv.org/abs/2411.00640), a paper on statistics for model evaluations
- AIMLJourney: [confidence intervals for evaluation results](https://aimljourney.com/read/w16-confidence-intervals-for-evals) and [calibrating an LLM judge](https://aimljourney.com/read/w16-judge-calibration)
