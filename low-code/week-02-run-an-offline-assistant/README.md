# Run a real assistant without the internet

**Week 2: LLM internals and token economics**

## The problem

A town library wants an assistant that answers questions about its rules. Members' questions may not leave the building, so a cloud service is out. Somebody tried a small model on an office computer. It was slow, it cut off answers, and once it told a member to bring a book back after four days instead of 21.

A good result is a model that runs offline, with settings you can explain and a clear idea of what it gets wrong.

## What you will learn

- Run a real language model on your own computer.
- Read the token counts and times it reports.
- See why the second question about a long text is quicker.
- Control randomness, answer length and the size of a prompt.
- Notice a fluent answer that is wrong.

## Architecture

```mermaid
flowchart LR
  Y[You: curl or<br/>the browser page] -- question and rules --> S[llama.cpp server]
  S --> K[(Cache: the last<br/>prompt, already read)]
  S --> M[Qwen3 0.6B<br/>805 MB file, read-only]
  M -- one token at a time --> S -- stream --> Y
  S --> N[Token counts, times<br/>and busy places]
```

The lab's network has no way out. The model file was downloaded once, during setup.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| A small local model | A large model in the cloud | The questions are hard, and the data may leave the building. |
| All rules in the prompt | Search first, send only the matching rules | The rules don't fit, or the model mixes them up. Week 9 does this. |
| Temperature 0 | A higher temperature | You want ideas, not facts. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [llama.cpp server](https://github.com/ggml-org/llama.cpp/tree/master/tools/server) | build 13719 | MIT | Runs the model |
| [Qwen3 0.6B](https://huggingface.co/ggml-org/Qwen3-0.6B-GGUF) | 8-bit GGUF | Apache-2.0 | The model |
| [curl](https://curl.se/docs/manpage.html) | 8.24.0 | curl licence | Sends the requests |

Node.js reads the results and runs the checks.

## Set up

You need Docker with Compose v2 and about 2.5 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-02-run             # shows what would be downloaded
sh low-code/lab.sh setup week-02-run --download  # downloads it, about 1.2 GB
```

## Run it

Talk to it first. This opens a chat page in your browser:

```sh
sh low-code/lab.sh open week-02-run
```

Then run the measured requests:

```sh
sh low-code/lab.sh check week-02-run
```

Look in `low-code/.lab/week-02-run-an-offline-assistant/out/`. Every answer has a `timings` part: `prompt_n` tokens were read, `cache_n` were reused, `predicted_n` were written. This is one run on an Apple laptop with 4 CPU cores:

| File | Reused | Read | Reading time | Answer |
| --- | --- | --- | --- | --- |
| `short.json` | 0 | 32 | 0.2 s | "You can keep a book for as long as you want…" |
| `handbook.json` | 5 | 405 | 0.8 s | "A book can be kept for up to four days." |
| `handbook-again.json` | 393 | 16 | 0.3 s | "A colour page costs 40 cents." |

1. The first answer sounds helpful and is invented. The model has no rules to read.
2. The second is wrong too, although rule 2 says 21 days. It took the four days from rule 5, about reserved books. Experiment 1 looks into this.
3. The third is right and starts sooner, because the rules were already read.
4. `limited.json` ends in the middle of a sentence, with `finish_reason` "length". `too-long-status.txt` holds 400: the prompt had 2,720 tokens and the model has room for 2,048.
5. `essay.txt` stops early. curl hung up after three seconds, and the model stopped writing.

Times and wording can differ on your computer. The checks look at what the server does, not at how clever the answers are.

| File | What it is |
| --- | --- |
| `llama.env` | The server's settings, with comments |
| `requests/*.json` | What is sent to the model |
| `requests/*.curl` | Which requests are sent, and where the answers go |
| `checks.json` | The checks |

## Experiments

Change a file, then use `sh low-code/lab.sh run week-02-run`. `git checkout low-code/week-02-run-an-offline-assistant` puts the originals back.

### 1. Get the right number of days

In `requests/handbook.json`, change only the question. Try "For how many days may I borrow a book?"

**Done when:** you get 21 days, and can explain why the first wording pulled in rule 5. Then write down why rewording isn't a fix you can give to every member of the library.

### 2. Let it think first

In `llama.env`, set `LLAMA_ARG_REASONING` to `on`. Look at `handbook.json` again.

**Done when:** you have found an empty answer, 60 used tokens and a `reasoning_content`. Raise `max_tokens` until an answer appears, and decide whether the longer wait is worth it.

### 3. Take away its room

Set `LLAMA_ARG_CTX_SIZE` to 256.

**Done when:** the question with the handbook is refused, and you can say how many tokens the rules, the question and the answer need together.

### 4. Serve two people

Set `LLAMA_ARG_N_PARALLEL` to 2 and open `slots.json`.

**Done when:** you have found that each place has 1,024 tokens instead of 2,048. Say what you must change so that two people can each use the full handbook with a longer question, and what it costs.

## Failure modes

```sh
sh low-code/lab.sh break week-02-run no-prompt-cache
sh low-code/lab.sh break week-02-run random-answers
sh low-code/lab.sh break week-02-run no-output-limit
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `no-prompt-cache` | The server reads all the rules again for every question | The number of reused tokens |
| `random-answers` | A high temperature without a fixed seed. The same question gets another answer each time. | The comparison of two equal requests |
| `no-output-limit` | A story runs on with nothing to stop it, while others wait | The reason the answer ended |

## Verify your work

- `sh low-code/lab.sh check week-02-run` ends with "all checks passed".
- You can point to the tokens that were read, reused and written.
- You can name one wrong answer, and say why a check on speed or format would never find it.

## What is real and what is simulated

**Real:** the model, every answer, every token count and every time. Nothing is recorded or replayed.

**Simulated:** the library and its twelve rules.

This model is very small, so that it runs on most laptops. A larger one makes fewer mistakes, but it still makes some.

## Cost, data and cleanup

Everything runs on your computer without accounts or keys. What you type stays there.

```sh
sh low-code/lab.sh stop week-02-run
```

The model stays in `low-code/.models/` for next time. Delete the file there if you need the space.

## References

- [llama.cpp: server settings and API](https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md)
- [Qwen3 0.6B model card](https://huggingface.co/Qwen/Qwen3-0.6B)
- [curl: config files](https://everything.curl.dev/cmdline/configfile.html)
