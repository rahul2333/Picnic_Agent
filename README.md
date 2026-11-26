# Weekbasket

Weekbasket turns a household's meal plan into a priced grocery draft, then keeps
the draft consistent as serving counts, pantry amounts, and stock change.
It's an independent portfolio prototype for Picnic's
[Agentic Shopping brief](https://jobs.picnic.app/en/jobs/J2H59FKR).

## Run the demo

Python 3.11+ is sufficient. The demo and primary evaluation use the standard library.

On Windows, double-click **Start Weekbasket.cmd** from the downloaded or cloned
repository. It starts the local server and opens the working page in your browser.
Keep the terminal window open while using the app. Opening the HTML file directly
shows startup instructions because the page needs the local basket API.

From a terminal in the repository folder:

```sh
python -m weekbasket --open
```

Open [the local demo](http://127.0.0.1:8000). Load the sample week, click **Serve
six**, then **Simulate stock change**. The draft retains the €45 budget and
peanut exclusion while changing rice packs and tomato prices. Expand **Changes
and trace** to inspect the diff, then approve the refreshed draft. Enter
`budget 1` to see approval blocked, or try
`Please adjust chickpea rice to 5 portions` with intent assistance enabled.

Alternatively, run `python -m weekbasket.demo` to reproduce the same workflow in
the terminal, including the stale-approval and ineligible-product checks.
Try `keep rice-02` before the stock change to require an explicit
`unlock rijst` before the planner can recommend a replacement.

## Tests and benchmark

```sh
python -m unittest discover -s tests -v
python -m weekbasket.evaluate --gate --hourly-rate 0.50 --output benchmark.json
python -m weekbasket.evaluate --split holdout --fixtures holdout.jsonl
python -m weekbasket.adapt intent-weights.json
```

The [recorded benchmark](benchmark.json) compares five variants on identical
fixtures. The estimate uses measured localhost wall time at an illustrative
€0.50/hour and includes failed conversations. It does not represent a cloud bill.

| Variant | Correct feasible baskets | Observed hard violations |
|---|---:|---:|
| Lexical rules | 95 / 134 | 0 |
| Controlled synonyms, original grammar | 108 / 134 | 0 |
| Controlled synonyms, expanded grammar | 134 / 134 | 0 |
| Seed intent classifier | 108 / 134 | 0 |
| Trained intent classifier | 134 / 134 | 0 |

The expanded grammar matched the trained classifier on these fixtures. Keep
both for comparison. The current fixture distribution gives no reason to pay
LLM inference cost in the default basket path.

## Optional pretrained-model experiments

On a Python environment with a compatible PyTorch wheel, install the optional
dependencies and reproduce the frozen versus fine-tuned encoder comparison
and the lexical versus dense retrieval ablation.

```sh
python -m pip install -r requirements-ml.txt
python -m weekbasket.transformer
python -m weekbasket.search --output retrieval-benchmark.json
python -m weekbasket.evaluate --split holdout --bert artifacts/bert/frozen_encoder --bert artifacts/bert/fine_tuned_encoder
python -m weekbasket --bert artifacts/bert/fine_tuned_encoder --dense
```

- **Intent.** A [pinned miniature BERT](https://huggingface.co/google/bert_uncased_L-2_H-128_A-2/tree/30b0a37ccaaa32f332884b96992754e246e48c5f)
  scored **33/48 with a frozen encoder** and **42/48 after fine-tuning** on
  synthetic wording and recipe families held out from training. False positive
  classifications fell from 15 to 6. Those are raw intent scores. The live
  draft path separately requires an explicit recipe and serving count.
  See the [intent report](transformer-benchmark.json) and [journey replay](holdout-benchmark.json).
- **Discovery.** The [retrieval report](retrieval-benchmark.json) records 6/15
  correct top results with aliases alone, 15/15 with keyword search, and 15/15
  with lexical/dense rank fusion on this small curated set. Keyword search
  stays the default because the extra inference bought no measured improvement.
  Discovery is read-only and uses the same eligibility metadata as planning.

An optional local open-weight-model path uses Ollama. Use a model already
installed on your machine:

```sh
ollama pull qwen2.5:0.5b
python -m weekbasket --model qwen2.5:0.5b
python -m weekbasket.evaluate --split holdout --model qwen2.5:0.5b
```

The optional Qwen path uses prompting. The fine-tuning comparison uses the
smaller BERT intent encoder. Both retain the same explicit-operation boundary.
The standard-library demo uses the Naive Bayes classifier trained on 19
synthetic phrases for assisted wording.

On the [60-journey holdout](holdout-benchmark.json), both BERT variants
completed **50/50** feasible baskets. Prompted Qwen completed **48/50**, with
**351.06 ms** p95 per edit on the recorded machine. Raw classification gains
from fine-tuning did not carry through to the already constrained basket flow.

## Architecture

```mermaid
flowchart LR
    U["Shopper or replay"] --> A["Local HTTP API"]
    A --> I["Typed intent patch"]
    I --> S["Versioned session"]
    S --> P["Pack selection and constraints"]
    C["Recipe and assortment snapshots"] --> P
    P --> D["Draft diff"]
    D --> R["Review and approve"]
    R --> V["Transactional revalidation"]
    V --> S
```

- **Intent** changes meal servings, pantry grams, budget and explicit exclusions.
- **Catalog** supplies pack size, integer-cent price, stock, and fixture labels.
  Exact IDs and Dutch aliases resolve deterministically. Controlled synonym
  expansion is optional. The solver respects stock and minimizes total cents
  across eligible packs before checking the budget.
- **Commit** uses a version comparison and idempotency key. After the simulated
  inventory event, stale approvals return HTTP 409. The event is session-local
  and no external inventory or cart receives writes.
- **Telemetry** logs trace identifiers, reason codes, snapshot version, intent
  source and edit duration. Request text is omitted from routine logs.
- **Gate** uses a checker independent of the draft builder and requires every
  feasible fixture to complete with zero observed hard violations. The fault
  suite separately exercises races, stale approvals and timeouts.

## Fixture boundaries

The generator builds 300 fictional SKUs, eight original recipe quantity
fixtures, and 160 seeded journeys in six slices. The first 100 are development
fixtures and the final 60 use a distinct portion-correction wording. Other
families are shared across the split. The benchmark has no real customer
signal. It does not test unrestricted recipe generation, real dietary safety,
customer acceptance or fulfilment. Exclusion labels apply to products the
assistant proposes for purchase. It cannot validate food already in a pantry.
The UI is a local demo with no authentication and should stay on loopback.

See the [Picnic proposal and design decisions](docs/design.md).
