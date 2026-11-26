# Weekbasket

Weekbasket turns a household's meal plan into a priced grocery draft, then keeps
the draft consistent as serving counts, pantry amounts, and stock change.
It's an independent portfolio prototype for Picnic's
[Agentic Shopping brief](https://jobs.picnic.app/en/jobs/J2H59FKR).

## Run the demo

Python 3.11+ is sufficient. The demo and primary evaluation use the standard library.

```sh
python -m weekbasket
```

Open [the local demo](http://127.0.0.1:8000). Load the sample week, click **Serve
six**, then **Simulate stock change**. The draft retains the €45 budget and
peanut exclusion while changing rice packs and tomato prices. Expand **Changes
and trace** to inspect the diff, then approve the refreshed draft. Enter
`budget 1` to see approval blocked, or try
`Please adjust chickpea rice to 5 portions` with intent assistance enabled.

Alternatively, run `python -m weekbasket.demo` to reproduce the same workflow in
the terminal, including the stale-approval and ineligible-product checks.

## Tests and benchmark

```sh
python -m unittest discover -s tests -v
python -m weekbasket.evaluate --gate --hourly-rate 0.50 --output benchmark.json
python -m weekbasket.evaluate --split holdout --fixtures holdout.jsonl
python -m weekbasket.adapt intent-weights.json
```

The [recorded benchmark](benchmark.json) compares four variants on identical
fixtures: lexical rules, rules with controlled synonyms, a seed intent
classifier, and the same classifier with synthetic phrase training. The
estimate uses measured localhost wall time at an illustrative €0.50/hour
and includes failed conversations. It does not represent a cloud bill.

An optional local open-weight-model path uses Ollama. Use a model already
installed on your machine:

```sh
python -m weekbasket --model gemma4:latest
python -m weekbasket.evaluate --split holdout --model gemma4:latest
```

The open-weight model is prompted, not LoRA-tuned. Accepted output must match
the recipe and count in the explicit meal command. The measured adaptation
is a small Naive Bayes classifier trained on 19 synthetic phrases. With so few
canonical command forms, a compact deterministic grammar is a plausible
deployment choice and the classifier is an experiment in reject behavior.
Controlled synonyms such as *garbanzo* are the tested retrieval extension.
An embedding index and a same-base LLM fine-tuning comparison remain open.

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
