# Week 40: Defend an architecture with evidence, not opinions

**Level:** advanced · **Time:** 7 to 10 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

A company has to decide where its support assistant will run. Three teams have three answers: everything from one cloud provider, two contracts behind one interface, or open-weight models on rented servers. Each team has slides, and each deck says "highly available" and "secure".

The review board has seen such slides before. Last time, the second model provider turned out to have a trial quota, and that came out during the outage. This time, a claim counts only if there's evidence behind it.

You'll be on both sides of the table. You bring the claims, run the tests that support them or sink them, and answer the questions your own gaps invite.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Evidence | Say why a claim is unsupported, or honest but not enough | `board.py` |
| Provider-neutral choice | Compare options by what must hold, then by cost | `board.py`, `economics.py` |
| Single sign-on | Name the attack that each check stops | `issuer.py`, `portal.py`, `probes.py` |
| Disaster exercises | Measure recovery time and lost work for the worst minute | `disaster.py` |
| Ownership | Find controls that nobody, or everybody, is responsible for | `board.py` |

Read them in this order: `contracts.py`, `board.py`, `disaster.py`, `economics.py`, `issuer.py`, `portal.py`, `probes.py`.

## Architecture

```mermaid
flowchart LR
  hearing[hearing-N.json<br>options, claims, documents, owners] --> board[board.py<br>judge, decide, ask]
  issuer[issuer.py<br>local sign-in service] <-->|HTTP| portal[portal.py<br>sessions, tools, stop]
  probes[probes.py<br>nine attacks] --> issuer
  probes --> portal
  probes -->|measured| board
  disaster[disaster.py<br>outages on a simulated clock] -->|measured| board
  economics[economics.py<br>low, base, high month] -->|calculated| board
  board --> record[decision record,<br>conditions, questions]
```

The issuer and the portal are real web applications that talk HTTP inside one process. The outages are simulated: one tick is one minute, and the durations come from the hearing file.

## Design decisions and trade-offs

**Two ways to fail.** "Unsupported" means that the evidence doesn't carry the claim: it's missing, too old, about another option, only a statement, or worse than the claim. "Missed" means the claim is honest and the number isn't good enough. The first calls for a test. The second calls for a different design. Mixing them up wastes a month.

**Must-pass controls before cost.** Only options that hold every control are compared by price. A score with weights would let a cheap option make up for losing a day of work. Weights are better when the criteria really are wishes.

**Some gaps may wait, others can't.** A contract that needs renewing can become a condition with a name and a date. An outage that lasts four hours can't. Each control states this in advance, so nobody can bend it for a favourite during the meeting.

**The worst start, not one start.** The exercise runs for all 1,440 minutes of a day and reports the worst. A single run can start right after a backup and lose nothing.

**Neutral doesn't mean identical.** The options are described by properties (regions, routes, quotas, prices) and not by brand. That keeps the comparison fair, but it hides what only one provider can do. Write such features down as claims and give them evidence.

**A home-made issuer, for learning only.** It signs with HS256 and a shared secret, because the standard library can't do public-key signatures. In production, use a tested library and a real identity provider, which normally signs with a private key and publishes the public one.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-40-provider-neutral-architecture-board
```

## Run it

```bash
uv run python -m w40_architecture_board demo
```

The full output is in [expected/demo.txt](expected/demo.txt). In the first hearing, nothing is approved:

```text
  one-provider  region-rpo    claims 15, its own evidence says 1439 minutes
  two-routes    provider-rto  claims 10, its own evidence says 240 minutes
  two-routes    residency     evidence is 408 days old, at most 365 allowed
```

Nightly backups can lose 1,439 minutes of work, one minute short of a day. The second model route switched after six minutes and then carried only 25% of the traffic, so the service wasn't back until the provider was.

Two weeks later, the teams return with measurements. `two-routes` is approved with one condition: a new residency contract, from Ruth, by 17 April. The cheapest option, `one-provider`, loses because it still has a single model provider.

Now look at the parts:

```bash
uv run python -m w40_architecture_board hearing --number 1
uv run python -m w40_architecture_board identity
uv run python -m w40_architecture_board identity --skip nonce
uv run python -m w40_architecture_board drill --option own-hardware --backup-every 30
uv run python -m w40_architecture_board drill --failure provider --second-route 0.5
uv run python -m w40_architecture_board cost --requests 3500000
uv run python -m w40_architecture_board adr
```

The first and third commands exit with code 1, because nothing was approved and because an attack got in.

A few terms from the sign-in. **PKCE** is a riddle: the portal sends a hash at the start and the matching secret at the end, so a stolen code is useless. **State** ties the reply to the browser that started. **Nonce** ties the token to this one sign-in.

## Your tasks

### 1. Predict the drill, then run it

`own-hardware` checks every 2 minutes, switches after 3 failures, needs 2 minutes to switch and 80 to restore. Work out the worst recovery time on paper. Then find the restore time at which it meets the 60-minute limit, by editing a copy of the hearing or calling `worst_drill`.

**Done when:** your paper result matches the tool to the minute, or you can explain the difference, and you know the longest restore that passes.

### 2. Tune the health check

Run `drill --failure provider` with `--failures-to-switch` at 1, 3 and 10, and `--probe-every` at 1 and 5. Then add flapping to `disaster.py`: the provider fails for one minute, every hour. Count how often each setting switches without need.

**Done when:** you have a table with recovery time and needless switches for each setting, a test for flapping, and a recommendation.

### 3. Take a check out of the sign-in

Skip `nonce`, `audience`, `expiry` and `state`, one at a time. Before each run, write down which attack will get in. One of the four lets nothing in. Find out from `forced_login` which other defence does the work, and why you'd still keep the check.

**Done when:** you can name attack and defence for each check, and have added a tenth attack with a test that shows it working when its defence is gone.

### 4. Bring a fourth option

Add an option to a copy of `hearing-2.json`, for example a small open-weight model for easy questions and a hosted one for the rest. Give it a design, prices and a claim for each control. Cite `run:` evidence where the program can measure, and write honest documents for the others.

**Done when:** the board has judged it, you've answered every question about it in two sentences each, and at least one claim was rejected the first time.

### 5. Change the prices until the decision flips

Raise and lower the token prices of `two-routes` and the volumes. Prices are example numbers, so replace them with ones that you looked up, and note the date.

**Done when:** you can state one price or volume at which another passing option would be cheaper, and the decision record names it as a reason to meet again.

### 6. Hold the meeting

Give somebody the output of `adr` and ten minutes to read it. Then they ask, and you answer. If you don't know, say so and name a day.

**Done when:** you have a list of the questions the program didn't think of, and one of them has become a new control or a new rule in `ask`.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| A data sheet is taken for proof | `one-provider`, `region-rto` in hearing 1 | Each control lists which kinds of evidence count |
| The second route exists only on paper | `drill --failure provider --second-route 0.5` | Recovery counts only when 95% of requests work |
| One lucky exercise | Compare `drill --start 0` with the worst start | Every minute of the day is tried |
| The portal accepts a token meant for another app | `identity --skip audience` | The audience check, and an attack that proves it |
| Two people are responsible for the emergency stop | Owners in hearing 1 | Exactly one name, or no approval |
| Rules that block everybody look secure | Make `sign_in` always fail | The probe also needs an honest sign-in to work |

## Verify your work

```bash
uv run pytest tests
```

Then, from the repository root, `uv run python tools/validate.py week-40-provider` runs the tests, all the commands above and the comparison with the saved demo.

What this project leaves out: the drills follow the numbers you type in. They find mistakes in the arithmetic and the logic, such as the quota. They can't find a certificate that has run out or a script that nobody has permission to run. Only an exercise on the real system does that. All three options share one portal, so the login and tool results differ only by the checks an option skips. The documents, prices and people are invented, and the hearing files were written so that each kind of rejection occurs.

## Stretch challenges

- Let two things fail at once: the region, and ten minutes later the provider.
- Add refresh tokens and sign-out, with attacks on both.
- Give prices a range, and report how often the choice changes across it.
- Let conditions expire, and withdraw the approval when nobody has delivered.

## Optional integrations

[Keycloak](https://www.keycloak.org/) is a free, open-source identity provider that runs locally. Point the portal at it to see a real login page. You'll need a JWT library that checks public-key signatures, because `portal.py` knows only HS256. Accounts and tokens stay on your machine. Use invented users.

## References

- [OpenID Connect Core 1.0](https://openid.net/specs/openid-connect-core-1_0.html), section 3.1.3.7 on validating ID tokens
- [RFC 7636: PKCE](https://www.rfc-editor.org/rfc/rfc7636) and [RFC 9700: OAuth security best practice](https://www.rfc-editor.org/rfc/rfc9700)
- [AWS: disaster recovery options](https://docs.aws.amazon.com/whitepapers/latest/disaster-recovery-workloads-on-aws/disaster-recovery-options-in-the-cloud.html), useful with any provider
- [Architectural Decision Records](https://adr.github.io/)
- AIMLJourney: [the architecture review board](https://aimljourney.com/read/w40-architecture-review-board) and [SSO and OAuth for AI platforms](https://aimljourney.com/read/w40-sso-oauth-for-ai-platforms)
