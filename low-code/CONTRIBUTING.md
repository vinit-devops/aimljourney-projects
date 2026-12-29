# Writing a low-code lab

[Week 3](week-03-compare-model-providers/README.md) is the model to copy. `uv run python tools/low_code.py` enforces most of what follows.

## Files

| Path | Purpose |
| --- | --- |
| `project.json` | Title, effort, hosting, outcomes. Each outcome names the check that proves it. |
| `README.md` | The guide, with the headings listed in `tools/low_code.py` in that order. |
| `steps.txt` | How the lab runs, one step per line. It is parsed, never executed as a script. |
| `workflow/*.json` | n8n exports with a fixed 16-character id and a manual trigger. |
| `mock/mock.json` | Mock HTTP services for Mockoon. |
| `policy/`, `db/`, `sql/`, `fixtures/` | OPA rules, Postgres scripts, DuckDB scripts, synthetic data. |
| `stub/server.mjs`, `*.mjs` | Small supplied programs. Learners change settings files, never this code. |
| `expected/` | Results compared byte for byte, including `checks.csv` with columns `check,result`. |
| `breaks/<fault>/` | Files that replace the originals, and `must-fail.txt` with the checks that must then fail. |
| `evidence.json` | Written by `tools/low_code.py --run`. Never edit it. |

## Steps

| Step | What it does |
| --- | --- |
| `up mock opa` | Start services from `compose.yaml` and wait until they are ready |
| `flow <id> ...` | Import all workflows into an empty n8n and run these |
| `sql file.sql [database]` | Run a DuckDB script in `/lab` |
| `psql db/file.sql` | Run a Postgres script |
| `node file.mjs [args]` | Run a supplied program |
| `opa ...`, `git ...`, `dvc ...`, `cosign ...` | Run the pinned CLI in the isolated scratch environment |
| `structurizr validate file.dsl`, `inspect`, `export file.dsl json` or `static` | Validate, inspect or export a workspace into out/ |
| `curl requests.curl`, `redis commands.redis` | Run a prepared request file or Redis commands |
| `promptfoo config.yaml results.json`, `onnx shrink` or `onnx judge` | Evaluate models or use the supplied offline ONNX adapter |
| `caddy file.caddy`, `k6 test.js log.jsonl count` | Reload routing or send 1–100 requests |
| `check checks.json`, `outcome name <step>` | Evaluate assertions or record the exit status in out/outcomes/ |
| `kafka-topic <name> <partitions>` | Create a topic (after `up kafka`) |
| `kafka-send <name> <file>` | Send each `key\|message` line |
| `kafka-read <name> <group> <count> [forget]` | Read as a consumer group; `forget` does not save the position, like a crash |
| `kill <service>` | Stop a service the way a crash would |
| `save out.txt <step>` | Keep what the step prints in `out/out.txt` |
| `fails <step>` | The step must fail |

Services reach each other by name, for example `http://mock:3000`, `http://stub:3000`, `http://opa:8181`, `http://qdrant:6333`, `http://opensearch:9200`. Nothing can reach the internet.

## Rules

1. **A real problem and a real mechanism.** Clicking through screens isn't a lab. The learner must be able to make it fail and explain why.
2. **No Python, and no code to write.** Prepared settings, expressions, YAML and SQL are fine. Set `effort` to what the learner really does. `not_run` lists every route nobody tested.
3. **A local core.** Cloud and cluster routes are extra. State their cost, permissions, region limits and teardown.
4. **Checks that can fail.** At least five checks and two faults. Each fault must fail exactly the checks named in `must-fail.txt`.
5. **Say what is simulated.** Recorded replies, made-up prices and virtual time are not measurements. Keep real timings out of `expected/`.
6. **Safe to share.** No credentials, auth headers, webhook ids, pinned data, instance ids, real addresses or personal data.
7. **Pinned tools.** Use the images in `compose.yaml` before asking for a new one. Name each tool's version and licence, and link official documentation you have opened.
8. **Plain writing.** Short sentences, no filler. Every number in the README comes from `expected/`.

## n8n expressions

- Use one expression per field. Statements and `try` blocks don't work in a Set node.
- `parseJson()` fails on malformed text. Give that node **On error: continue** and test the result in the next node.
- When a flow reads a CSV that n8n wrote, the first column's name starts with an invisible mark. Read that file in DuckDB, or put a throwaway column first.
- Expressions can't read a field called `arguments`. Rename it in the node before.
- To treat a 429 or a timeout as data, set the HTTP node to never error and to continue on error.
