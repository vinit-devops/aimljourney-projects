# Week 26: An AI roadmap that changes when evidence arrives

**Level:** advanced · **Time:** 6 to 9 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

Linden Freight, an invented haulage company, has seven AI ideas and six people. Each idea came with a slide showing one large number. Finance wants to know which numbers to believe. The risk committee wants to know what could go wrong. Next year, somebody will ask why the driver app is still running when hardly anyone opens it.

Most roadmaps can't answer that last question, because nothing on them says what would change the plan. This project builds one that can. Forecasts are ranges, the stop rule is agreed before anybody is attached to the work, and measured use changes both the forecast and the schedule.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Adoption and return | Forecast value from a range and an adoption curve | `forecast.py` |
| Risk appetite | Find the controls that make a risk acceptable, or refuse it | `risk.py` |
| Portfolio planning | Schedule work by dependency, capacity and what it makes possible | `plan.py` |
| Feedback loops | Update a forecast with measurements and act on the result | `plan.py` |
| Written strategy | Produce an RFC, a roadmap and a runbook index | `documents.py` |

Read `contracts.py` first, then follow the table.

## Architecture

```mermaid
flowchart LR
  portfolio[portfolio.json<br>ranges, owners, risks] --> forecast[forecast.py<br>3,000 possible futures]
  portfolio --> risk[risk.py<br>appetite and controls]
  forecast --> plan[plan.py<br>rank and schedule]
  risk --> plan
  evidence[evidence.json<br>measured use] --> weigh[forecast.py<br>reweigh the futures]
  forecast --> weigh
  weigh --> decide[plan.py<br>continue, stop, look closer]
  decide --> plan
  plan --> documents[documents.py<br>RFC, roadmap, runbooks]
```

The loop on the right is the point. Evidence goes back into the same forecast that justified the work, and the decision goes back into the same scheduler.

## Design decisions and trade-offs

**Every future gets its own adoption curve.** People don't all start on launch day. Use follows an S shape: slow, steep, then flat. Each draw picks a monthly value, a final adoption level and a speed, and value counts only for people who are using the thing.

**A measurement reweighs the futures.** After four months, 7% of drivers use voice notes. The model keeps its 3,000 futures and gives more weight to those that would have shown about 7% in month 4. This is Bayes' rule by importance weighting. The alternative is to multiply 7% by the value and call that the new forecast, which ignores that use might still be growing.

**Money already spent doesn't count.** The question in month 9 is whether carrying on pays from here. Building costs are left out of that calculation. They stay in the full forecast, where they belong.

**The foundation is allowed to lose money.** Alone, the shared gateway has a 45% chance of a positive result, below the 50% floor for starting. It starts anyway because five other ideas need it. The ranking gives it half the expected result of what it makes possible. Half is a judgement, there to stop every platform team from claiming everybody's benefit.

**Risk isn't traded against return.** Automatic credit limits have the best forecast by a wide margin and are refused, because no available control brings the chance of a severe event under 5% a year. If you let return buy its way past that rule, you have a preference and not an appetite.

**A greedy scheduler.** It places work in ranking order at the first month that fits. An optimiser might squeeze in more. You can explain this one to a room in a minute, and with ranges this wide the extra precision would be imaginary.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-26-ai-strategy-and-roi-model
```

## Run it

```bash
uv run python -m w26_strategy_model demo
```

The full output is in [expected/demo.txt](expected/demo.txt). The turning point:

```text
worth of carrying on   before p50  after p50         chance  decision
gateway                        40         41     77% to 78%  continue
voice-notes                   183        -54     88% to 30%  stop
```

The agreed limit is 40%, so voice notes stop in month 9. Dispatch by voice depended on them and leaves the plan before anyone starts building it. That frees three people, and quote drafting, which had no room before, takes the slot.

Everything here is simulated from ranges I invented, and I chose the evidence so that one initiative crosses the line. I also settled on the 40% limit after seeing what that evidence gave, which is exactly what a real team must not do. The project shows how the loop works. It says nothing about how often real driver apps fail.

Try your own measurement, another team size, and the documents:

```bash
uv run python -m w26_strategy_model what-if --initiative voice-notes --adoption 0.1 --months-live 4
uv run python -m w26_strategy_model demo --capacity 7
uv run python -m w26_strategy_model rfc
uv run python -m w26_strategy_model runbooks
```

The first is worth a pause. A single reading of 10% in month 4 still leaves a 64% chance that carrying on pays. The demo's evidence was stronger because it had two readings showing almost no growth, plus a measured value below the forecast.

## Your tasks

### 1. Find the reading that stops it

Predict the adoption in month 4 at which voice notes should stop, given only that one reading. Then search with `what-if`. Repeat for month 2.

**Done when:** you have both thresholds, or can show that no single reading in that month is enough, and can explain the difference between the months.

### 2. Price another person

Run the demo with capacities from 4 to 9. Before you start, guess where more people stop helping.

**Done when:** you have a table of capacity against initiatives scheduled in the first plan, and one sentence on what limits the plan once people no longer do.

### 3. Tie dependants to what they depend on

Dispatch by voice is forecast as if it had nothing to do with how many drivers use voice notes. That's wrong. Change `forecast.py` so that an initiative's adoption can't exceed that of the item it needs, draw by draw.

**Done when:** a test shows the median of `voice-dispatch` falling when the adoption range of `voice-notes` falls, and you've noted whether the first plan changes.

### 4. Close the runbook gap

Claims triage goes live in month 9 without a runbook, and the program only reports it. Turn that into a gate: no runbook, no launch. Then write the missing runbook in a copy of `fixtures/portfolio.json`.

**Done when:** a test shows the launch being held without the runbook and going ahead with it.

### 5. Argue with the committee

Automatic credit limits are refused with every control in place. Invent one more control and work out how effective it must be, using the `keeps` field, for the committee to accept with conditions.

**Done when:** you know the value to two decimals, and you've written down how you'd prove such a control works before trusting it.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| Full use is assumed from day one | Set `adoption` to 1 and `months_to_half` to 0.1 | The curve and its range are explicit inputs |
| The forecast range was simply wrong | `what-if --adoption 0.8` | Too few futures fit, so it says "look closer" instead of trusting them |
| A foundation is stopped by its own weak numbers | Feed low use for `gateway` | Items that others have been built on are never stopped automatically |
| Past spending keeps something alive | Add building costs back into `remaining` | Only future value and cost count |
| History gets edited to fit the new plan | Compare start months before and after | Begun work keeps its place, and stopped work stays visible |
| The evidence is measured badly | Raise the reported adoption | Nothing here can. The `source` field makes somebody say where it came from |

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-26-ai-strategy` runs the tests, every command above and the comparison with the saved output. A property test tries different team sizes and checks that no plan exceeds its people or starts work before what it needs.

## Stretch challenges

- Add a fixed cost for stopping something, such as moving users back. See whether the 40% rule still makes sense.
- Correlate the futures: if one tool is adopted slowly, others in the same company probably are too.
- Work out the value of measuring earlier. What would it have been worth to know in month 6?
- Record each forecast with the month it was made. After a year, check how often results fell between p10 and p90.

## Optional integrations

None needed. To use it at work, put your own ranges in a file and pass `--portfolio`. Real budgets, risks and names belong in a private folder, so keep them out of any public fork and out of hosted models.

## References

- [NIST AI Risk Management Framework](https://www.nist.gov/itl/ai-risk-management-framework) on mapping, measuring and managing AI risk
- [Google SRE Book: being on-call](https://sre.google/sre-book/being-on-call/) on ownership after launch
- [DORA: working in small batches](https://dora.dev/capabilities/working-in-small-batches/) on learning early
- [Python random](https://docs.python.org/3/library/random.html), including the triangular distribution
- AIMLJourney: [architecture strategy](https://aimljourney.com/read/w26-architecture-strategy) and [risk committee review](https://aimljourney.com/read/w26-risk-committee-review)
