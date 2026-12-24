# Week 9: Decide between a workflow and an agent with evidence

**Level:** intermediate · **Time:** 5 to 8 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

Pebble & Pine sells home goods online. Its refund desk gets tickets like "PP-1003 arrived cracked" and also "I'd like to return just the tray". Most follow the same few steps. Some don't.

One developer wants a fixed workflow: read the reason, fetch the order, apply the rules. Another wants an agent, meaning a model that chooses its next step from a set of tools until the job is done. Each has a demo in which their design looks clever.

A good result is one test set, both designs, and an answer to four questions. How often is it right? What happens when it's wrong? What does it cost? Can we explain a decision to an unhappy customer?

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Workflow or agent | Compare both on the same tickets and choose | `workflow.py`, `agent.py` |
| Ports and adapters | Keep models and shops behind small interfaces | `ports.py`, `adapters.py` |
| Strategy | Swap whole designs behind one method | `ports.py`, `Desk` |
| Tool design | Write tools that stay safe when the model is wrong | `agent.py` |
| Budgets | Limit turns, tokens and time | `adapters.py` |
| Routing and reflection | Test two popular additions instead of assuming they help | `router.py`, `agent.py` |

Read the files in this order: `domain.py`, `ports.py`, `workflow.py`, `agent.py`, `scripted_model.py`, `router.py`, `evaluate.py`.

## Architecture

```mermaid
flowchart TB
  evaluate[evaluate.py<br>33 labelled tickets] --> desk{Desk<br>one method: handle}
  desk --> workflow[Workflow<br>1 model call, fixed steps]
  desk --> agent[Agent<br>loop with a budget]
  desk --> router[Router<br>picks one of the two]
  router --> workflow
  router --> agent
  workflow --> policy[domain.py<br>refund policy]
  agent -->|every refund| policy
  workflow --> ports[Ports: Model, Shop]
  agent --> ports
  ports --> scripted[ScriptedModel<br>rule-based stand-in]
  ports --> shop[MemoryShop]
```

A port is an interface the refund desk needs, such as "give me this order". An adapter is one way to provide it. The model here is a rule-based stand-in with written-in mistakes, listed at the top of `scripted_model.py`. It sees the messages and never the expected answers.

So these numbers don't tell you how good a real model is. They show you how to compare designs, and how each kind of mistake travels through each design.

## Design decisions and trade-offs

**The model proposes and code disposes.** The agent's `decide` tool runs the same policy code as the workflow before it accepts a refund. A misled model gets an error message instead of a payment. Without this check, one persuasive ticket could cost money.

**The model can't choose whose orders to see.** `find_orders` takes no email argument. The address comes from the ticket. A tool with fewer arguments has fewer ways to go wrong.

**Pay at the end.** Decisions collect in a draft, and money moves when the draft is final. If the budget runs out halfway, the draft is dropped and a person starts clean. The cost is that nothing happens for a ticket that was nearly done.

**Check budgets before a call, not after.** By then the tokens are spent. One call can still overshoot the token limit, because its size isn't known until it's made.

**Route with plain code.** The router looks for several order numbers, a mistyped one, or "only the". It's free and easy to explain. It also misses tickets it has no pattern for. A small model could route better, for the price of another call and another source of mistakes.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-09-workflow-versus-agent
```

## Run it

```bash
uv run python -m w09_workflow_agent demo
```

The full output is in [expected/demo.txt](expected/demo.txt). The main part:

```text
                                    workflow         agent  agent+review        router
solved, simple tickets                   90%           71%           81%           90%
solved, complex tickets                   0%           83%           75%           75%
paid out by mistake                  $138.00        $36.00       $138.00        $36.00
record and rule in the log              100%           48%           48%           91%
tokens per ticket                         19          1057          1597           428
```

The workflow wins on simple tickets, costs almost nothing, and can name the rule behind every decision. It can't do anything for complex ones, by design: "complex" here means a ticket that doesn't fit its steps. Most of those go to a person, which is slow but harmless. Four don't. It pays back a whole order when the customer returned one item, three times, and wrongly refuses a fourth.

The agent handles complex tickets and fails some easy ones. It counts days from the wrong date, and gets stuck checking a parcel for an angry customer. Reviewing its own work fixes three tickets and breaks two, for about 50% more tokens.

Two tickets beat everyone. A cushion "has a hole in it", which the stand-in doesn't read as damage. And "I decided not to return it" contains the word "return", so all four designs pay out. A better structure can't fix a misread request.

Watch a guard at work, then a ticket with two orders:

```bash
uv run python -m w09_workflow_agent trace t13
uv run python -m w09_workflow_agent trace t20 --desk router
```

The test set isn't your traffic. Re-weight it, then tighten the budget:

```bash
uv run python -m w09_workflow_agent mix --simple-share 0.9
uv run python -m w09_workflow_agent budget --turns 4
```

With 90% simple tickets, the router solves 89% for $0.39 per 1,000 tickets at the example price. The plain agent solves 73% for $2.97. The workflow alone solves 81% for $0.05, and that may well be the right first release.

## Your tasks

### 1. Find where the workflow stops being enough

Run `mix` with `--simple-share` at 1.0, 0.95, 0.9, 0.8 and 0.5. Say that a ticket handed to a person costs $4 and a wrong answer costs $25. Predict the crossover before you calculate it.

**Done when:** you have a table of total cost per 1,000 tickets for each design and share, and can name the share where the best design changes, or show that it doesn't.

### 2. Extend the workflow instead

Teach the workflow to handle "only the" and "just the" requests, using one more fixed step. Agents often get credit for cases that three lines of code would cover.

**Done when:** the workflow solves t22, t23 and t30, still uses one model call, and a test proves it refuses to guess when the named item isn't in the order.

### 3. Make the agent explain itself

Only 48% of the agent's tickets can be traced to a rule, because refusals are taken on trust. Make `decide` check every action against the policy and record the rule. Return an error that names the right action when they disagree, and teach the stand-in to follow it.

**Done when:** the traceable share passes 90%, t11 and t12 are solved without the review step, and you can say which mistakes this check still can't catch.

### 4. Set a budget from data

Run `budget` with `--turns` from 3 to 10. Predict the smallest number that doesn't stop any ticket that would have been solved.

**Done when:** you have a plot or table of solved tickets and tokens by turn limit, and a chosen limit with a reason that mentions t07.

### 5. Break the review step

The reviewer is wrongly suspicious of part refunds. Fix that in `ScriptedModel.review`. Then add a new, believable mistake and a ticket that triggers it.

**Done when:** the review variant beats the plain agent on complex tickets, your new ticket fails for the reason you predicted, and you can say what evidence you'd want before paying for reviews in production.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| The agent repeats one step for ever | `trace t07` | The turn budget, then a person |
| A customer's claim persuades the model | `trace t13` | The refund tool checks the policy itself |
| The agent wrongly refuses a refund | t11 and t12 in the demo | Nothing. Only payments are guarded. See task 3 |
| The model misreads the request | t33, wrong in all four designs | Nothing here. Ask the customer to confirm before paying |
| A review makes a right answer wrong | t22 and t23 with `agent+review` | Measuring it. Reviews aren't free improvements |
| A new design is tested on tickets that suit it | Compare the two `solved` rows | Results by ticket kind, then your own mix |

## Verify your work

```bash
uv run pytest tests
```

Then, from the repository root, `uv run python tools/validate.py week-09` runs the tests, every command above and the comparison with the saved output. Several tests replace the model with a puppet that asks for forbidden refunds directly, so the guards are tested without relying on good behaviour.

## Stretch challenges

- Run the agent on each ticket ten times with random mistakes, and report how much success varies.
- Let two tool calls run at once when they don't depend on each other. What happens to turns and time?
- Add a confirmation step for refunds and work out its effect on t33 and on customers who don't reply.
- Rewrite the workflow as a small state machine. Next week's project makes one survive a crash.

## Optional integrations

**A real model.** Write a class with the three methods of the `Model` port. `next_call` sends the messages and tool descriptions, and turns the reply into a `ToolCall`. In Anthropic's Messages API a tool request arrives as a `tool_use` block and you reply with a `tool_result` block. Other providers use similar shapes with other names. A local model is free and keeps tickets on your machine. A hosted one charges per token and receives the ticket text and order records, so use only this invented data. Set the turn budget first. No adapter is included.

Token counts here assume four characters per token, times are simulated, and the $3 per million tokens is an example number that treats input and output alike.

## References

- [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents) on workflows, routing and when to use an agent
- [Tool use with Claude](https://docs.claude.com/en/docs/agents-and-tools/tool-use/overview)
- [ReAct: reasoning and acting in language models](https://arxiv.org/abs/2210.03629) and [Reflexion](https://arxiv.org/abs/2303.11366)
- [Hexagonal architecture](https://alistair.cockburn.us/hexagonal-architecture/), the original description of ports and adapters
- AIMLJourney: [workflow versus agent](https://aimljourney.com/read/w09-workflow-vs-agent) and [agent execution budgets](https://aimljourney.com/read/w09-agent-execution-budgets)
