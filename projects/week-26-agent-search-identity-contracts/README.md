# Week 26: Agent search that respects who is asking

**Level:** advanced · **Time:** 6 to 9 hours · **Needs:** Python 3.12 and uv, nothing else

## The problem

A company puts an agent in front of its handbook. The agent has one powerful identity, so it can find everything, including salary bands. A polite sentence in its instructions says not to show them. A driver asks about dismissals and gets the HR checklist.

The fix isn't a better sentence. The agent has to search with the rights of the person asking, and those rights have to come from something the person can't edit. That takes three contracts: the token that says who's calling, the filter that limits the search, and the approval that lets the agent act.

This project builds all three locally, using the claim names of Microsoft Entra ID and the request fields of Azure AI Search. You'll then see which parts you'd keep if you moved to another provider.

## What you will learn

| Topic | What you'll be able to do | Where |
| --- | --- | --- |
| Token claims | Check issuer, audience, tenant, times, scope and role, in a safe order | `tokens.py` |
| On-behalf-of | Trade a user's token for one that the next service accepts | `identity.py` |
| Security filters | Build a filter that user text can't widen | `odata.py` |
| Hybrid search | Send keyword and vector parts in one request and read the reply | `service.py` |
| Tool approval | Tie an approval to exact arguments | `agent.py` |

## Architecture

```mermaid
flowchart LR
  user[user token<br>aud: agent API] --> agent[agent.py<br>check claims]
  agent -->|assertion| idp[identity.py<br>on-behalf-of]
  idp -->|token, aud: search| adapter[AzureStyleSearch<br>filter and request body]
  agent -->|groups from checked token| adapter
  adapter -->|HTTP| service[service.py<br>check token, filter, rank]
  service --> index[(handbook index<br>group_ids on each document)]
  agent --> approval[proposal<br>second person, once]
```

The search service is a real FastAPI application called through httpx, in the same process. The identity provider is a small class. Neither contacts Microsoft.

## Design decisions and trade-offs

**The audience check carries real weight.** A tenant signs tokens for many services with the same keys. A token meant for the search service therefore has a perfectly good signature when somebody sends it to the agent. Only the `aud` claim tells them apart. The test provider uses one key for every audience so that you can see this.

**A scope is not a role.** `scp` lists what a signed-in user let the application do for them. `roles` lists what an administrator assigned to a person or a program. A nightly job has no `scp`, because nobody is signed in. The agent refuses to answer its questions, since there is no person whose rights could apply.

**HS256 for tests, RS256 in production.** Test tokens use one shared secret, so anyone who can check a token could also forge one. Entra signs with RS256: a private key signs, and services check with public keys downloaded from the tenant's JWKS address, a published list of current keys. Use a maintained library for that part. The claim checks in `validate` stay the same.

**Groups come from the token, never from the model.** `ask` has no parameter for groups. If it had one, a persuaded model could fill it in. When a user belongs to more groups than fit, Entra leaves the list out and adds a pointer instead. The code refuses in that case. The real fix is a lookup in Microsoft Graph.

**Build the filter, don't paste it.** Group ids must be GUIDs, quotes are doubled, and each part gets its own parentheses. In OData, `and` binds tighter than `or`. That's why pasted text can end the permission rule and start a new one.

**Exchange the token, and filter as well.** The exchanged token proves to the search service who the agent is acting for. It doesn't hide documents by itself, so the filter still does that. This is the documented security filter pattern. Check the current documentation for built-in document-level access, which may let you drop the hand-made filter.

## Set up

From the repository root:

```bash
uv sync
cd projects/week-26-agent-search-identity-contracts
```

## Run it

```bash
uv run python -m w26_search_identity demo
```

The full output is in [expected/demo.txt](expected/demo.txt). The part to remember:

```text
Category from the user: travel' or category ne 'x
  pasted text   3 hits, 2 not allowed ['hr-1', 'hr-2']
  built filter  0 hits, 0 not allowed
```

The built filter returns nothing, because no document has that strange text as its category. That's the right answer.

Retrieval finds 11 of 12 expected documents. It misses "We are expecting a baby in autumn", since the leave policy shares none of those words. The vectors here only count groups of three letters, so they know spelling and no meaning. I wrote the documents, the questions and the expected answers, so read the score as a check on the plumbing and not as a measure of search quality.

```bash
uv run python -m w26_search_identity ask --user piotr --text "meals on a long route"
uv run python -m w26_search_identity request --user omar --text "release week" --category it
uv run python -m w26_search_identity inject --user piotr --category "it' or category eq 'people"
```

## Your tasks

### 1. Attack the pasted filter

Use `inject` to find three category texts that leak a document through the pasted version, each with a different structure. Then try each on the built version.

**Done when:** you have three texts, the documents each one leaks, and no leak from the built filter.

### 2. Filter before or after

`vectorFilterMode` decides whether the filter runs before or after the nearest vectors are chosen. In the demo, filtering afterwards returns 33 results instead of 36. Predict what happens to `piotr`, who may read very little, and measure results per user for `k` of 1, 3, 5 and 14 in `AzureStyleSearch`.

**Done when:** you have a table of results per user, mode and `k`, and can say at which `k` the two modes agree and why.

### 3. Add a second provider

Write another class that satisfies `SearchPort`, for example one using SQLite with a table of document groups. Change nothing in `Agent`.

**Done when:** the same evaluation runs against both, neither leaks, and you've listed every line that knows about Azure.

### 4. Let approvals expire

An approval given on Monday shouldn't work on Friday. Add a time limit using the provider's clock, and refuse a proposal after it.

**Done when:** tests cover an approval used just before the limit, one just after it, and one whose approver lost the `Share.Approve` role in between. For the last case, write down what you decided and why.

### 5. Handle a user with many groups

`user_groups` refuses when the list is missing. Add a lookup function that `Agent` receives as a parameter and that stands in for Microsoft Graph. Decide what to do if the lookup fails.

**Done when:** a user with 300 groups gets correct results, and a failed lookup returns no documents instead of all of them.

## Failure modes

| What goes wrong | How to see it | What protects you |
| --- | --- | --- |
| A token for another service is accepted | Remove the audience check and run the tests | `aud` is compared with a fixed value |
| The token picks its own algorithm | Send a header with `"alg": "none"` | One allowed algorithm, chosen by the service |
| User text rewrites the permission rule | `inject` | Quoting, GUID checks and parentheses |
| A missing filter is read as "everything" | Give a user no groups | An empty list matches nothing |
| A job answers with a user's rights | Send it a question | App-only tokens have no delegated scope |
| The recipient changes after approval | Edit `arguments` on an approved proposal | The digest is compared again before running |
| Group ids in the index are out of date | Change a document's groups | Nothing here can. Decide who updates them and how fast |

## Verify your work

```bash
uv run pytest tests
```

From the repository root, `uv run python tools/validate.py week-26-agent-search` runs the tests, every command above and the comparison with the saved output. One property test sends hundreds of random category texts, rich in quotes and brackets, and compares the filter's result with the fixture for every document.

## Stretch challenges

- Replace HS256 with RS256 using a maintained library, and rotate the key while old tokens are still valid.
- Return the same outside message for every rejection, and keep the exact reason in an audit log.
- Delete a user's group membership and measure how long their old token keeps working.
- Add a question that tries to talk the agent into using somebody else's groups. Show why it can't.

## Optional integrations

**Azure AI Search.** The body printed by `request` uses documented field names, but I only tested it against the local service. The local path follows Microsoft's guides. The 2024-07-01 reference page writes it as `/indexes('name')/docs/search.post.search`. Check the token scope for search in your own tenant, because I didn't confirm it. For a real index you need a filterable `group_ids` collection field, a vector field with the dimensions of your embedding model, and a role such as Search Index Data Reader for the caller. A paid search service costs money for every hour it exists, even idle. Your documents, questions and group ids go to your Azure tenant, so start with invented ones and delete the service afterwards.

## References

- [Security filters in Azure AI Search](https://learn.microsoft.com/en-us/azure/search/search-security-trimming-for-azure-search)
- [Hybrid queries in Azure AI Search](https://learn.microsoft.com/en-us/azure/search/hybrid-search-how-to-query)
- [Access token claims in Microsoft Entra ID](https://learn.microsoft.com/en-us/entra/identity-platform/access-token-claims-reference)
- [On-behalf-of flow](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-on-behalf-of-flow)
- [RFC 8725: JSON Web Token best current practices](https://www.rfc-editor.org/rfc/rfc8725)
- AIMLJourney: [AI on Azure](https://aimljourney.com/read/w26-hyperscaler-ai-on-azure) and [cross-team AI policy](https://aimljourney.com/read/w26-cross-team-ai-policy)
