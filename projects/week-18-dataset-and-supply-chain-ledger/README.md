# Week 18: Prove what your model release is made of

**Level:** intermediate · **Time:** 5 to 8 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

A company routes support tickets with a small model. On one Monday, four messages arrive. The February export was faulty. A customer wants their data deleted. A library has a security flaw. And an auditor asks whether the file in production is really the one the team built.

Each message asks the same question in a different form: what is this release made of, and what else contains the same part? The team searches through chat history and finds a file called `tickets_final_v2_new.csv`.

You'll build the ledger that answers all four, and a release check that uses it.

The tickets, libraries and advisories are invented, and the hashes listed for libraries are made up. The datasets, the little model, the digests and the archives are real: the project computes them when you run it.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Lineage | Record how each file was made, and make it again | `ledger.py` |
| Typed rows | Reject rows that break the rules of the dataset | `data.py` |
| Synthetic data | Check share, copies and contact details | `data.py` |
| Bill of materials | Describe code, model and data in one graph | `bom.py` |
| Advisories | Find a flawed library, even an indirect one | `bom.py` |
| Provenance | Sign and verify a statement about a build | `attest.py` |
| Governance | Connect each risk to an owner and a check | `release.py` |

Read `ledger.py` first, since everything else rests on it. Then `data.py`, `bom.py`, `attest.py` and `release.py`.

## Architecture

```mermaid
flowchart LR
  raw[Raw exports] --> step[Build step<br>redact, dedupe, split]
  synthetic[Synthetic batch] --> step
  step --> dataset[tickets@2] --> model[router-model@2]
  dataset -.-> ledger[(Ledger<br>content by digest<br>record per version)]
  model -.-> ledger
  ledger --> bom[Bill of materials]
  lock[Lock file<br>libraries] --> bom
  bom --> archive[Archive]
  archive --> statement[Signed statement<br>file and ingredients]
  bom --> checks{Six release checks}
  advisories[Advisories<br>and waivers] --> checks
  statement --> checks
  checks --> register[Threat register]
```

A **digest** is a fingerprint of content (here SHA-256). Two files with the same digest have the same bytes, for every practical purpose. The ledger stores files under their digest, and one record for each version that lists the inputs, the parameters and the code used.

## Design decisions and trade-offs

**Recording is part of running.** `derive` runs a step and writes the record in one call. If people had to write records themselves, the important one would be missing.

**One way to write a dataset.** Rows are sorted, keys are sorted and there's no timestamp inside. That's why a rebuild can be compared byte for byte. The cost is discipline: any random choice needs a recorded seed.

**The split depends on the row's ID.** A shuffled split can move a test row into training when data is added, and the score then improves for the wrong reason. A hash of the ID keeps every row in its place.

**Verification means comparing with expectations.** A valid signature only says that someone with the key wrote the statement. The verifier also asks whether it's about this file, from our builder and with these ingredients.

**Findings can be waived, with an end date.** Some flaws don't affect you. A waiver names a reason and an owner, and expires. Without that, people switch the scanner off.

**Not a full standard.** The bill of materials uses a subset of CycloneDX 1.6: types, versions, hashes, licences and dependencies. Model cards, services and signatures are left out, and the output isn't validated against the official schema.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-18-dataset-and-supply-chain-ledger
```

## Run it

```bash
uv run python -m w18_supply_chain demo
```

The full output is in [expected/demo.txt](expected/demo.txt). The first release is blocked:

```text
  NO  bom-complete
        tablefmt@1.4.0 has no licence
  NO  advisories
        EX-2026-014 in yamlette@2.9.1, fixed in 2.10.0 (ticket-router > webkit-mini > yamlette)
```

Nobody on the team chose `yamlette`. It came in through `webkit-mini`, and the chain tells you whom to ask. The second release updates it and passes.

The model itself is tiny. It gets 3 of 4 test tickets right, and four rows are far too few to say anything about quality. It's here so that there's something real to trace.

Then try the parts one by one. The first two commands exit with 1:

```bash
uv run python -m w18_supply_chain release --lock lock-1
uv run python -m w18_supply_chain release --today 2026-07-01
uv run python -m w18_supply_chain trace raw-january@1
uv run python -m w18_supply_chain bom
uv run python -m w18_supply_chain threats
```

The second one shows that a release can fail although nobody changed anything: a waiver ran out.

## Your tasks

### 1. Honour a deletion request

The customer behind `ticket-012` wants their data deleted. Build `tickets@3` and `router-model@3` in `fill_ledger` without that row. Use `trace` to list every version that still contains it.

**Done when:** a test proves that the row isn't in version 3, you have the list of older files that hold it, and you've written down which of them you'd have to destroy and what you'd lose.

### 2. Break reproducibility and find the cause

Predict which check notices each change: a timestamp added to every row, `sorted` removed from the end of `build_dataset`, and the split chosen with `random.random()`. Make them one at a time and run `release`. Undo each one.

**Done when:** you have a table with prediction and result, and you can explain why one of the three may go unnoticed.

### 3. Tune the copy check

`similarity` compares pairs of words, with a limit of 0.6. Write ten synthetic rows: five reworded copies of recorded tickets and five new ones. Measure how many the policy catches and how many it refuses wrongly, for limits from 0.3 to 0.8.

**Done when:** you've chosen a limit from your numbers, and a test holds one copy that the check misses.

### 4. Add a component type

Your release also uses a prompt template and a tool. Add both to the bill of materials, with digests, so that `path_to` finds them.

**Done when:** changing one character in the prompt changes the archive's digest, and a test shows it.

### 5. Extend the threat register

Add two risks that you know from your own work to `fixtures/threats.json`. At least one must name a new check in `run_checks`.

**Done when:** you've seen your check fail once on purpose, and the register showed `OPEN` for it.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| Somebody edits a stored file | Change a file under `blobs` in a test | Every read checks the digest |
| The same version gets new content | Import other bytes as `raw-january@1` | The ledger refuses |
| Version 2.10 is read as older than 2.9 | Compare them as text | Numeric comparison, and an error for anything else |
| A proper signature on the wrong thing | "trained on the old dataset" in the demo | The ingredients are compared with the expected ones |
| A forgotten waiver | `release --today 2026-07-01` | The end date |
| The source data was wrong from the start | Swap two labels in a raw file and rebuild | Nothing. A digest proves that data is unchanged, not that it's true |
| Someone steals the signing key | Sign your own statement with it | Nothing here. See below |

The signature uses HMAC, where the same key signs and verifies. Everyone who can check a statement could forge one. Real systems use **asymmetric** signatures: a private key signs, and a public key, which anyone may have, verifies. Sigstore goes further and ties a short-lived key to the identity of the build job.

Building twice on one machine also proves little about a compromised machine. For that, compare builds from two independent ones.

## Verify your work

```bash
uv run pytest tests
```

Then, from the repository root, `uv run python tools/validate.py week-18` runs the tests, every command above and the comparison with the saved output. If you changed the demo on purpose, add `--update` and review the difference.

## Stretch challenges

- Validate the output of `bom` with the official CycloneDX schema and fix what's missing.
- Import the libraries from a real `uv.lock` and compare the hashes with the files on your disk.
- Store lineage as OpenLineage events and compare what each format can express.
- Compress the archive with gzip and find out under which conditions two machines still agree.

## Optional integrations

[Sigstore](https://docs.sigstore.dev/) can sign the archive for real with the `cosign` tool. It's free. Keyless signing writes your email address and the digest to a public log that can't be edited later, so use a test identity or your own key pair for practice. A real advisory scan needs network access and sends the names and versions of your packages to a service.

## References

- [CycloneDX specification overview](https://cyclonedx.org/specification/overview/)
- [SLSA provenance v1.0](https://slsa.dev/spec/v1.0/provenance) and [in-toto attestations](https://github.com/in-toto/attestation)
- [NIST AI Risk Management Framework](https://www.nist.gov/itl/ai-risk-management-framework)
- [Reproducible Builds documentation](https://reproducible-builds.org/docs/)
- [Python `tarfile`](https://docs.python.org/3/library/tarfile.html)
- AIMLJourney: [dataset and version lineage](https://aimljourney.com/read/w18-dataset-lineage) and [inventorying models, datasets and dependencies](https://aimljourney.com/read/w18-ai-bill-of-materials)
