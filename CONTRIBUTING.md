# Contributing

Fixes, clearer explanations and better experiments are welcome. Open an issue before starting a new project.

## Set up

Install [uv](https://docs.astral.sh/uv/), then run the full check from the repository root:

```bash
uv sync
sh tools/check.sh
```

## What every project must do

1. **Solve a believable problem.** Name who has it, what goes wrong today and what a good result looks like.
2. **Teach that week's topics.** Each objective in `project.json` names a topic, an outcome and the test that proves it.
3. **Run offline.** Synthetic fixtures, no keys, no paid services. Tests and documented commands run with outside connections blocked.
4. **Print the same demo every time.** `uv run python -m wNN_name demo` must match `expected/demo.txt` exactly. Seed randomness and inject clocks. Put real timings in other commands.
5. **Give learners work to do.** At least four tasks that change code or run an experiment. Each says what to do, what to measure and ends with a `**Done when:**` line the learner can check.
6. **Explain the design.** Include a mermaid diagram, the alternatives considered and when the choice would be wrong.
7. **Show how it fails.** Describe failure modes a learner can trigger, and test the important ones.
8. **Label simulations.** Say what is simulated, what it leaves out and what must be measured on a real system.
9. **Keep cloud and model services optional.** State the cost and what data leaves the machine.

## README sections

Use these second-level headings in this order: The problem, What you will learn, Architecture, Design decisions and trade-offs, Set up, Run it, Your tasks, Failure modes, Verify your work, Stretch challenges, Optional integrations, References. Every `uv run python -m wNN_...` command in the README must also be in `project.json`, which is how it gets tested.

## Code

Write small, typed modules with names from the problem. Prefer the standard library, then the locked dependencies. Comments explain why. Tests check behavior through public functions or the command line, including failures and edge cases. A test that cannot fail does not count.

## Before opening a pull request

```bash
uv run python tools/validate.py week-07 --update   # only if the demo changed on purpose
uv run python tools/catalog.py --write
sh tools/check.sh
```
