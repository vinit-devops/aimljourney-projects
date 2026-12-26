# AI engineering labs without Python

The same 40-week course as the [Python projects](../README.md), for people who know cloud, DevOps, data or automation and don't write Python. You build with visual flows, prepared settings, YAML and SQL. The hard ideas stay: you still measure, break things and defend a decision.

Each lab has a real problem, files you can import, synthetic data, the results you should get, faults to inject and at least four experiments.

## Start

You need Docker with Compose v2. Run these from the repository root:

```sh
sh low-code/lab.sh list                      # the labs
sh low-code/lab.sh setup week-03             # what it would download, and how big
sh low-code/lab.sh setup week-03 --download  # download it
sh low-code/lab.sh check week-03             # run it and compare with the expected results
sh low-code/lab.sh break week-03             # inject faults and see which checks catch them
sh low-code/lab.sh open week-03              # open the flow in the n8n editor
sh low-code/lab.sh stop week-03              # remove its containers and scratch files
```

Labs share a few images, so later weeks download little or nothing. Only `setup --download` downloads anything.

## How to read the labels

- **You write** says how much you type. *Visual* means nothing. *Configure* means you edit settings, YAML or SQL that already work. Optional code extensions are never needed to finish.
- **Runs on** says what you need. Every lab has a core that runs on your computer. Labs marked AWS or Kubernetes add a route that needs an account, which can cost money, or a cluster.
- `evidence.json` in each lab records what was really run, when, and with which images. Routes nobody ran are listed under `not_run` in `project.json`. If the files change, the evidence stops counting until the lab is run again.

## Labs

<!-- index:start -->

| Week | Lab | Tools | You write | Runs on |
| --- | --- | --- | --- | --- |
| 3 | [Put three model providers behind one contract](week-03-compare-model-providers/README.md)<br>Model APIs, structured outputs and model evaluation | n8n, Mockoon, DuckDB | Configure: edit prepared settings, YAML or SQL | Your computer (Docker) |

<!-- index:end -->

## Safety

Lab containers have no internet access, and the only open port is n8n's editor, on your own machine. Workflows contain no credentials, webhooks or real addresses. n8n is source-available under its Sustainable Use License: free for your own learning and internal use, but not open source.
