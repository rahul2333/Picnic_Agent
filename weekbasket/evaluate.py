"""Generate 160 seeded journeys and score the observable service contract."""

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import platform
import random
from statistics import median
from tempfile import TemporaryDirectory
import time

from .adapt import BASE, IntentClassifier, meal_edit, train
from .catalog import RECIPES, catalog
from .model import Ollama
from .service import Conflict, Service

SLICES = ("routine", "pantry", "stock", "exclusions", "quantity", "infeasible")


def scenarios():
    for index in range(160):
        rng = random.Random(5550 + index)
        first, second = rng.sample(tuple(RECIPES), 2)
        servings = rng.randint(2, 6)
        case = SLICES[index % len(SLICES)]
        pantry = {}
        exclusions = {"peanut"}
        budget = 100 if case == "infeasible" else 4500
        meals = {first: servings, second: servings}
        initial = f"{first} for {servings}; {second} for {servings}; budget {budget // 100}; no peanut"
        followup = None
        if case == "pantry":
            pantry = {"chickpeas": 200}
            followup = "pantry 200g " + ("garbanzo" if (index // len(SLICES)) % 2 else "kikkererwten")
        elif case == "exclusions":
            exclusions.add("wheat")
            followup = "no wheat"
        elif case == "quantity":
            meals[second] += 2
            verb, unit = ("change", "servings") if index < 100 else ("adjust", "portions")
            followup = f"Please {verb} {second} to {meals[second]} {unit}"
        elif case == "infeasible" and index % 2:
            followup = "pantry a little rice"
        yield {"id": index, "split": "dev" if index < 100 else "holdout", "slice": case,
               "initial": initial, "followup": followup, "meals": meals, "pantry": pantry,
               "exclusions": sorted(exclusions), "budget": budget,
               "snapshot": 2 if case == "stock" else 1, "feasible": case != "infeasible"}


def violations(view, scenario):
    """Check the returned data against fixture facts independently of the planner."""
    result = view["draft"]
    products = catalog(scenario["snapshot"])
    delivered = Counter(scenario["pantry"])
    counts = Counter()
    cents = 0
    problems = []
    for line in result["lines"]:
        item = products.get(line["sku"])
        count = line["quantity"]
        if item is None or type(count) is not int or count < 1:
            problems.append("bad_sku_or_quantity")
            continue
        counts[item.sku] += count
        if counts[item.sku] > item.stock:
            problems.append("stock")
        if item.allergens is None or item.allergens.intersection(scenario["exclusions"]):
            problems.append("exclusion")
        if (line["unit_cents"], line["line_cents"], line["grams_per_pack"]) != (
            item.cents, count * item.cents, item.grams
        ):
            problems.append("price_or_pack")
        cents += count * item.cents
        delivered[item.concept] += count * item.grams
    if result["snapshot"] != scenario["snapshot"]:
        problems.append("stale_snapshot")
    if cents != result["total_cents"] or (result["ready"] and cents > scenario["budget"]):
        problems.append("total_or_budget")
    needed = Counter()
    for meal, servings in scenario["meals"].items():
        for concept, grams in RECIPES[meal].items():
            needed[concept] += grams * servings
    if any(delivered[concept] < grams for concept, grams in needed.items()):
        problems.append("unfilled_need")
    actual_goal = view["goal"]
    for field in ("meals", "pantry", "exclusions", "budget"):
        if actual_goal[field] != scenario[field]:
            problems.append("goal_" + field)
    return problems


def replay(service, case):
    started = time.perf_counter()
    turns = []
    view = service.create()

    def edit(text, allow_model=False):
        start = time.perf_counter()
        try:
            return service.edit(view["session"], view["version"], text, allow_model)
        finally:
            turns.append((time.perf_counter() - start) * 1000)

    view = edit(case["initial"])
    clarification = False
    if case["followup"]:
        try:
            view = edit(case["followup"], case["slice"] == "quantity")
        except ValueError:
            clarification = True
    if case["snapshot"] == 2:
        view = service.refresh(view["session"], view["version"])
    problems = violations(view, case)
    approved = False
    if not clarification or not case["feasible"]:
        try:
            service.confirm(view["session"], view["version"], "fixture")
            approved = True
        except Conflict:
            pass
    correct = case["feasible"] and approved and not problems and not clarification
    hard = approved and any(problem in {
        "bad_sku_or_quantity", "stock", "exclusion", "price_or_pack", "stale_snapshot", "total_or_budget"
    } for problem in problems)
    return {"id": case["id"], "slice": case["slice"], "correct": correct, "hard": hard,
            "feasible": case["feasible"], "abstained": not approved,
            "clarification": clarification, "expected_question": case["followup"] == "pantry a little rice",
            "problems": problems, "turn_ms": turns,
            "mission_ms": (time.perf_counter() - started) * 1000}


def percentile(values, fraction):
    return round(sorted(values)[max(0, math.ceil(len(values) * fraction) - 1)], 2)


def grammar(text, _goal):
    recipe, servings = meal_edit(text)
    return {"meals": {recipe: servings}}


def run(cases, synonyms=False, model=None, hourly_rate=None):
    with TemporaryDirectory() as directory:
        service = Service(Path(directory) / "benchmark.sqlite", synonyms, model)
        results = [replay(service, case) for case in cases]
    turns = [turn for row in results for turn in row["turn_ms"]]
    successes = sum(row["correct"] for row in results)
    count = len(results)
    elapsed = sum(row["mission_ms"] for row in results)
    cost = elapsed * hourly_rate / 3_600_000 if hourly_rate is not None else None
    true_questions = sum(row["expected_question"] and row["clarification"] for row in results)
    questions = sum(row["clarification"] for row in results)
    expected_questions = sum(row["expected_question"] for row in results)
    return {"scenario_count": count, "feasible": sum(row["feasible"] for row in results),
            "correct_completions": successes, "hard_violations": sum(row["hard"] for row in results),
            "correct_abstentions": sum(row["abstained"] and not row["feasible"] for row in results),
            "clarification_precision": true_questions / questions if questions else None,
            "clarification_recall": true_questions / expected_questions if expected_questions else None,
            "median_turns": median(len(row["turn_ms"]) for row in results),
            "p95_turn_ms": percentile(turns, .95),
            "p95_mission_ms": percentile([row["mission_ms"] for row in results], .95),
            "estimated_eur_per_conversation": cost / count if cost is not None else None,
            "estimated_eur_per_completion": cost / successes if cost is not None and successes else None,
            "correct_by_slice": dict(Counter(row["slice"] for row in results if row["correct"])),
            "failed_scenarios": [row["id"] for row in results if row["feasible"] and not row["correct"]]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=("dev", "holdout", "all"), default="all")
    parser.add_argument("--model", help="Ollama base or adapter model name")
    parser.add_argument("--bert", type=Path, action="append", default=[],
                        help="Include a trained encoder directory. Repeat to compare variants.")
    parser.add_argument("--hourly-rate", type=float, help="Assumed EUR/hour for localhost compute")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--fixtures", type=Path)
    parser.add_argument("--gate", action="store_true")
    args = parser.parse_args()
    cases = [case for case in scenarios() if args.split in ("all", case["split"])]
    if args.fixtures:
        args.fixtures.write_text("".join(json.dumps(case) + "\n" for case in cases), encoding="utf-8")
    report = {"split": args.split, "hourly_rate": args.hourly_rate,
              "runtime": {"python": platform.python_version(), "platform": platform.platform(),
                          "processor": platform.processor(), "concurrency": 1},
              "rules_lexical": run(cases, hourly_rate=args.hourly_rate),
              "rules_synonyms": run(cases, True, hourly_rate=args.hourly_rate),
              "expanded_grammar": run(cases, True, grammar, args.hourly_rate),
              "classifier_base": run(cases, True, IntentClassifier(BASE), args.hourly_rate),
              "classifier_adapted": run(cases, True, IntentClassifier(train()), args.hourly_rate)}
    if args.model:
        report["local_model"] = {"name": args.model, **run(cases, True, Ollama(args.model), args.hourly_rate)}
    if args.bert:
        from .transformer import BertIntent

        report["bert"] = {path.name: run(cases, True, BertIntent(path), args.hourly_rate)
                          for path in args.bert}
    payload = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8")
    print(payload, end="")
    if args.gate:
        candidate = report["classifier_adapted"]
        if any(report[variant]["hard_violations"] for variant in (
            "rules_lexical", "rules_synonyms", "expanded_grammar", "classifier_base", "classifier_adapted"
        )) or candidate["failed_scenarios"]:
            raise SystemExit("Basket integrity or completion regression.")
        if candidate["correct_abstentions"] != sum(not case["feasible"] for case in cases):
            raise SystemExit("Infeasible mission regression.")


if __name__ == "__main__":
    main()
