# Week 4: Shrink, adapt and verify an open-weight model

**Level:** intermediate · **Time:** 6 to 9 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

An invented freight company sorts customer messages with a small model it hosts itself. An open-weight model is one whose trained numbers you can download, so you can run it, change it and lose track of it.

Four requests arrive in the same week. Operations wants it to run on cheaper hardware. The depots want it to understand their jargon, because "linehaul no-show" means a late delivery and the model has never seen those words. Someone suggests training it on depot closing times too. And security asks a simple question nobody can answer: is the file in production the one we approved?

You'll work through all four on a model small enough to train in a fraction of a second, so you can see every number move.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Quantization | Store weights in 8 to 2 bits and measure the damage | `quantize.py` |
| LoRA | Train a small add-on to frozen weights, then merge it | `model.py` |
| Provenance | Refuse changed files and formats that can run code | `checkpoint.py` |
| Fine-tuning or retrieval | Test both on facts that change | `facts.py` |
| Profiling | Find the slow part before changing anything | `profile` command |

Read `data.py`, then `model.py`. The other modules build on those two and don't depend on each other.

## Architecture

```mermaid
flowchart LR
  phrases[phrases.json<br>plain words and jargon] --> data[data.py<br>messages to features]
  data --> base[model.py<br>train the base]
  base --> quantize[quantize.py<br>8, 4, 3, 2 bits]
  base --> lora[model.py<br>LoRA adapter]
  base --> save[checkpoint.py<br>save and write manifest]
  save --> verify{verify<br>approved digest}
  verify -- match --> load[load tensors]
  verify -- anything else --> refuse[refuse]
  facts[facts.py] --> compare[trained model<br>or lookup]
```

The model is a real one, trained by the gradients in `model.py`, though it's a classifier with 49,440 weights and not a language model. Every accuracy and file size is measured. Only the "8B model" memory column is arithmetic. The messages are generated.

## Design decisions and trade-offs

**A classifier in place of a language model.** Quantization and LoRA act on weight matrices, and a two-layer classifier has two of them. You can retrain it in every test. What you lose is scale: the exact percentages here say nothing about a model with billions of weights.

**One scale per block of 32 weights.** A single large weight stretches the scale and makes its neighbours less precise. Small blocks limit that. They also cost more, since every block stores its own scale. Production formats make the same trade with cleverer rounding.

**Freeze the base and train an add-on.** LoRA (low-rank adaptation) learns two thin matrices for each layer whose product is added to the frozen weights. At rank 4 that's 4,504 numbers, about 9% of the model. You can keep one base and many small adapters. If you only need one task and have the memory, a full fine-tune is simpler and scores slightly higher here.

**Keep the approved digest somewhere else.** A digest is a fingerprint of a file's contents. A manifest stored beside the weights protects against accidents. Anyone who can replace the weights can replace the manifest too, so `verify` needs a digest from another place, such as a reviewed config file. Production systems go further and sign it.

**Refuse whole formats.** Loading a Python pickle can run any function its author chose. Scanning pickles for bad content is a losing game. A file with only numbers and a header has nothing to run.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-04-open-weight-model-workbench
```

## Run it

```bash
uv run python -m w04_open_weights demo
```

The full output is in [expected/demo.txt](expected/demo.txt). Quantization first:

```text
Weights    file bytes   size  mean error  correct  same answer
float32       197,926   100%      0.0000    87.3%       100.0%
int8           55,955    28%      0.0012    87.3%       100.0%
int4           31,235    16%      0.0222    87.6%        98.8%
int2           18,874    10%      0.1774    85.1%        93.3%
```

Look at int4. Its accuracy went up slightly, which is luck: 1.2% of answers changed and a couple more landed right than wrong. "Same answer" is the better early warning, because it can't hide changes that cancel out.

Then the jargon:

```text
Option                 numbers trained  file bytes   jargon   plain
base, unchanged                      0           0    19.0%   87.3%
base with glossary                   0           0    40.9%   87.3%
LoRA rank 4                      4,504      18,349    82.5%   64.4%
full fine-tune                  49,440     197,926    85.0%   83.1%
```

The adapter learned the jargon and got much worse at plain messages. That's called forgetting. You'll often read that LoRA forgets less than full fine-tuning. On this tiny model, with these settings, it forgot more. Published findings are a starting guess for your own model, so measure both columns. An adapter does have one advantage: switch it off for plain messages and the base is untouched.

Now the individual experiments:

```bash
uv run python -m w04_open_weights quantize --bits 3 --block 8
uv run python -m w04_open_weights lora --ranks 1,2,4,6
uv run python -m w04_open_weights facts --changes 16
uv run python -m w04_open_weights verify
uv run python -m w04_open_weights profile --lines 12
```

`facts` compares a model trained on depot closing times with a lookup in a table. The model knows every wording it was trained on and still misses some new ones. When the times change it carries on giving the old answers, with no sign that anything is wrong. The lookup is right for every depot it recognises and says so when it doesn't. `profile` prints real timings, so yours will differ.

## Your tasks

### 1. Find the smallest acceptable model

You may lose at most one percentage point of accuracy and at most 3% of answers may change. Predict the best combination of `--bits` and `--block`, then search with the `quantize` command.

**Done when:** you have a table of at least eight combinations and the smallest file that meets both limits, and can explain why a tiny block can make a 3-bit file bigger than a 4-bit one.

### 2. Stop the forgetting

Mix some plain messages into the adapter's training data. Start with 20 and predict how many you'll need to keep plain accuracy above 80%.

**Done when:** you have measured jargon and plain accuracy for at least four mixes, and a new test protects the one you chose.

### 3. Combine the adapter with a quantized base

Run a full-precision adapter beside an int4 base. Then train the adapter against the int4 base from the start, which is the idea behind QLoRA.

**Done when:** you can report the accuracy and total file size of both versions, and say whether training against the rounded weights recovered anything.

### 4. Make retrieval fail less

The lookup can't answer when customers shorten a depot name. Match on a prefix, but only when exactly one depot fits. Predict the new score first.

**Done when:** the "no answer" count drops, "wrong" stays at zero, and a test covers a prefix that matches two depots.

### 5. Speed up the measured bottleneck

Run `profile`, pick the function with the most time in the `tottime` column, and change only that. Hashing the same word over and over is one candidate.

**Done when:** a second profile shows the improvement, the demo output is identical, and you can say what share of total time you removed.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| Accuracy hides changed answers | Compare the int4 row's last two columns | Report agreement with the original too |
| int4 saves no space | Replace `pack` with a plain copy | Bits are packed, and a test checks file sizes |
| An adapter breaks the old task | The "plain" column | Always test the old task as well |
| Weights and manifest are swapped together | `verify`, third line | The approved digest is stored elsewhere |
| A pickle is renamed to look safe | `test_a_renamed_pickle_is_parsed_as_data_and_rejected` | The loader only reads a header and numbers |
| A header claims more data than the file holds | Edit `data_offsets` | Every range is checked before use |
| Stale facts are given confidently | `facts --changes 16` | Keep changing facts outside the weights |

`verify` and `load_tensors` read the file separately, so a file swapped between the two would slip through. Copy approved files to a folder only the server can write to.

## Verify your work

```bash
uv run pytest tests
```

Then, from the repository root, `uv run python tools/validate.py week-04` runs the tests, every command above and the comparison with the saved output. If you changed the demo on purpose, add `--update` and review the difference.

## Stretch challenges

- Copy the package to a folder of your own and give it a `pyproject.toml` with an entry under `[project.scripts]`, so that `open-weights demo` works after `uv tool install .`.
- Record the base model's manifest digest as the `parent` in an adapter's manifest. Refuse to load the adapter on any other base.
- Sign the manifest digest with a private key and verify it with the public one.
- Quantize one layer at a time and find out which one the answers depend on more.

## Optional integrations

To try this on a real language model, use [Transformers](https://huggingface.co/docs/transformers/) in a separate environment and compare a small model at full precision and in 8 bits. The software is free. Expect a download of a gigabyte or more, and check the model's license before using it at work. Your text stays on your machine. Prefer `.safetensors` files, and be wary of any option that lets a download run its own code.

## References

- [LoRA: Low-Rank Adaptation of Large Language Models](https://arxiv.org/abs/2106.09685)
- [LoRA Learns Less and Forgets Less](https://arxiv.org/abs/2405.09673), a study to compare with your results
- [QLoRA: Efficient Finetuning of Quantized LLMs](https://arxiv.org/abs/2305.14314)
- [Safetensors format](https://github.com/huggingface/safetensors), the layout `checkpoint.py` follows in part
- [Python `pickle` security warning](https://docs.python.org/3/library/pickle.html) and [the Python profilers](https://docs.python.org/3/library/profile.html)
- AIMLJourney: [quantization](https://aimljourney.com/read/w04-quantization) and [RAG or fine-tuning](https://aimljourney.com/read/w04-rag-vs-fine-tuning)
