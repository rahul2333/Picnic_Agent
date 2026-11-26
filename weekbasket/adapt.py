"""Train a small intent model on synthetic labeled meal commands."""

from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re

from .catalog import RECIPES

BASE = {
    "set": Counter({"add": 3, "serve": 3, "for": 2}),
    "remove": Counter({"remove": 4, "skip": 2, "drop": 2}),
    "other": Counter({"budget": 4, "exclude": 4, "pantry": 4, "allergic": 4}),
}

TRAINING = {
    "set": ("adjust the portions to #", "revise it to # portions",
            "update to # servings", "please change to # servings",
            "make enough for # people", "set the servings to #",
            "increase to # servings", "reduce the portions to #"),
    "remove": ("cancel that dish", "delete the meal", "skip dinner",
               "take it off the plan", "leave this off"),
    "other": ("do not change yet", "how much is this", "could you explain it",
              "need a cheaper option", "only if safe", "I am allergic"),
}


def tokens(text):
    return re.findall(r"[a-z]+|\d+", text)


def train():
    weights = {label: counts.copy() for label, counts in BASE.items()}
    for label, examples in TRAINING.items():
        for example in examples:
            weights[label].update(tokens(example))
    return weights


def meal_edit(text):
    """Recognize an explicit single-recipe operation without hidden constraints."""
    text = text.casefold().strip().rstrip(".")
    match = re.fullmatch(
        r"(?:please )?(?:change|set|adjust|revise|update|increase|reduce) "
        r"([a-z ]+?) to (\d{1,2}) (?:servings|portions|people)", text
    )
    if not match or match[1] not in RECIPES:
        raise ValueError("Please provide an explicit recipe and serving count.")
    return match[1], int(match[2])


class IntentClassifier:
    """Naive Bayes for action selection; the request still has to pass a grammar."""

    def __init__(self, weights):
        self.weights = weights
        self.vocabulary = set().union(*(counts.keys() for counts in weights.values()))

    def __call__(self, text, _goal):
        text = text.casefold().strip().rstrip(".")
        recipe, servings = meal_edit(text)
        wording = text.replace(recipe, "")
        observed = [token for token in tokens(wording) if token in self.vocabulary]
        if not observed:
            raise ValueError("Unknown meal edit.")
        scores = {
            label: sum(math.log((counts[token] + 1) / (sum(counts.values()) + len(self.vocabulary)))
                       for token in observed)
            for label, counts in self.weights.items()
        }
        if max(scores, key=scores.get) != "set":
            raise ValueError("Confirm the intended meal edit.")
        return {"meals": {recipe: servings}}


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    payload = json.dumps(train(), indent=2, sort_keys=True) + "\n"
    args.output.write_text(payload, encoding="utf-8")
    print(f"{sum(map(len, TRAINING.values()))} labeled phrases; sha256={hashlib.sha256(payload.encode()).hexdigest()}")


if __name__ == "__main__":
    main()
