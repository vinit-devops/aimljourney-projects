# Defend a release with signed evidence

**Week 39: Principal engineer capstone defense**

## The problem

A repair company wants to put the small message sorter from week 4 on its shop tablets. The meeting starts with a slide that says "all tests passed". Nobody can say which file was tested, or who tested it. One setting was changed yesterday. And the test report says, on page six, that the model misses some dangers.

A good result is a verdict that follows from evidence: about this exact file, from people who didn't build it, with every open risk named and owned.

## What you will learn

- Tie a test result to the exact file it is about.
- Keep the people who build something from approving it.
- Turn a release decision into rules that have their own tests.
- Accept a risk properly: an owner, a limit and an end date.
- Defend a "go, but" in front of people who will push back.

## Architecture

```mermaid
flowchart LR
  F[Release file] --> H{Hash}
  Q[Quality, speed] -- tester signs --> S[(Signed evidence:<br/>result and file hash)]
  C[Security] -- security signs --> S
  B[Rollback] -- operations signs --> S
  H --> S
  S --> V{Cosign: right key,<br/>right file?}
  V --> P{OPA: complete, fresh,<br/>good enough?}
  R[Accepted risks] --> P
  P --> D[Go with conditions,<br/>or no with reasons]
```

The policy reads the results from inside the signed files, never from the folder where people edit them.

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Each owner has a key | One key for the pipeline | A machine makes all the evidence. Then protect the pipeline instead. |
| Rules in a policy with tests | A checklist in a document | You release twice a year, and the same people are always in the room. |
| "Go, with conditions" | Wait until nothing is open | The harm can't be limited or undone. |
| Keys on your computer | Short-lived certificates and a public log | Real releases. The log also shows when something was signed. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [Cosign](https://docs.sigstore.dev/cosign/signing/overview/) | 3.0.5 | Apache-2.0 | Signs evidence and verifies it |
| [Open Policy Agent](https://www.openpolicyagent.org/docs/policy-language) | 1.23.3 | Apache-2.0 | The verdict and its tests |

Node.js runs the checks.

## Set up

You need Docker with Compose v2. From the repository root:

```sh
sh low-code/lab.sh setup week-39             # shows what would be downloaded
sh low-code/lab.sh setup week-39 --download  # downloads it, at most 170 MB
```

## Run it

```sh
sh low-code/lab.sh check week-39
```

You will see warnings about "tlog verification", and five errors. The warnings are explained under "What is real". The errors are the refusals that this lab is about.

1. Read `evidence/quality.json` as a critic. Of 45 messages, the model missed 4 dangers. It gets only 60% of indirect messages right.
2. Read `risks.json`. Somebody accepted the missed dangers, with a limit: a person reads every message on the same day.
3. Open `low-code/.lab/week-39-release-verdict-from-signed-evidence/out/verdict.json` and look for the two verdicts:

| File | Verdict | Why |
| --- | --- | --- |
| `release/sorter.json` | go | Two conditions, one for each accepted risk |
| `release/sorter-edited.json` | no | Nothing is signed for this file |

4. Compare the two release files. One setting differs: unsure messages no longer go to a person. All test results look the same, but none of them is about this file.

| File | What it is |
| --- | --- |
| `release/` | The release, and a copy that somebody edited afterwards |
| `evidence/` | Results from testing, security and operations |
| `risks.json` | Accepted risks |
| `rules.json` | Limits, and who must sign what |
| `policy/verdict.rego`, `verdict_test.rego` | The rules and six tests for them |
| `steps.txt` | Who signs, who verifies, and the verdict |

## Experiments

Change a file, then use `sh low-code/lab.sh run week-39`. `git checkout low-code/week-39-release-verdict-from-signed-evidence` puts the originals back.

### 1. Hide the bad news

Delete `dangers_missed` from `risks.json`.

**Done when:** the verdict is no, with the reason "nobody accepted the missed dangers". Say why the rule asks for an owner instead of simply forbidding missed dangers, and what would happen to honest test reports if it did.

### 2. Raise the bar

Set `least_right_said_indirectly` to 70 in `rules.json`.

**Done when:** the verdict is no. Decide what you would do with a launch date next week: train more, start with fewer shops or change the limit. Write down who may change `rules.json`, and when they may not.

### 3. Ask for something nobody has

Add `"cost": "finance"` to `signed_by` in `rules.json`.

**Done when:** the verdict is no, with the reason "cost: not signed by finance for this file". Then add the evidence, a key and the three steps, and get back to go. A missing result must never look like a good one.

### 4. Hold the defence

Write one page: the verdict, the conditions, the strongest argument against it and what would change your mind. Then let somebody ask you these questions for 20 minutes:

- How many of 100 dangerous messages would reach nobody, and how sure are you?
- What if the person who reads the messages is ill?
- Who can turn it off, and how long does that take?
- The tester's laptop is stolen. What can the thief approve?

**Done when:** each answer points to a file in this lab, or you wrote down "we don't know" with a name and a date. Four dangers were missed in a small test, so the honest answer to the first question has a wide range.

## Failure modes

```sh
sh low-code/lab.sh break week-39 builder-signs-quality
sh low-code/lab.sh break week-39 old-evidence
sh low-code/lab.sh break week-39 risk-without-owner
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `builder-signs-quality` | The builders sign their own test result. The signature is valid, but it isn't the tester's. | The check on who signed, and the verdict |
| `old-evidence` | The quality test is more than two months old | The limit of 30 days, and the verdict |
| `risk-without-owner` | A risk is on the list, but nobody's name is on it | The rule for risks, and the verdict |

## Verify your work

- `sh low-code/lab.sh check week-39` ends with "all checks passed".
- For any number in your defence, you can name the file, the person and the release it belongs to.
- You can say what a signature proves, and that it doesn't prove the result is true.

## What is real and what is simulated

**Real:** the keys, signatures and refusals, the policy with its tests, and the verdict. The quality and speed numbers come from our run of the [week 4 lab](../week-04-shrink-a-real-model/README.md).

**Simulated:** the company, its people, the security review and the rollback trial. `release/sorter.json` stands for the release. A real one would list the hash of every file and image. "Today" is a fixed date in `rules.json`, so that the lab gives the same verdict next year.

The lab makes all four keys on your computer, without passwords, and they disappear with `stop`. In real life each person or pipeline has its own. Signatures here aren't written to a public log, which is what the warnings say. So nobody could prove when something was signed.

## Cost, data and cleanup

Everything runs on your computer without accounts. While it runs, Cosign has no network at all, and nothing is sent to Sigstore.

```sh
sh low-code/lab.sh stop week-39
```

## References

- [Cosign: signing files](https://docs.sigstore.dev/cosign/signing/signing_with_blobs/)
- [Cosign: attestations](https://docs.sigstore.dev/cosign/verifying/attestation/)
- [Open Policy Agent: testing policies](https://www.openpolicyagent.org/docs/policy-testing)
- [in-toto: attestations](https://github.com/in-toto/attestation)
