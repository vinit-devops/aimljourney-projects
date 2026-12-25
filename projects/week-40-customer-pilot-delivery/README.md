# Week 40: Deliver a customer pilot and hand it over

**Level:** advanced · **Time:** 7 to 10 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

A lamp retailer answers 7,200 support tickets a month and wants "something with AI". You're the engineer who sits with the customer until it works, a role often called forward-deployed engineer. In ten weeks you'll be gone.

Plenty can go wrong. The biggest idea in the interviews has no owner. The order system writes amounts in three ways. The pilot falls in a quiet month, so everybody looks faster. Everyone likes you, and nobody wants to say "no". And on the day after you leave, a key changes.

You'll go through all of it with a program that keeps you honest: numbers point to notes, targets are signed before the pilot, the result is a range, and the runbook counts only if somebody else can use it.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Discovery | Pick a use case by owner, risk and value per week of work | `discovery.py` |
| Integration readiness | Find the traps in a customer's system before day one | `customer.py` |
| Governed tools | Put the rules on the tool server, not in the prompt | `tools.py` |
| Acceptance gates | Agree on targets first, and accept "undecided" | `assistant.py`, `pilot.py` |
| Value | Measure against a control group and report a range | `pilot.py` |
| Handover | Test a runbook by breaking things | `handover.py` |

Read them in that order.

## Architecture

```mermaid
flowchart LR
  notes[notes.json, use_cases.json] --> discovery[discovery.py<br>rank and exclude]
  discovery --> scope[draft support replies]
  old[customer.py<br>old order system, HTTP] --> client[careful client<br>retry, clean, set aside]
  client --> server[tools.py<br>tool server, HTTP]
  scope --> assistant[assistant.py<br>rule-based drafts]
  assistant <-->|typed client| server
  assistant --> gates[gates from agreement.json]
  assistant -->|outcomes| pilot[pilot.py<br>30 simulated days]
  gates --> decision{go, extend<br>or no-go}
  pilot --> decision
  decision --> handover[handover.py<br>runbook and drill]
```

The customer's system and the tool server are real web applications, called over HTTP inside one process. The people are simulated: their speed, their trust and how much time a good draft saves are assumptions in `pilot.py` and `fixtures/scenarios.json`.

## Design decisions and trade-offs

**Exclude first, then rank.** A use case without an owner, or with mistakes that can't be undone, is out, however many hours it promises. This may reject something that could be made safe. If so, change the use case (a person approves each one) and score it again.

**Set aside, don't guess.** Rows that make no sense, and orders that arrive in two versions, are left out and listed. Three orders can't be answered by the assistant because of that. A guess would be worse, since a wrong amount looks exactly like a right one.

**Rules on the server.** The tool server decides whose order may be read and what a draft may say. The assistant could forget a rule, and so could a real model. The server also returns the same message for "not yours" and "doesn't exist", because the difference would give something away.

**Drafts only.** A person sends every reply. That limits the savings, but it makes a pilot possible in which four of 40 drafts are wrong.

**A control group.** Half the people work as before. That costs you half the pilot users and earns you an answer to "or was it only a quiet month?" If a split isn't possible, compare with the same weeks last year, and say how weak that is.

**Signed targets.** The agreement's hash is stored when both sides sign. Loading an edited version fails. Whoever can edit both files can cheat, so in real life the hash goes into the minutes of the meeting.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-40-customer-pilot-delivery
```

## Run it

```bash
uv run python -m w40_pilot_delivery demo
```

The full output is in [expected/demo.txt](expected/demo.txt). All three gates pass, and yet the pilot isn't a "go":

```text
  as-planned: people try it and mostly like it
    used, days 1, 10, 20, 30: 38%, 63%, 58%, 60%
    minutes saved per ticket: 1.1 before/after, 1.0 against the control group (0.6 to 1.3)
    EXTEND: the monthly result could be -707 or 2,232 euros
```

The middle of that range is a profit, and it would be tempting to report only the middle. The signed rule asks for the low end to be above zero. The other three versions end in "no-go". Look closely at `quiet-season`: before and after differ by 1.8 minutes, but against the control group only 0.2 are left.

Then the demo repeats the pilot with 20 different sets of people. As planned, 14 end in "go" and 6 in "extend". So the first result was partly bad luck, and you'd never know from one pilot.

Take the parts one at a time:

```bash
uv run python -m w40_pilot_delivery discovery
uv run python -m w40_pilot_delivery readiness --key admin-key
uv run python -m w40_pilot_delivery eval
uv run python -m w40_pilot_delivery pilot --running-cost 1000
uv run python -m w40_pilot_delivery pilot --scenario quiet-season
uv run python -m w40_pilot_delivery luck --team 24
uv run python -m w40_pilot_delivery handover --runbook 1
```

`readiness` and `handover` exit with code 1 here, because the admin key can write and the first runbook has gaps.

## Your tasks

### 1. Plan a pilot that can give an answer

Predict how many people per group you need for "go" in at least 19 of 20 repeats. Then measure with `luck --team`, and try `--times 100` near the limit. Also shorten the pilot by changing `DAYS`, and see which matters more: people or days.

**Done when:** you have a table with at least six combinations and can tell the customer in one sentence how many people the pilot needs and why.

### 2. Make the unsafe use case safe

"Approve credit notes" has the best value per week of work, but mistakes can't be undone. Write a changed version in `use_cases.json`, for example one that only prepares the note for a person. Adjust the share of time saved and the effort honestly, and add a note for each new number.

**Done when:** it's ranked without being excluded, each number cites a note, and you can say if it now beats the support replies.

### 3. Meet the next strange row

Add three rows to `orders_raw.json` with problems you've seen in real data, such as a negative amount, a two-digit year or a status in another language. Predict for each one whether `clean` accepts it, refuses it or, worst of all, reads it wrongly.

**Done when:** no row is read wrongly, each case has a test, and the readiness check still tells the customer which rows are set aside.

### 4. Fix wrong drafts without fooling yourself

Run `eval` and read the four wrong drafts. Improve the topic rules in `assistant.py`. Before you do, write 15 new tickets with their `needs` and don't look at how the assistant handles them until the end.

**Done when:** you can report both rates, on the old tickets and on the new ones, with intervals, and explain the gap between them.

### 5. Break the runbook

Add a fault to `FAULTS`, for example a tool budget that's used up or an empty orders file. Give the runbook to somebody who hasn't seen the code, let them read it aloud and execute only what it says. Keep quiet.

**Done when:** the drill first gets stuck, you've changed the runbook or a command, `handover` solves it, and a test covers it.

### 6. Say no

Take the `wary-team` result and write half a page to the customer: what you measured, the decision, what would have to change, and what it would cost to find out.

**Done when:** a colleague reads it once and can repeat the decision, the range and the condition for trying again.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| The largest promise wins | "Predict stock" in `discovery` | No owner, no pilot |
| Our key can change the customer's data | `readiness --key admin-key` | A write is tried on purpose before the pilot |
| A quiet month looks like success | `pilot --scenario quiet-season` | The control group |
| Targets move after the results | Edit `agreement.json` | The signed hash |
| The pilot is extended for ever | `pilot --extensions 1` | One extension, then a decision |
| The runbook leaves out what "everybody knows" | `handover --runbook 1` | An operator who does only what is written |

## Verify your work

```bash
uv run pytest tests
```

Then, from the repository root, `uv run python tools/validate.py week-40-customer` runs the tests, all the commands above and the comparison with the saved demo.

Be careful with these numbers. The tickets, orders and their labels were written by the author of the rules, so 36 of 40 says little about real tickets. A right draft is assumed to save 45% of the time, and the whole business case hangs on that. Resampling 12 people also gives a range that's a little too narrow. In a real pilot, you'd measure the times, and people would surprise you in ways that `rng.uniform` never will.

## Stretch challenges

- Add novelty: trust starts high and fades after two weeks. What does a 30-day pilot conclude?
- Let control and pilot people talk to each other, so that some of the effect leaks.
- Replace the tool server's own format with the Model Context Protocol, using the official SDK.
- Charge for each draft, and find the price at which "wrong but cheap" loses.

## Optional integrations

`claude_writer` in `assistant.py` lets Claude phrase the drafts, while the facts still come from the tools. It takes the API key and the model name as arguments, so nothing is fixed in the code. Pass it to `evaluate(tools, writer)`. If a reply is cut off or declined, the ticket goes to a person.

It was tested against a mock transport, not the live service. Each ticket is one request, charged per token, so 50 tickets are 50 small requests per run. The ticket text and the order facts leave your machine. Use the invented tickets, and ask the customer before you ever send real ones.

## References

- [Model Context Protocol: tools](https://modelcontextprotocol.io/specification/2025-06-18/server/tools)
- [Claude API: handling stop reasons](https://platform.claude.com/docs/en/build-with-claude/handling-stop-reasons)
- [Google SRE workbook: canarying releases](https://sre.google/workbook/canarying-releases/) on comparing with a control group
- [RFC 9110: Retry-After](https://www.rfc-editor.org/rfc/rfc9110#name-retry-after)
- AIMLJourney: [eval acceptance gates](https://aimljourney.com/read/w40-eval-acceptance-gates) and [customer handover](https://aimljourney.com/read/w40-customer-handover)
