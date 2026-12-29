# Shrink a real model and find what it lost

**Week 4: Open-weight models and fine-tuning choice**

## The problem

A repair company sorts customer messages into danger, fault and question. The model works, but it has to fit on old shop tablets. An engineer shrank it to a quarter of its size and reported "same score as before". A week later, a message about a scorched wall was filed as an ordinary fault.

A good result is a smaller model with a short report that says what it gained, what it lost and on which messages, measured fairly.

## What you will learn

- Quantize a real model to 8 bits and see which bytes went away.
- Find an error that an average hides.
- Tell what a model remembers from what it can handle.
- Compare the speed of two models without fooling yourself.

The article [Quantization: smaller, faster models](https://aimljourney.com/read/w04-quantization) explains the number formats and scales used here.

## Architecture

```mermaid
flowchart LR
  F[Full model<br/>32-bit numbers] --> Q[Quantize] --> S[Small model<br/>8-bit numbers and scales]
  E[24 examples<br/>with labels] --> F & S
  T[45 messages<br/>never seen] --> F & S
  F & S --> R[Bytes, answers by group,<br/>changed answers, warm time]
  R --> C[Checks]
```

The model turns a text into 384 numbers that stand for its meaning. The examples of each class are averaged into one point. A new message gets the class of the nearest point.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Quantize after training | Train with rounding in mind | You train the model anyway and 8 bits lose too much. |
| One scale per channel | One scale per table | The hardware supports nothing else. |
| Three groups of tests | One average | Never here. The average hides the lost danger. |
| A few examples and a nearest point | Fine-tuning | You have hundreds of labelled messages. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [ONNX Runtime](https://onnxruntime.ai/docs/performance/model-optimizations/quantization.html) | 1.32.0 | MIT | Quantizes and runs the model |
| [all-MiniLM-L6-v2](https://huggingface.co/Xenova/all-MiniLM-L6-v2) | commit `751bff3` | Apache-2.0 | The model, 90 MB |

The lab also uses a small supplied program, `low-code/images/onnx/onnx_lab.py`. You don't need to read or change it.

## Set up

You need Docker with Compose v2. From the repository root:

```sh
sh low-code/lab.sh setup week-04-shrink-a-r             # shows what would be downloaded
sh low-code/lab.sh setup week-04-shrink-a-r --download  # downloads it, about 290 MB
```

The second command also builds a small image on your computer from pinned packages.

## Run it

```sh
sh low-code/lab.sh check week-04-shrink-a-r
```

Open `low-code/.lab/week-04-shrink-a-real-model/out/results.json`. This is what we measured, in Docker on an Apple laptop with 2 threads:

| | Full model | Small model |
| --- | --- | --- |
| File | 90.4 MB | 23.0 MB |
| Right on the examples themselves | 100% | 100% |
| Right on usual words | 100% | 100% |
| Right on new words, such as "zapped" | 73.3% | 73.3% |
| Right on messages said indirectly | 60.0% | 60.0% |
| Warm time for one message | about 1.9 ms | about 0.9 ms |

Three things to notice:

- Shrinking changed no answer here. The file is a quarter of the size.
- The model is perfect on its own examples and weak on messages in another style. Shrinking didn't cause that, and a bigger file wouldn't fix it. The score on the examples tells you nothing about new customers.
- The small model was faster on this computer. That isn't a law. On another processor the gain can be smaller, or the small model can be slower. Your numbers will differ, so no check depends on them.

On another processor, one or two answers may differ too, because rounding is done by different instructions.

| File | What it is |
| --- | --- |
| `settings.json` | How to shrink, threads, longest text and timing |
| `fixtures/examples.csv` | 8 labelled messages for each class |
| `fixtures/tests.csv` | 45 messages in three groups, never used as examples |
| `checks.json` | The checks |

## Experiments

Change a file, then use `sh low-code/lab.sh run week-04-shrink-a-r`. `git checkout low-code/week-04-shrink-a-real-model` puts the originals back.

### 1. Find the lost danger

Set `one_scale_per_channel` to `false`. Compare the number of right answers of both models, then read `changed_answers`.

**Done when:** you have found that both models get 35 of 45 right, although one of them files "It went bang and singed the wall" as a fault. Work out how many bytes the better setting costs, and say whether you would pay them.

### 2. Shrink only one part

Set `parts` to `["Gather"]`, which is the table of word vectors. Then try `["MatMul"]`, which is the calculation. Predict the file size and the speed first.

**Done when:** you can explain why the first makes the file 40% smaller but hardly changes the speed, and the second does both.

### 3. Teach it another style

Write nine new indirect examples, three for each class, and add them to `fixtures/examples.csv`. Don't copy from the tests.

**Done when:** you have the new score for each group. With ours, the indirect messages rose from 60.0% to 86.7%, and new words fell from 73.3% to 66.7%. Say why one group can get worse.

### 4. Time it unfairly

Give the full model 1 thread and the small one 4. Then give both 1 thread.

**Done when:** you have three ratios for the same two models, and one sentence that a report on speed must always contain. Compare `fastest` and `slowest` too, to see how far you can trust one number.

## Failure modes

```sh
sh low-code/lab.sh break week-04-shrink-a-r one-scale-for-everything
sh low-code/lab.sh break week-04-shrink-a-r tested-on-the-examples
sh low-code/lab.sh break week-04-shrink-a-r unfair-stopwatch
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `one-scale-for-everything` | A few large weights force coarse steps on all others. One danger is lost and one other answer gets better, so the average stays the same. | The check on dangers, not the average |
| `tested-on-the-examples` | The hard messages are replaced by copies of examples. The score jumps to 100%. | The comparison of tests with examples |
| `unfair-stopwatch` | The small model gets four threads and the full one gets one. | The check on equal settings |

The first fault depends on your processor's rounding. If it isn't caught on your computer, read `lowest_similarity` in both reports: it still shows the larger rounding error.

## Verify your work

- `sh low-code/lab.sh check week-04-shrink-a-r` ends with "all checks passed".
- Your report has the bytes, the score of each group, the changed answers and the time with its conditions.
- You can say what shrinking lost, what the examples never covered, and why these are different problems.

## What is real and what is simulated

**Real:** the model, the quantization, every answer, every byte and every time. The small model is made on your computer.

**Simulated:** the messages, which we wrote. With 15 messages in a group, one message is worth 6.7 points, so small differences mean nothing. A real decision needs hundreds of real messages, with more weight on dangers.

This model reads text and doesn't write any. Large models that write text use other methods and fewer bits, as the article explains.

## Cost, data and cleanup

Everything runs on your computer without accounts or keys. While it runs, the lab has no network at all.

```sh
sh low-code/lab.sh stop week-04-shrink-a-r
```

The model stays in `low-code/.models/` for next time. Delete its two files there if you need the space.

## References

- [AIMLJourney: Quantization, smaller and faster models](https://aimljourney.com/read/w04-quantization)
- [ONNX Runtime: quantize models](https://onnxruntime.ai/docs/performance/model-optimizations/quantization.html)
- [ONNX Runtime: thread management](https://onnxruntime.ai/docs/performance/tune-performance/threading.html)
- [Model card: all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2)
