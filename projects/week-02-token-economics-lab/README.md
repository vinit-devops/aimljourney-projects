# Week 2: Find out where the tokens, seconds and money go

**Level:** intermediate · **Time:** 6 to 8 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

Parcelwell, an invented delivery company, added a chat assistant to its support page. The estimate was based on the length of a customer's question. The first bill was several times higher.

Three things went wrong. Every turn resent the whole conversation, so late turns cost far more than early ones. Long prompts made customers stare at an empty box. And when a customer closed the tab, the server kept reading the reply from the model provider, paying for words nobody would see.

The team can't fix what it can't explain. You'll build small working versions of the parts that decide cost and speed, use them to price a conversation, and then write a streaming client that stops when it should.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Tokenization | Train a byte-pair tokenizer and explain why Hindi costs more than English here | `tokenizer.py` |
| Attention and the KV cache | Prove the cache changes the work and not the answer | `attention.py` |
| Sampling | Predict what temperature and top-p leave in play | `sampling.py` |
| Token economics | Price fresh input, cached input and output separately | `economics.py` |
| Async streaming | Name each way a stream fails, and stop both sides | `client.py` |
| Backpressure | Make a slow reader slow the sender | `client.py`, `server.py` |

Read the files in the order of the table. Each one stands alone except `attention.py`, which borrows `softmax` from `sampling.py`.

## Architecture

```mermaid
flowchart LR
  corpus[corpus.txt] --> tokenizer[tokenizer.py<br>learn joins, encode]
  prompts[prompts.json] --> economics
  tokenizer --> economics[economics.py<br>simulated clock, example prices]
  sampling[sampling.py<br>temperature, top-p] --> attention[attention.py<br>counted arithmetic]
  server[server.py<br>scripted replies] -- loopback socket --> reader
  subgraph client[client.py]
    reader[reader task] --> buffer[(bounded queue)]
  end
  buffer --> caller[your code]
```

What is real: the tokenizer training, the attention arithmetic, the sockets, the timeouts and the cancellation. What is simulated: the clock and prices in the cost table. What is scripted: the text the server streams. The transformer has random weights, so its output is meaningless, but its cache works the way a trained model's does.

## Design decisions and trade-offs

**Count multiplications instead of timing them.** A stopwatch on a tiny numpy model mostly measures Python. A counter gives the same answer on every laptop and shows how work grows with length. It does ignore memory bandwidth, which is what usually limits real decoding.

**Keep each phase on its own timer.** Waiting for the first piece of text, waiting between pieces and the total have different causes. One timeout would either cut off healthy long replies or let dead ones linger.

**Read ahead, but only a little.** A background task fills a queue of eight pieces so that small pauses in your code don't pause the network. When the queue is full the reader stops, the socket fills and the server has to wait. Reading directly, with no task, is simpler and is the better choice if you never need to read ahead.

**Require a final event.** A dropped connection and a finished reply can look identical to a reader. Only the `done` event marks the text as complete.

**Refuse when full.** Four connections and eight waiting callers are allowed. The next caller gets `TooManyWaiting` immediately. For an overnight batch job, waiting longer would be kinder than refusing.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-02-token-economics-lab
```

## Run it

```bash
uv run python -m w02_token_lab demo
```

The full output is in [expected/demo.txt](expected/demo.txt). Start with the cache:

```text
               read prompt    write rest  numbers kept
no cache         2,106,752    36,675,200             0
KV cache         2,106,752       650,880        10,112
```

Both runs do the same work to read the prompt (prefill). After that, the version without a cache rereads everything for each new token and does about 56 times more arithmetic. The price of the cache is memory: 10,112 numbers kept for one short conversation.

Now the bill, for a model with example prices:

```text
Model  Prompt                input    TTFT   total       cost   cached    TTFT       cost
deep   question only           171   0.51s   4.24s  $0.002763      120   0.43s  $0.002439
deep   turn 10, history      4,887   3.66s   7.38s  $0.016911    4,485   0.67s  $0.004802
```

TTFT is time to first token, the wait before any text appears. The customer typed the same question both times. By turn 10 it costs six times as much, because the history and documents go with it. Reusing the unchanged start of the prompt brings most of that back.

Then try the parts one at a time:

```bash
uv run python -m w02_token_lab tokens --text "Track PW7709"
uv run python -m w02_token_lab cache --prompt 256 --new 64
uv run python -m w02_token_lab sample --temperature 1.5 --top-p 0.9
uv run python -m w02_token_lab cost --output 600 --turns 20
uv run python -m w02_token_lab backpressure --buffer 4 --reader-ms 5
```

The last command prints times measured on your machine, so your numbers will differ from anyone else's.

## Your tasks

### 1. Give the tokenizer a second language

In the demo, German needs more than twice as many tokens as the English sentence it translates. Predict what happens to both rows if you add ten German paragraphs to `fixtures/corpus.txt` and keep `--merges 300`. Then do it, with text you write yourself.

**Done when:** you have the before and after counts for English and German, and can explain why helping one language can hurt the other when the number of merges is fixed.

### 2. Find the growth law

Run `cache` with `--new 16` and prompts of 32, 64, 128 and 256 tokens. Write down your guess for each "write rest" value first. Work out how each column grows when the prompt doubles.

**Done when:** you have a table of eight numbers and one sentence per row saying whether its growth is closer to linear or quadratic, and which term in `forward` causes it.

### 3. Add min-p

Min-p keeps every token whose probability is at least some fraction of the top token's. Add it to `probabilities` with a `--min-p` option. Compare it with top-p at temperature 2, where the scores are flat.

**Done when:** a test shows the top token always survives, and you can name a setting where top-p and min-p keep different tokens.

### 4. Retry the right failures

Write `stream_with_retry`. It may retry only errors marked `retryable`, at most twice, with a growing delay and some randomness. It must never retry after text has reached the caller. Pass the sleep function in, so tests don't wait.

**Done when:** tests show that `overloaded` is tried three times, `stalls` once, and that cancelling during a delay stops immediately with no surviving task.

### 5. Measure what backpressure buys

Run `backpressure` with `--buffer` set to 4, 40 and 200. Predict how many pieces the server manages to send before the reader leaves. Those pieces are what you'd pay for and throw away.

**Done when:** you can explain why the server gets ahead of the reader by more than the buffer size. Look for the other buffers between the two.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| A dropped connection looks like a short answer | `drops` in the demo | The client insists on a `done` event |
| A slow reader is mistaken for a dead server | Remove `timer.reschedule(None)` and run the tests | The idle timer stops while the buffer is full |
| The user leaves and generation continues | `endless` in the demo | Leaving the `async with` block cancels the reader and closes the socket |
| Cancellation is swallowed, so shutdown can hang | Catch `BaseException` in `_read` | Only `ModelError` and `httpx.HTTPError` are caught |
| A half-read generator outlives its request | Remove `aclosing` and count tasks right after a failure | The generator is closed explicitly, and tests look for survivors |
| `asyncio.Queue(0)` means unlimited | Pass `--buffer 0` | `Limits` refuses it |
| A token holds half of a character | Decode Hindi one token at a time | `decode` joins the bytes first |

Closing the socket tells a server that you've left. Whether a real provider stops generating and billing at that moment is up to the provider, so check its documentation.

## Verify your work

```bash
uv run pytest tests
```

Then, from the repository root, `uv run python tools/validate.py week-02` runs the tests, every command above and the comparison with the saved output. If you changed the corpus or the demo on purpose, add `--update` and review the difference.

## Stretch challenges

- Let two heads share one set of keys and values (grouped-query attention). Measure how the memory shrinks.
- Give the cost table a cache-write surcharge and find how many reuses pay for it.
- Send the reply through a second bounded stage, such as a profanity filter, and show the pressure passes through both.
- Draw 50 TTFT values from a distribution instead of one, then report the median and p95.

## Optional integrations

The project needs no model. If you have one, send it the three prompts from `economics.py` and compare its reported token usage with these counts. They won't match, because each model has its own tokenizer. A hosted model charges for input and output tokens and receives the full prompt. A local one keeps the text on your machine. Prices change, so read the provider's current page and replace the example numbers in `PROFILES`.

## References

- [Attention Is All You Need](https://arxiv.org/abs/1706.03762) for the attention formula used in `attention.py`
- [Neural Machine Translation of Rare Words with Subword Units](https://arxiv.org/abs/1508.07909), which brought byte-pair encoding to language models
- [The Curious Case of Neural Text Degeneration](https://arxiv.org/abs/1904.09751) for top-p (nucleus) sampling
- [Python: coroutines and tasks](https://docs.python.org/3/library/asyncio-task.html) on cancellation and timeouts
- [HTTPX async support](https://www.python-httpx.org/async/) for streaming responses
- AIMLJourney: [KV cache and TTFT](https://aimljourney.com/read/w02-kv-cache-and-ttft) and [asyncio task cancellation](https://aimljourney.com/read/w02-asyncio-task-cancellation)
