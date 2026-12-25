# Week 24: Speak to two clouds through one contract

**Level:** advanced · **Time:** 5 to 8 hours · **Needs:** Python 3.12 and uv. No cloud account and no keys

## The problem

A company runs its assistant on Google Cloud. A new customer insists on AWS. Somebody says the change is easy, because "both are just a chat API".

Then the details arrive. One API counts citation offsets in bytes and the other marks whole blocks of text. One returns no answer when a prompt is blocked. The other returns a polite sentence that looks exactly like an answer. One can search a data store, the other cites documents you send along. Code that hides these differences badly works in the demo and fails for the customer with an accent in their product names.

You'll work with two adapters behind one contract, a suite both must pass, and a report of everything the translation loses.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| A neutral contract | Describe generation, citations, safety and embeddings without vendor words | `contracts.py` |
| Translation | Map Gemini `generateContent` and Bedrock Converse in both directions | `vertex.py`, `bedrock.py` |
| Contract testing | Write one suite that every adapter must pass | `suite.py` |
| Capability gaps | Refuse early what a provider can't do | `contracts.py`, both adapters |
| Lossy translation | Report what was dropped, next to the answer | both adapters |

Read `contracts.py`, then `suite.py`, then the adapters side by side.

## Architecture

```mermaid
flowchart LR
  app[Your application] --> port{{CloudModel<br>contracts.py}}
  port --> vertex[vertex.py]
  port --> bedrock[bedrock.py]
  vertex --> wire[wire.py<br>HTTP and error kinds]
  bedrock --> wire
  wire --> mock[recordings.py<br>stand-in servers]
  fixtures[fixtures<br>hand-written payloads] --> mock
  suite[suite.py<br>13 checks] --> port
```

**About the payloads.** They're written by hand from the providers' public documentation. Nobody captured them from a live service, and no request leaves your machine. The stand-in servers check for forgotten and invented top-level fields, then answer from `fixtures/`. Passing here shows the adapters match this project's reading of the documentation. It doesn't show they work against the real services.

## Design decisions and trade-offs

**Refuse instead of imitating.** The Vertex adapter could paste your documents into the prompt when you ask for citations. You'd get an answer with no citations and no warning. It raises `Unsupported` before anything is sent.

**Report losses with the reply.** Each reply lists what the contract had no place for. A reader can decide whether that matters. The alternative is a contract with every vendor's fields, which is no contract at all.

**A blocked answer has no text.** With a guardrail, Bedrock puts the guardrail's configured message where the answer would be. If you save it as an answer, it ends up in your evaluation set. The adapter drops it and says so. Your application chooses its own words.

**"No safety data" is its own state.** `Safety.assessed` is false when the provider reported nothing. Bedrock reports ratings only with a guardrail attached, and treating silence as safe would make the least protected setup look best.

**Offsets count characters.** Gemini's grounding segments count UTF-8 bytes. The recorded sentence contains `é`, so forwarding bytes gives the wrong span. English-only test data would never show it.

**Unknown values become `other`.** Providers add finish reasons over time. The original word stays in `provider_finish`, so you can log it and update the mapping.

**When not to do this.** If you use one provider and have no plan to change, call its SDK directly. An abstraction with one implementation costs work and hides features you pay for.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-24-cloud-ai-contract-adapters
```

## Run it

```bash
uv run python -m w24_cloud_contracts demo
```

The full output is in [expected/demo.txt](expected/demo.txt). It ends with the capability matrix, the loss report and the suite. The matrix shows why "just switch the provider" isn't a plan:

```text
Capability of these adapters       vertex  bedrock
  cite_supplied_documents               -      yes
  cite_managed_search                 yes        -
  embed_for_task                      yes        -
  embed_in_batches                    yes        -
```

It describes these two adapters and not everything the platforms can do. Bedrock, for example, has managed search in a separate service that this project doesn't cover.

Now look at single translations:

```bash
uv run python -m w24_cloud_contracts suite
uv run python -m w24_cloud_contracts translate vertex --scenario grounded
uv run python -m w24_cloud_contracts translate bedrock --scenario blocked_answer
uv run python -m w24_cloud_contracts embed --texts 100 --batch 1 5
```

In the first translation, compare `startIndex` and `endIndex` in the recorded reply with `start` and `end` in the neutral one. The last command counts calls: 100 texts need 20 calls in batches of five and 100 calls one by one. Google's documentation gives one text per request for some embedding models and up to five for others, so check yours before choosing a batch size.

Both adapters pass 13 of 13 checks. That's a requirement and not a score, and the same person wrote the payloads, the adapters and the suite. The useful evidence is in the tests that break an adapter on purpose and watch the suite notice.

## Your tasks

### 1. Break an adapter and predict who notices

Before each change, write down which check will fail. Return byte offsets from `_character` in `vertex.py`. Then remove `guardrail_intervened` from `_FINISH` in `bedrock.py`. Then make `unit_length` return its input unchanged.

**Done when:** you've compared three predictions with three results, and the adapters are back to normal.

### 2. Add a third adapter

Write one for a local model server, or a simple in-memory one, that implements `CloudModel`. Add its payloads to `fixtures/` and its name to `PROVIDERS`.

**Done when:** it passes all 13 checks, and its row in the capability matrix claims nothing it can't do.

### 3. Carry one lost detail across

Pick a line from the loss report, such as the confidence scores of citations. Add an optional field to the contract, fill it where the provider offers it and remove the loss.

**Done when:** one provider fills the field, the other leaves it empty, no existing test needed a change, and the loss report is shorter.

### 4. Price the difference in calls

Run `embed` with 1,000 texts and batches of 1 and 5. Assume a time per call and a number of parallel calls, and estimate how long indexing 200,000 texts takes in each case.

**Done when:** you have a small table with your assumptions beside it, and you know which assumption changes the result most.

### 5. Make the gap a product decision

Write half a page for the customer from the problem section: which features move to AWS unchanged, which change, and which need extra work. Use the matrix and the loss report as evidence.

**Done when:** every statement points to a line in the output or a page in the references.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| Citations point at the wrong words | Task 1, first change | A recorded sentence with an accent |
| A refusal is stored as an answer | `translate bedrock --scenario blocked_answer` | Blocked replies carry no text |
| A blocked prompt crashes the reader | `blocked_prompt` in the demo, no candidates in the reply | It's read as a result with its own reason |
| A new finish reason appears | `new_finish_reason` in the demo | It becomes `other` and keeps the original word |
| A gateway returns HTML | `error_page` in the demo | It becomes a retryable error |
| Fewer vectors than texts | The missing-vectors test | An error, so texts never get their neighbour's vector |
| The real API differs from the documentation | Not visible here | Only a recorded run against a real account |

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-24-cloud` runs the tests, every documented command and the demo comparison.

The suite is ordinary code and not a pytest file. That lets you run it from the command line, from tests or against a real endpoint. The tests then check the suite itself, because a suite that can't fail protects nobody.

## Stretch challenges

- Add tool calls to the contract. The two APIs differ in how a result refers to its call.
- Add streaming, and decide what a blocked answer means when half of it is already on screen.
- Retry errors marked `retryable`, with a limit and growing pauses, in one wrapper that works for every adapter.
- Compare embeddings from both adapters and explain why their vectors can never share an index.

## Optional integrations

There is no live mode here. These adapters were tested only against `httpx.MockTransport`. To try a real service you'd pass in an `httpx.AsyncClient` that has the provider's base URL and authentication: an OAuth access token for Google Cloud, signed requests (Signature Version 4) or a Bedrock API key for AWS. Neither is included. Both services charge per token, some features cost extra, and your prompts and documents go to the provider. Use invented text and set a budget alert first.

Product names and API versions change. Check the pages below before relying on any field name in this project.

## References

- [Gemini on Google Cloud: `generateContent` response](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/reference/rest/v1/GenerateContentResponse) and its [grounding metadata](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/reference/rest/v1/GroundingMetadata), which states that offsets are bytes
- [Google Cloud text embeddings API](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/model-reference/text-embeddings-api)
- [Amazon Bedrock Converse](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_Converse.html) and its [citation location type](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_CitationLocation.html)
- [Amazon Titan text embeddings](https://docs.aws.amazon.com/bedrock/latest/userguide/model-parameters-titan-embed-text.html)
- AIMLJourney: [AI on Google Cloud](https://aimljourney.com/read/w24-hyperscaler-ai-on-google-cloud) and [versioned contracts](https://aimljourney.com/read/w23-openapi-and-versioned-contracts)
