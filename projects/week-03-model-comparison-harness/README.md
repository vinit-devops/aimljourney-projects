# Week 3: Compare models on your own cases before you pick one

**Level:** intermediate · **Time:** 6 to 9 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

A support team at an invented delivery company wants a model to sort tickets: which team, how urgent, which order. Three model services are on the table. A public leaderboard favours one, the finance team favours the cheapest, and a developer has already written code that only works with the third.

None of that says how each one does on this company's tickets. Swapping services is also harder than it looks. One returns a parsed object, one returns JSON inside a string, and one returns a friendly sentence with JSON in the middle. They fail differently too.

You'll put all three behind one interface, define what a valid answer is, and run the same 36 labelled tickets through each. The result is a comparison you can defend, with its uncertainty shown.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Model APIs | Hide different requests, replies and streams behind one `Protocol` | `adapters.py` |
| Structured outputs | Check shape, then check facts the schema can't express | `runner.py`, `contracts.py` |
| Capability matrix | Treat unknown as no, and probe the claims | `capabilities.py` |
| Error taxonomy | Decide retry and fallback in one table | `errors.py` |
| Model evaluation | Measure a paired difference with an interval | `evaluate.py` |
| Routing | Send easy tickets to a cheap model and know what that risks | `router.py` |

Read `contracts.py` first, then follow one ticket through `adapters.py`, `errors.py` and `runner.py`.

## Architecture

```mermaid
flowchart LR
  tickets[tickets.json<br>36 labelled cases] --> evaluate[evaluate.py<br>score and compare]
  evaluate --> router[router.py<br>easy or hard?]
  router --> runner[runner.py<br>retry, validate, repair once]
  evaluate --> runner
  runner --> contract{Triage contract}
  runner --> A[Aster adapter<br>parsed tool input]
  runner --> B[Birch adapter<br>arguments as a string]
  runner --> C[Cedar adapter<br>text with fenced JSON]
  runner -.-> O[Ollama adapter<br>optional]
  matrix[capabilities.json] --> gates[capabilities.py<br>gates and probes]
```

**What's simulated:** Aster, Birch and Cedar are invented. Behind each is a set of keyword rules that reads the ticket and never sees the label, so it makes understandable mistakes. The same person wrote the rules and the tickets, so read the scores as practice data for the method, not as evidence about any model. Aster's rules always produce valid output, which stands in for a service that enforces a schema while writing. Latency and token counts are generated and prices are examples. The adapters, validation, retries and statistics are real.

## Design decisions and trade-offs

**A `Protocol`, with no base class.** Any object with `name`, `complete` and `stream` works, so an adapter never has to import the harness. A shared base class is better if adapters grow a lot of common behaviour. Many teams use a gateway library such as LiteLLM for this layer. It covers far more providers than a hand-written adapter, and you'd still need your own contract and evaluation.

**Validate even when the provider promises a schema.** Birch's matrix entry says it supports strict schemas, and the source is a launch announcement. The probe finds a priority outside the allowed list. Keep both the claim and the observation.

**One repair, then stop.** The model gets its errors back once. More attempts add cost and delay, and a model that repeats itself will keep doing so. Set the limit higher only if your own data shows the second repair succeeds often.

**Count a ticket as correct only if all three fields are right.** A ticket sent to the wrong team isn't mostly useful. If a person reviews every ticket anyway, scoring each field separately tells you more.

**Compare pairs, not averages.** Every model sees the same tickets, so the code takes the difference per ticket and resamples whole tickets. Hard cases then affect both sides equally.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-03-model-comparison-harness
```

## Run it

```bash
uv run python -m w03_model_harness demo
```

The full output is in [expected/demo.txt](expected/demo.txt). The score table (some columns removed):

```text
          correct  plain  tricky  rejected  repaired  no answer
aster       29/36   100%     61%         0         0          0
birch       22/36    94%     28%         3         3          1
cedar        9/36    39%     11%        17         8         10
router      28/36    94%     61%         0         0          0
```

On plain tickets Birch is close to Aster and costs under a third as much. The tricky half is where they separate. If you had only collected easy examples, you'd have picked the wrong model with confidence.

Next, the comparison:

```text
router minus aster   correct -3% [-8%, +0%] unclear
```

"Unclear" means the interval includes zero. The router might be slightly worse or no different, and 36 tickets can't tell you which. It is not evidence that they're equal.

Explore the pieces:

```bash
uv run python -m w03_model_harness score --no-repair
uv run python -m w03_model_harness shortlist --needs strict_schema,eu_region
uv run python -m w03_model_harness failures router
uv run python -m w03_model_harness errors
```

`failures` is the one to spend time with. Notice T27: the cheap model gives a valid, wrong answer, so the router never asks the strong one.

## Your tasks

### 1. Measure what the repair step is worth

Before running anything, look at `small_brain` in `fake_models.py` and predict how many of Cedar's rejected answers one repair can fix. Then compare `score` with `score --no-repair`.

**Done when:** you can say how many tickets each model gained in "no answer" and in "correct", why those two gains differ for Cedar, and what the extra calls cost per 1,000 tickets.

### 2. Write an adapter for a fourth wire format

Invent a service, `dogwood`, that streams one JSON object per line and puts tool arguments in a list of name and value pairs. Give it its own rules. Don't change `runner.py` or `evaluate.py`.

**Done when:** `dogwood` appears in the score table, the stream-joining test passes for it, and `git diff` shows no change to the runner or the evaluator.

### 3. Find out how many tickets you need

In a scratch script, repeat the ticket list 2, 4 and 8 times and compute the router and Aster comparison for each. Predict when the interval will stop touching zero.

**Done when:** you have the interval width at each size, and can explain why copying tickets is a cheat that real new tickets would not be.

### 4. Make the router notice doubt

The router escalates invalid answers and never doubts a valid one. Add a signal, for example a second cheap check that the category's words appear in the ticket. Predict how many of its eight mistakes you can catch first.

**Done when:** a paired comparison with the old router reports the change in correctness and in cost, and you've checked the plain tickets didn't get worse.

### 5. Replace the tickets with your own

Write 30 cases for a sorting task you know. Label them before you run any model, and ask a second person to label ten of them.

**Done when:** you know how often the two of you agree. No model can be shown to do better than your labels allow.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| Valid JSON with an invented order number | T23 in `failures birch` | `find_problems` checks the ticket text |
| A missing field where null was expected | `failures cedar` | The contract requires the field, and a repair adds it |
| A cut-off reply arrives with status 200 | T31 in `failures birch` | `classify` reads the stop reason |
| A refusal is retried on a more permissive model | Set `fallback` to true for `REFUSED` | The policy table forbids it, and a test checks |
| Two layers both retry, multiplying the load | Wrap `triage` in another retry loop and count calls | Retries live only in `_call` |
| Snapshot streams are treated as deltas | Yield `text_so_far` directly | A test joins each stream and compares it with the whole reply |
| Rules are tuned until the test set is perfect | Edit `careful_brain` until it scores 36 | Nothing here can. Keep a second set of tickets you never look at |

## Verify your work

```bash
uv run pytest tests
```

Then, from the repository root, `uv run python tools/validate.py week-03` runs the tests, every command above and the comparison with the saved output. If you changed the demo on purpose, add `--update` and review the difference.

## Stretch challenges

- Add McNemar's exact test for the correct and incorrect pairs. Does it agree with the bootstrap?
- Validate a stream as it arrives and stop paying as soon as the category is not allowed.
- Give each claim in the capability matrix a "checked on" date and fail the gate when it's too old.
- Run tickets concurrently with a limit of four, and keep the output in the original order.

## Optional integrations

If you run [Ollama](https://ollama.com/) yourself, the `ollama` command scores a local model on the same tickets: `python -m w03_model_harness ollama --model NAME --limit 10`, run through `uv run`. The model must already be downloaded, which can take several gigabytes. Tokens cost nothing and the tickets stay on your machine as long as the server is local.

The adapter was tested against a mock transport, not a live server. It passes the contract's JSON Schema in Ollama's `format` field and still validates the reply.

To add a hosted provider, write one more adapter. You'd pay per token and the provider would receive every ticket, so keep to invented ones.

## References

- [Pydantic: strict extra fields and model configuration](https://docs.pydantic.dev/latest/api/config/)
- [Python `typing.Protocol`](https://docs.python.org/3/library/typing.html#typing.Protocol)
- [JSON Schema: understanding the basics](https://json-schema.org/understanding-json-schema/)
- [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs)
- [LiteLLM documentation](https://docs.litellm.ai/) for a production gateway layer
- AIMLJourney: [provider capability matrix](https://aimljourney.com/read/w03-provider-capability-matrix) and [paired quality and latency trials](https://aimljourney.com/read/w03-paired-quality-latency-trials)
