# Test two models and two prompts like software

**Week 3: Model APIs, structured outputs and model evaluation**

## The problem

A support team wants a small model to sort tickets into billing, access, bug and howto. Somebody tried five tickets in a chat window and said that the bigger model was clearly better. Since every answer was tidy JSON, the team was ready to release it. In the first week, most billing tickets went to the wrong desk.

A good result is a test that anyone can repeat, on the same tickets for every choice, with a clear yes or no at the end.

## What you will learn

- Run the same cases through several models and prompts.
- Force an answer into a JSON schema.
- See that a valid answer can still be wrong.
- Keep some cases back until the end, and find out why.
- Check the grader too.

## Architecture

```mermaid
flowchart LR
  T[24 tickets:<br/>12 tuning, 12 final] --> P[promptfoo]
  Q[2 prompts] --> P
  S[JSON schema] --> P
  P --> A[big: 8-bit model<br/>805 MB] & B[small: 4-bit model<br/>429 MB]
  A & B -- 96 answers --> G{Valid JSON?<br/>Right category?}
  G --> R[Table and<br/>results.json]
  R --> C[Second count and<br/>90 percent gate]
```

Both are the same model, Qwen3 0.6B, stored with more or fewer bits.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Compare with a known answer | Let another model grade | There is no single right answer, as with a summary. Then test the grader against people, as in week 8. |
| Force the schema while writing | Ask for JSON and repair it | The model server can't enforce a schema. |
| Two sets of tickets | One set for everything | Never here. The score on tickets you tuned with is too good. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [promptfoo](https://www.promptfoo.dev/docs/intro/) | 0.128.0 | MIT | Asks every question and grades the answers |
| [llama.cpp server](https://github.com/ggml-org/llama.cpp/tree/master/tools/server) | build 13719 | MIT | Runs both models |
| [Qwen3 0.6B](https://huggingface.co/ggml-org/Qwen3-0.6B-GGUF) | 8-bit and 4-bit GGUF | Apache-2.0 | The models |

Node.js counts the results a second time and runs the checks.

## Set up

You need Docker with Compose v2 and about 4 GB of free memory for it. From the repository root:

```sh
sh low-code/lab.sh setup week-03-test             # shows what would be downloaded
sh low-code/lab.sh setup week-03-test --download  # downloads it, at most 1.9 GB
```

## Run it

```sh
sh low-code/lab.sh check week-03-test
```

The run took under two minutes on an Apple laptop. Results are in `low-code/.lab/week-03-test-models-like-software/out/`. Open `table.txt` first: one line for each ticket, one column for each model and prompt.

This is what we counted. Each set has 12 tickets:

| Prompt | Model | Valid JSON | Right, tuning | Right, final |
| --- | --- | --- | --- | --- |
| short | big | 24 of 24 | 3 | 4 |
| short | small | 24 of 24 | 4 | 6 |
| rules | big | 24 of 24 | 8 | 5 |
| rules | small | 24 of 24 | 6 | 6 |

1. Every answer is valid JSON. Most answers with the short prompt are wrong. The big model says "howto" to almost everything.
2. The prompt with rules helps more than the bigger file does.
3. On the tuning tickets, the big model with rules looks best. On the final ones it is behind the small model. With 12 tickets, one answer is worth 8 points, so neither lead is safe.
4. The team asked for 90 percent. Nothing comes close, so the answer is no.

Your numbers may differ by an answer or two on another processor.

| File | What it is |
| --- | --- |
| `promptfooconfig.yaml` | Models, prompts, settings and assertions |
| `prompts/short.json`, `prompts/rules.json` | The two prompts |
| `schema.json` | The only shape an answer may have |
| `fixtures/tickets.csv` | Tickets, the right category and the set |
| `checks.json` | The second count and the gate |

## Experiments

Change a file, then use `sh low-code/lab.sh run week-03-test`. `git checkout low-code/week-03-test-models-like-software` puts the originals back.

### 1. Improve the prompt, then look at the final tickets

Add one example for each category to `prompts/rules.json`. Don't use tickets from the file. Look only at the tuning tickets while you work.

**Done when:** you have both scores for your best prompt. Our examples took the big model from 8 to 10 on the tuning tickets, and from 5 to 7 on the final ones. Say which number you would tell the team, and why.

### 2. Change nothing important

In `prompts/short.json`, change the order of the category names to "howto, bug, access or billing".

**Done when:** you have compared the scores with the table above. In our run, the small model fell from 10 right answers to 5, and the big one went from 7 to 8. Explain what this says about a prompt that somebody tested once.

### 3. Let the model be creative

Set `temperature` to 1 in `promptfooconfig.yaml`.

**Done when:** you have found that every answer is still valid JSON. In our run, the big model with rules got 8 and 6 right, instead of 8 and 5. Say why you can't call that an improvement, and how many tickets you would want before you do.

### 4. Add the tickets that hurt

Write six tickets that two people could sort differently, such as "I can't pay because the page logs me out". Ask a second person to label them without seeing your labels.

**Done when:** you have a rule for each ticket on which you disagreed, written into the prompt. The first check fails, because it expects 96 answers. Update its number.

## Failure modes

```sh
sh low-code/lab.sh break week-03-test no-schema
sh low-code/lab.sh break week-03-test answer-in-the-prompt
sh low-code/lab.sh break week-03-test kind-grader
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `no-schema` | The models are only asked for JSON. Many wrap it in other text, and a program can't read it. | The format check, and the comparison of the prompts |
| `answer-in-the-prompt` | The right category slips into the prompt. The scores jump, and the release looks ready. | The check on what the models were shown |
| `kind-grader` | The assertion only looks for the word "category". Everything passes. | The second count outside promptfoo |

## Verify your work

- `sh low-code/lab.sh check week-03-test` ends with "all checks passed".
- You can say what "valid" and "right" each prove.
- Your decision names the prompt, the model, the final score, the number of tickets and the gate.

## What is real and what is simulated

**Real:** both models, all 96 answers, the grading and the times.

**Simulated:** the tickets and their categories, which we wrote.

The models are tiny, so that this runs on a laptop. A larger one would score higher. The way of testing stays the same.

## Cost, data and cleanup

Everything runs on your computer without accounts or keys. promptfoo's telemetry, update checks and sharing are switched off, and the lab's network has no way out.

```sh
sh low-code/lab.sh stop week-03-test
```

The models stay in `low-code/.models/` for next time.

## References

- [promptfoo: assertions and metrics](https://www.promptfoo.dev/docs/configuration/expected-outputs/)
- [promptfoo: OpenAI-compatible providers](https://www.promptfoo.dev/docs/providers/openai/)
- [llama.cpp: server settings and API](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
- [JSON Schema: enumerated values](https://json-schema.org/understanding-json-schema/reference/enum)
