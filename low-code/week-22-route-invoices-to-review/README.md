# Decide which invoices need a person

**Week 22: Structured-data agents and multimodal capabilities**

## The problem

An accounts team types invoices into a system. Some arrive as digital PDFs, some as scans, and some as scans with a broken text layer from an old scanner. The first automatic version read everything as images and trusted the confidence score. It paid one invoice for 166 instead of 216, with 94% confidence.

A good result reads each invoice from the cheapest source that works, and sends a person only the ones that look wrong, together with the reason.

## What you will learn

- Find a value by where it stands on the page, not by its order in the text.
- Prefer the text layer, and know when not to trust it.
- Use arithmetic as a check that doesn't depend on the reader.
- Set a review rule and count what it lets through.

## Architecture

```mermaid
flowchart LR
  W[Words with<br/>positions] --> X[SQL: value right of<br/>or below its label]
  X --> R{Text layer<br/>adds up?}
  R -- yes --> A[Accept]
  R -- no text --> I[Use the image]
  R -- text is wrong --> B[Use the image too]
  I & B --> C{Adds up, known VAT<br/>rate, readable?}
  C -- yes --> A
  C -- no --> P[Person,<br/>with the reason]
```

| Choice | Alternative | When the alternative is better |
| --- | --- | --- |
| Try the text layer first | Always read the image | Text layers in your documents are usually broken. |
| Net + VAT = total | A confidence score alone | The document has no numbers that depend on each other. |
| Check the VAT rate as well | Only check the sum | Never here. Two reading mistakes can cancel out, as I14 shows. |
| Rules by position | A vision model that returns fields | Layouts vary too much to describe. Keep the arithmetic check anyway. |

## Tools and versions

| Tool | Version | Licence | Used for |
| --- | --- | --- | --- |
| [n8n](https://docs.n8n.io/) | 3.7.6 | Sustainable Use License: source-available, free for internal use, not open source | The routing flow |
| [DuckDB](https://duckdb.org/docs/stable/) | 2.0.1 | MIT | Extraction by position, grading and checks |

## Set up

You need Docker with Compose v2 and about 2 GB of free memory. From the repository root:

```sh
sh low-code/lab.sh setup week-22-r             # shows what would be downloaded
sh low-code/lab.sh setup week-22-r --download  # downloads it, at most 340 MB
```

Images you already have from another lab are not downloaded again.

## Run it

```sh
sh low-code/lab.sh check week-22-r
```

DuckDB finds the values, n8n chooses the route and the decision, and DuckDB grades the result against values typed in by a person. From `expected/routes.csv`:

| route | invoices | accepted | to a person | accepted with a mistake |
| --- | --- | --- | --- | --- |
| image | 9 | 5 | 4 | 1 |
| text | 6 | 6 | 0 | 0 |
| text and image | 3 | 2 | 1 | 0 |

Read these rows in `expected/invoices.csv`:

- **I13.** One misread digit breaks the sum.
- **I14.** Two misread digits keep the sum intact (130 + 36 = 166). Only the VAT rate gives it away.
- **I17.** Accepted, and wrong. The invoice number was misread, and nothing on the page depends on it.
- **I18.** Read correctly from both sources. The supplier made the mistake.

Then open the flow and follow the data through it:

```sh
sh low-code/lab.sh open week-22-r
```

Go to <http://localhost:5678>, create the local owner account with a made-up email, and open **Week 22: which invoices need eyes**. The flow reads `out/candidates.csv`, which only exists after the extraction step, so use `run` to execute it and the editor to change the rules.

To keep an edited workflow, use **Download** in the n8n menu and save it over the file in `workflow/`. Then run `sh low-code/lab.sh run week-22-r`.

| File | What it is |
| --- | --- |
| `fixtures/words.csv` | Words with position and confidence, for 18 invoices |
| `fixtures/truth.csv` | Values typed in by a person |
| `sql/extract.sql` | Finds values by position |
| `workflow/invoice-routing.json` | The n8n workflow, ready to import |
| `sql/report.sql` | Grading and checks |
| `expected/` | The results you should get |

## Experiments

Edit the files in `low-code/week-22-route-invoices-to-review/`, then use `sh low-code/lab.sh run week-22-r` to see the new results. `git checkout low-code/week-22-route-invoices-to-review` puts the originals back.

### 1. Trust the confidence score

In the two nodes that read the image, change the confidence limit from 0.9 to 0.96. Then try 0.5.

**Done when:** you can say which correct invoices each setting sends to a person, and why no limit catches I17, which has a confidence of 0.97.

### 2. Catch the wrong number with money

Add a rule that sends every image invoice above 300 to a person: in the same two nodes, add `Number($json.image_total) > 300 ? 'large amount' : '',` to the list of reasons.

**Done when:** I17 goes to a person, and so does one correct invoice. The share that needs no person falls below the limit in the sixth check. Decide whether the trade is worth it.

### 3. Make the layout rule too strict

In `sql/extract.sql`, values count as "on the same line" when they are at most 8 units apart. Change 8 to 0.

**Done when:** you can show which invoices lost a value, what decision they got, and why the lab failed safely instead of accepting wrong values.

### 4. Put a price on review

Assume reading an image costs $0.01, a person's check costs $0.80 and one wrong payment costs $40 to repair. Use `routes.csv` to compare three policies: check everything, check nothing, and this lab.

**Done when:** you have a cost per 1,000 invoices for each policy, and you can name the assumption that would change your choice.

## Failure modes

Each fault replaces prepared files. The lab passes only if exactly the checks that should catch the fault fail.

```sh
sh low-code/lab.sh break week-22-r vat-rate-not-checked
sh low-code/lab.sh break week-22-r label-matches-part-of-a-word
```

| Fault | What happens | What catches it |
| --- | --- | --- |
| `vat-rate-not-checked` | The flow checks only the sum. | The accepted invoice with a wrong total, I14. |
| `label-matches-part-of-a-word` | "Subtotal" is treated as "Total". On I06 the wrong amount is picked. | The digital invoice that leaves the text route and lands with a person. The arithmetic check stops it from being accepted with the wrong total. |

## Verify your work

- `sh low-code/lab.sh check week-22-r` ends with "all checks passed".
- You can point to the position of any value in `out/found.csv`.
- For every invoice sent to a person, the reason tells that person where to look.
- You can name one mistake these rules can't find, and a source outside the page that could, such as the purchase order.

## What is real and what is simulated

**Real:** the position rules, the routing, the arithmetic checks and the grading.

**Simulated:** the reading of the pages. The words, positions, confidence scores and misread digits were written by hand. The lab contains no OCR engine or vision model, so it says nothing about how often a real one is wrong.

Eighteen invoices with chosen mistakes show what each rule can catch. They don't tell you how common those mistakes are in your own documents. The position rules cover two simple layouts.

## Cost, data and cleanup

The lab runs on your machine and needs no account or key. It costs disk space and electricity. All data is made up, and the containers have no internet access.

```sh
sh low-code/lab.sh stop week-22-r
```

This removes the containers, networks and scratch files. The images stay until you delete them with `docker image rm`.

### Optional: real pages

This route was not run when the project was tested. An OCR engine such as [Tesseract](https://tesseract-ocr.github.io/) can write a table with words, positions and confidence values. Convert it to the columns of `fixtures/words.csv`, and the rest of the lab works unchanged. Use made-up invoices, because real ones contain bank details and names.

## References

- [DuckDB: window functions](https://duckdb.org/docs/stable/sql/functions/window_functions)
- [Tesseract documentation](https://tesseract-ocr.github.io/)
- [n8n: Switch node](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-base.switch/)
