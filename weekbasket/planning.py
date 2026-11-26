"""Pure draft construction and review against authoritative snapshots."""

from dataclasses import dataclass, field
import re

from .catalog import ITEMS, RECIPES, catalog

CONCEPTS = {concept for concept, _, _ in ITEMS}
ALIASES = {alias: concept for concept, alias, _ in ITEMS}
EXCLUSIONS = {"peanut", "wheat", "milk", "soy"}
SYNONYMS = {"garbanzo": "chickpeas", "spuds": "potato", "bell pepper": "pepper"}


@dataclass
class Goal:
    meals: dict[str, int] = field(default_factory=dict)
    pantry: dict[str, int] = field(default_factory=dict)
    exclusions: set[str] = field(default_factory=set)
    budget: int | None = None
    locks: dict[str, str] = field(default_factory=dict)


def normalize(text, hybrid=False):
    phrase = text.strip().casefold()
    return ALIASES.get(phrase, SYNONYMS.get(phrase, phrase) if hybrid else phrase)


def retrieve(query, products, hybrid=False):
    """Exact SKU and aliases first; optional controlled semantic expansion."""
    query = query.strip().casefold()
    if query in products:
        return [products[query]]
    concept = normalize(query, hybrid)
    return [product for product in products.values() if product.concept == concept]


def eligible(product, exclusions):
    return product.stock > 0 and (
        not exclusions or (product.allergens is not None and not (product.allergens & exclusions))
    )


def parse(text, hybrid=False):
    """A supported plain-text command returns one atomic, typed patch."""
    patch = {}
    for clause in text.casefold().split(";"):
        clause = clause.strip()
        match = re.fullmatch(r"(?:add |serve )?([a-z ]+) for (\d+)", clause)
        if match and match[1] in RECIPES:
            patch.setdefault("meals", {})[match[1]] = int(match[2])
        elif clause.startswith("remove ") and clause[7:] in RECIPES:
            patch.setdefault("meals", {})[clause[7:]] = 0
        elif match := re.fullmatch(r"budget (?:€)?(\d{1,4})(?:[.,](\d{1,2}))?", clause):
            patch["budget"] = int(match[1]) * 100 + int((match[2] or "").ljust(2, "0"))
        elif match := re.fullmatch(r"(?:exclude|no) ([a-z]+)", clause):
            patch.setdefault("exclude", []).append(match[1])
        elif match := re.fullmatch(r"pantry (\d{1,5})\s*g ([a-z ]+)", clause):
            patch.setdefault("pantry", {})[normalize(match[2], hybrid)] = int(match[1])
        elif match := re.fullmatch(r"keep ([a-z]+-\d{2})", clause):
            item = catalog().get(match[1])
            if item is None:
                raise ValueError("Unknown product to keep.")
            patch.setdefault("locks", {})[item.concept] = item.sku
        elif match := re.fullmatch(r"unlock ([a-z ]+)", clause):
            patch.setdefault("locks", {})[normalize(match[1], hybrid)] = None
        else:
            raise ValueError("Use a meal, budget, pantry, exclusion, or keep/unlock command.")
    return patch


def apply_patch(goal, patch):
    if not isinstance(patch, dict) or not patch or patch.keys() - {"meals", "pantry", "budget", "exclude", "locks"}:
        raise ValueError("Unsupported change.")
    meals, pantry = patch.get("meals", {}), patch.get("pantry", {})
    exclusions, budget = patch.get("exclude", []), patch.get("budget", goal.budget)
    for entries, allowed, maximum in ((meals, RECIPES, 12), (pantry, CONCEPTS, 10000)):
        if not isinstance(entries, dict) or any(
            key not in allowed or type(value) is not int or not 0 <= value <= maximum
            for key, value in entries.items()
        ):
            raise ValueError("Unknown item or unsupported quantity.")
    if not isinstance(exclusions, list) or any(
        not isinstance(item, str) or item not in EXCLUSIONS for item in exclusions
    ):
        raise ValueError("Unknown exclusion. Please specify peanut, soy, milk, or wheat.")
    if budget is not None and (type(budget) is not int or not 1 <= budget <= 999999):
        raise ValueError("Enter a positive budget in euro.")
    lock_changes = patch.get("locks", {})
    if not isinstance(lock_changes, dict):
        raise ValueError("Invalid product lock.")
    locks = goal.locks.copy()
    products = catalog() if lock_changes else {}
    for concept, sku in lock_changes.items():
        if concept not in CONCEPTS:
            raise ValueError("Unknown ingredient to unlock.")
        if sku is None:
            locks.pop(concept, None)
        elif isinstance(sku, str) and sku in products and products[sku].concept == concept:
            locks[concept] = sku
        else:
            raise ValueError("Locked product must match the ingredient.")
    updated = {key: value for key, value in (goal.meals | meals).items() if value}
    if len(updated) > 3:
        raise ValueError("Choose up to three meals.")
    return Goal(updated, goal.pantry | pantry, goal.exclusions | set(exclusions), budget, locks)


def needs(goal):
    required = {}
    for recipe, servings in goal.meals.items():
        for ingredient, grams in RECIPES[recipe].items():
            required[ingredient] = required.get(ingredient, 0) + grams * servings
    return {item: grams - goal.pantry.get(item, 0) for item, grams in required.items()
            if grams > goal.pantry.get(item, 0)}


def choose_packs(required, candidates):
    """Minimize cents, then surplus grams, then SKU order; respect stock."""
    if not candidates:
        return ()
    ceiling = required + max(product.grams for product in candidates) - 1
    # Pack sizes in this assortment share a common 250g increment.
    best = {0: (0, ())}
    for product in candidates:
        previous = tuple(best.items())
        for grams, (cost, selections) in previous:
            limit = min(product.stock, (ceiling - grams) // product.grams)
            for quantity in range(1, limit + 1):
                amount = grams + quantity * product.grams
                choice = (cost + quantity * product.cents, selections + ((product.sku, quantity),))
                if amount not in best or choice < best[amount]:
                    best[amount] = choice
    options = [(cost, grams, lines) for grams, (cost, lines) in best.items() if grams >= required]
    return min(options)[2] if options else ()


def draft(goal, snapshot):
    products = catalog(snapshot)
    lines, missing = [], []
    for concept, grams in sorted(needs(goal).items()):
        query = goal.locks.get(concept, concept)
        candidates = [p for p in retrieve(query, products) if eligible(p, goal.exclusions)]
        picks = choose_packs(grams, candidates)
        if not picks:
            missing.append(concept)
        for sku, count in picks:
            product = products[sku]
            lines.append({"sku": sku, "quantity": count, "grams_per_pack": product.grams,
                          "unit_cents": product.cents, "line_cents": count * product.cents})
    total = sum(line["line_cents"] for line in lines)
    reason = None
    if not goal.meals:
        reason = "choose_meals"
    elif any(ingredient in goal.locks for ingredient in missing):
        reason = "locked_product_unavailable"
    elif missing:
        reason = "missing_eligible_stock"
    elif goal.budget is None:
        reason = "ask_budget"
    elif total > goal.budget:
        reason = "over_budget"
    return {"lines": lines, "total_cents": total, "missing": missing, "reason": reason,
            "snapshot": snapshot, "ready": reason is None}
