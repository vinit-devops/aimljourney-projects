# Prove what a dataset release is made of

**Week 18: AI data provenance, supply chain and governance**

## The problem

A partner calls: one of the files they sent you should never have been shared. Which models learned from it? Which products run those models? The team has a folder of CSV files, some with names like `final2`, and nobody can answer.

A good result answers in one query, and shows that the dataset you release is the one you reviewed.

## What you will learn

- Write a dataset contract that the database enforces, and keep the rows it rejects.
- Build a dataset twice and get the same bytes.
- Sign a manifest of hashes, and see exactly what a signature does and doesn't prove.
- Trace a bad file forward to every model and product.
- Turn policy into a gate that gives reasons.

## Architecture

```mermaid
flowchart LR
  R[4 raw files] --> C{Contract}
  C -- breaks a rule --> X[Rejected rows<br/>with a reason]
  C -- passes --> D[Dataset v1 and v2]
  D --> H[Manifest of hashes] --> S[Signature]
  D --> M[Models] --> P[Products]
  S & M --> G{Release gate}
  K[Package lists] --> G
  R -. recall .-> P
```

DuckDB does all the data work, and a small supplied program makes the hashes and signatures.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Constraints on the table | Let the reader guess types | A first look at an unknown file. Guessing types is not a contract. |
| Sort by id before saving | Compare row counts | Never for proof. Equal counts can hide changed rows. |
| Sign one manifest | Sign every file | A few files that are released separately. |
| Lineage as a table of edges | A lineage service such as Marquez | Many teams and pipelines that report lineage automatically. |

The gate covers a small part of the NIST AI Risk Management Framework. The contract and the synthetic data limit are policy (**Govern**), lineage says what is affected (**Map**), the hash and share checks are evidence (**Measure**), and blocking or recalling is the response (**Manage**). Passing the gate doesn't mean you follow the framework.

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Contract, builds, lineage and gate |
| [Node.js](https://nodejs.org/docs/latest-v22.x/api/) | 22.24.0 | MIT | The supplied signing program |

## Set up

You need Docker with Compose v2 and about 2 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-18-dataset-release-gate             # shows what would be downloaded
sh low-code/lab.sh setup week-18-dataset-release-gate --download  # downloads it, at most 120 MB
```

Images you already have from another lab are not downloaded again.

## Run it

```sh
sh low-code/lab.sh check week-18-dataset-release-gate
```

The lab builds and signs the datasets, builds them again, changes one label to test the signature, and then runs the report. Read `expected/recall.csv` first. It shows the path from the recalled file to each thing it touched:

```text
partner.csv > v2 > sorter-2 > sorter-2-small > mobile-app-7
```

Then read `expected/gate.csv`. `sorter-2-small` is blocked because its package list contains a version with a known flaw. `expected/rejected.csv` has the five rows that broke the contract, one for each rule.

| File | What it is |
| --- | --- |
| `fixtures/raw/` | Four raw files, one with five bad rows |
| `fixtures/recipes.csv` | Which files go into which version |
| `fixtures/lineage.csv` | Which model came from what |
| `fixtures/packages.csv` | A made-up package list for each model |
| `fixtures/settings.json` | The recalled file and the synthetic data limit |
| `sql/build.sql` | The contract and the builds |
| `sql/tamper.sql` | Changes one label after signing |
| `sql/report.sql` | Recall, gate and checks |
| `sign.mjs` | Supplied signing program |
| `expected/` | The results you should get |

## Experiments

Edit the files in `low-code/week-18-dataset-release-gate/`, then use `sh low-code/lab.sh run week-18-dataset-release-gate` to see the new results. `git checkout low-code/week-18-dataset-release-gate` puts the originals back.

### 1. Recall a different file

Before you run anything, use `fixtures/recipes.csv` and `fixtures/lineage.csv` to list what `forum.csv` reached. Then change `recalled_file` in `fixtures/settings.json` and run the lab.

**Done when:** your list matches `out/recall.csv`, which has nine rows, and you can say why the two recall checks now fail although nothing is broken.

### 2. Tighten the synthetic data limit

Synthetic rows are 18.2% of version 2. Set `max_synthetic_share` to 0.15 and run the lab.

**Done when:** you can say which model is newly blocked, and what you would do if the business needs it today: change the limit, rebuild with less synthetic data, or record an exception with an owner and an end date.

### 3. Break the rebuild with a timestamp

In `sql/build.sql`, add `, now() AS built_at` after `e.created` in the query that writes `dataset-v2.csv`. Run the lab.

**Done when:** you can name the checks that fail, explain why a harmless column did it, and say where a build time should be stored instead.

### 4. Attack the signature

The signature check finds an edited label. Now think like an attacker who can write to the `out` folder. Read `sign.mjs` and describe how to change a label so that every check still passes.

**Done when:** you have described the attack (change the data, then sign a new manifest and replace the public key too), and one control that stops it, such as publishing the public key somewhere the attacker cannot write.

## Failure modes

Each fault replaces prepared files. The lab passes only if exactly the checks that should catch the fault fail.

```sh
sh low-code/lab.sh break week-18-dataset-release-gate unsorted-build
sh low-code/lab.sh break week-18-dataset-release-gate rejected-rows-vanish
sh low-code/lab.sh break week-18-dataset-release-gate lineage-stops-early
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `unsorted-build` | The build saves rows in a random order. | The comparison of two builds, and then the manifest and the gate. |
| `rejected-rows-vanish` | A duplicate id is dropped without a record. | The count of accepted and rejected rows against the raw files. |
| `lineage-stops-early` | The recall follows two steps and stops. | The product at the end of the chain, which is missing from the recall. |

## Verify your work

- `sh low-code/lab.sh check week-18-dataset-release-gate` ends with "all checks passed".
- You can follow one recalled row from the raw file to a product.
- You can say what the signature proves (these bytes were signed with this key) and what it does not (that the data is good, or who signed it).
- Every blocked model has a reason that someone could act on.

## What is real and what is simulated

**Real:** the contract, the rejected rows, the rebuild comparison, the SHA-256 hashes, the Ed25519 signatures and the lineage walk.

**Simulated:** the data, the models, the products and the package lists with their known flaws. No model is trained here.

The signing key is created when the lab runs and is stored next to the data, so it identifies nobody. The lineage is only as good as the table behind it: a model that nobody wrote down stays invisible.

## Cost, data and cleanup

The lab runs on your machine and needs no account or key. It costs disk space and electricity. All data is made up, and the containers have no internet access.

```sh
sh low-code/lab.sh stop week-18-dataset-release-gate
```

This removes the containers, networks and scratch files. The images stay until you delete them with `docker image rm`.

### Optional: real package lists and signatures

This route was not run when the project was tested. [Syft](https://github.com/anchore/syft) can list the packages inside a container image, and [Cosign](https://docs.sigstore.dev/cosign/signing/signing_with_blobs/) can sign the manifest. A package list describes software, not training data, so you need both it and the dataset manifest. Cosign's keyless signing writes your identity to a public log. Use a local key pair for practice.

## References

- [SLSA: supply-chain levels for software artifacts](https://slsa.dev/spec/v1.1/)
- [Sigstore: signing blobs with Cosign](https://docs.sigstore.dev/cosign/signing/signing_with_blobs/)
- [NIST AI Risk Management Framework](https://airc.nist.gov/airmf-resources/airmf/)
- [Node.js: crypto signatures](https://nodejs.org/docs/latest-v22.x/api/crypto.html)
