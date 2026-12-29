# Shrink a model, adapt it, or look it up

**Week 4: Open-weight models and fine-tuning choice**

## The problem

A repair company sorts messages about kitchen appliances into danger, fault and question. A small open model does it well, until customers start writing "zapped" instead of "shock". One engineer wants to fine-tune. Another wants a smaller model for the shop tablets. Somebody has already copied a weights file from a chat message.

A good result is a table that shows what each choice gains and costs on the same messages, and a gate that refuses files nobody approved.

## What you will learn

- See what quantization really does to a number.
- Notice when an average hides the damage from shrinking.
- Read what an adapter learned, and what it forgot.
- Tell a problem that needs training from one that needs a table.
- Catch a changed model file that every accuracy test would miss.

## Architecture

```mermaid
flowchart LR
  F[Weights and adapter] --> G{Hashes match<br/>the manifest?}
  G --> W[Full weights]
  W --> Q[8, 4 and 2 bits]
  W --> L[Plus a low-rank<br/>adapter]
  M[246 messages] --> A[As written]
  M --> K[After the glossary]
  A --> Q & L
  K --> B[4 bits]
  Q & L & B --> T[Usual, new and<br/>later words]
```

The whole model is three small CSV files. Each word has one weight for each class. Add up the weights of the words in a message, and the highest total wins. Quantization and low-rank adapters do the same arithmetic in a large model, on far bigger tables.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| A classifier you can read | A real language model | You need its actual quality. See the optional route below. |
| Three separate tests | One average | Never here. The average hides the words that changed. |
| Glossary before the model | More training | The new messages differ in style or structure, not only in words. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | The model, the shrinking, the adapter and the checks |

## Set up

You need Docker with Compose v2. From the repository root:

```sh
sh low-code/lab.sh setup week-04-shrink-adapt-or-look-up             # shows what would be downloaded
sh low-code/lab.sh setup week-04-shrink-adapt-or-look-up --download  # downloads it, about 33 MB
```

## Run it

```sh
sh low-code/lab.sh check week-04-shrink-adapt-or-look-up
```

Read `expected/options.csv`. Each score is the percentage of messages sorted correctly:

| Option | Weight bytes | Usual words | New words | Words that appeared later |
| --- | --- | --- | --- | --- |
| Full weights | 876 | 94.0 | 51.7 | 44.4 |
| 8 bits | 231 | 94.0 | 51.7 | 44.4 |
| 4 bits | 121 | 93.3 | 56.7 | 47.2 |
| 2 bits | 66 | 91.3 | 33.3 | 33.3 |
| Full weights and adapter | 1,484 | 85.3 | 100 | 25.0 |
| 4 bits and glossary | 121 | 93.3 | 100 | 100 |

Three things to notice:

- 8 bits change no answer and take about a quarter of the space.
- 2 bits look fine on usual words. On new words they fall to 33%, which is guessing between three classes, because the faint hints were rounded to zero.
- The adapter learned its nine new words perfectly and lost almost nine points on the usual ones. Words that appeared after it was trained got worse.

The glossary's perfect score is partly by design: each new word has an exact older equivalent. Experiment 3 shows what happens when that isn't true.

| File | What it is |
| --- | --- |
| `model/` | Weights, the adapter's two factors and the manifest of approved hashes |
| `fixtures/messages.csv` | 246 labelled messages in three groups |
| `fixtures/glossary.csv` | New words, the older words they stand for, and when they were added |
| `sql/evaluate.sql` | The gate, the model, every option and the checks |
| `expected/missed_dangers_4_bits.csv` | Dangers the 4-bit model missed |

## Experiments

Change a file, then use `sh low-code/lab.sh run week-04-shrink-adapt-or-look-up`. Results are in `low-code/.lab/week-04-shrink-adapt-or-look-up/out/`.

### 1. Try 3 bits

In `sql/evaluate.sql`, add 3 to the list of bit widths. Copy the "4 bits" line in `options` and in `sizes`, and change it to 3 bits. The size is `weights * 3 // 8 + 12`.

**Done when:** you have the row, 94 bytes with 93.3, 51.7 and 52.8, and one sentence on whether you would ship it. Look at the missed dangers before you answer, not only at the average.

### 2. Stack the adapter and the glossary

Add an option that uses the adapter's weights with the glossary's words. Predict its three scores first.

**Done when:** you can explain why it scores 85.0 on new words, worse than either idea alone. Remember which weights the adapter also changed.

### 3. Put a mistake in the glossary

Change `popping,sparks` to `popping,noisy`. Run it again.

**Done when:** you have found the five messages that are now wrong, and said who should review a glossary change before it goes live. A bad row acts at once, in every message.

### 4. Get past the gate

Change one digit in `model/base_weights.csv` and run the lab. Then update the hash in `model/manifest.csv` to match, using `shasum -a 256` or `sha256sum`, in all three places it appears.

**Done when:** the gate passes again, and you can explain what the manifest protects against and what it doesn't. Week 18 closes this hole with signatures.

## Failure modes

```sh
sh low-code/lab.sh break week-04-shrink-adapt-or-look-up
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `weights-tampered` | One word's weights are changed so that any message containing "eta" is pushed away from danger | Only the hashes. Every accuracy check still passes. |
| `glossary-not-updated` | December's words never reached the table | The test group for later words. The other two groups look healthy. |

## Verify your work

- `sh low-code/lab.sh check week-04-shrink-adapt-or-look-up` ends with "all checks passed".
- You have a one-page decision: which option you ship, its size, its worst group of messages and what would make you train an adapter instead.
- Your decision names the dangers it still misses.

## What is real and what is simulated

**Real:** the rounding, the matrix product of the adapter, every prediction, every score and the hashes. The weights and the adapter were trained once by the maintainers on separate synthetic messages.

**Simulated:** the messages, which come from word lists, and the scale. With 219 weights the adapter needs 152 numbers and saves little. In a table of 4,096 by 4,096, a rank-8 adapter needs 65,536 numbers instead of 16.8 million. Real quantized models use better methods than one scale for each column, and real speed depends on the hardware, so measure both on your own model.

## Cost, data and cleanup

The lab runs on your machine, needs no account and has no internet access.

```sh
sh low-code/lab.sh stop week-04-shrink-adapt-or-look-up
```

### Optional: a real model at two sizes

This route was not run when the project was tested. In the [Ollama library](https://ollama.com/library), pick one model and download two of its quantized tags. That is usually several gigabytes, so check the size first. Ask both the same 30 made-up questions, grade the answers without knowing which is which, and compare quality, memory from `ollama ps` and tokens per second. Read the model's licence before you use it at work. Remove the files with `ollama rm`.

## References

- [LoRA: Low-Rank Adaptation of Large Language Models](https://arxiv.org/abs/2106.09685)
- [Hugging Face: quantization concepts](https://huggingface.co/docs/transformers/quantization/concept_guide)
- [Ollama: importing a model](https://docs.ollama.com/import)
- [DuckDB documentation](https://duckdb.org/docs/stable/)
