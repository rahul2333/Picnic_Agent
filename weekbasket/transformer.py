"""Optional reproducible pretrained encoder experiment for meal edit intent."""

import argparse
import json
from pathlib import Path
from random import Random
import time

from .adapt import meal_edit
from .catalog import RECIPES

MODEL = "google/bert_uncased_L-2_H-128_A-2"
REVISION = "30b0a37ccaaa32f332884b96992754e246e48c5f"
SEED = 159
TRAIN = {
    1: ("change {meal} to {n} servings", "set {meal} to {n} people",
        "increase {meal} to {n} servings", "please update {meal} to {n} people"),
    0: ("is {meal} enough for {n} people", "do not change {meal} to {n} servings",
        "show {meal} for {n} people", "what does {meal} cost for {n} servings",
        "would {meal} feed {n} people", "do not update {meal} to {n} people"),
}
TEST = {
    1: ("please adjust {meal} to {n} portions", "revise {meal} to {n} portions",
        "reduce {meal} to {n} portions"),
    0: ("please do not adjust {meal} to {n} portions", "describe {meal} for {n} portions",
        "how much is {meal} for {n} portions", "would {meal} work for {n} portions",
        "can you recommend something other than {meal} for {n} portions"),
}


def examples(templates, recipes, people):
    return [(template.format(meal=recipe, n=count), label)
            for label, patterns in templates.items() for template in patterns
            for recipe in recipes for count in people]


def dependencies():
    try:
        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer
    except ImportError as error:
        raise SystemExit("Install the optional packages from requirements-ml.txt.") from error
    return torch, AutoModelForSequenceClassification, AutoTokenizer


class BertIntent:
    def __init__(self, location):
        self.torch, loader, tokenizer = dependencies()
        self.torch.set_num_threads(2)
        self.network = loader.from_pretrained(location).eval()
        self.tokenizer = tokenizer.from_pretrained(location)

    def __call__(self, text, _goal):
        recipe, servings = meal_edit(text)
        features = self.tokenizer(text, return_tensors="pt", truncation=True, max_length=40)
        with self.torch.inference_mode():
            prediction = self.network(**features).logits.argmax(dim=-1).item()
        if prediction != 1:
            raise ValueError("Please confirm the recipe and how many servings to make.")
        return {"meals": {recipe: servings}}


def score(torch, model, tokenizer, rows):
    started = time.perf_counter()
    model.eval()
    predictions = []
    with torch.inference_mode():
        for text, _ in rows:
            inputs = tokenizer(text, return_tensors="pt", truncation=True, max_length=40)
            predictions.append(model(**inputs).logits.argmax(dim=-1).item())
    confusion = {f"actual_{truth}_predicted_{pred}": 0 for truth in (0, 1) for pred in (0, 1)}
    for (_, truth), pred in zip(rows, predictions):
        confusion[f"actual_{truth}_predicted_{pred}"] += 1
    return {"correct": sum(truth == pred for (_, truth), pred in zip(rows, predictions)),
            "examples": len(rows), "confusion": confusion,
            "mean_inference_ms": round((time.perf_counter() - started) * 1000 / len(rows), 3)}


def train_variant(torch, loader, tokenizer, train_rows, test_rows, output, freeze):
    torch.manual_seed(SEED)
    model = loader.from_pretrained(MODEL, revision=REVISION, num_labels=2)
    if freeze:
        model.base_model.requires_grad_(False)
    optimizer = torch.optim.AdamW((p for p in model.parameters() if p.requires_grad), lr=0.001)
    order = list(train_rows)
    rng = Random(SEED)
    started = time.perf_counter()
    model.train()
    for _ in range(12):
        rng.shuffle(order)
        for start in range(0, len(order), 16):
            batch = order[start:start + 16]
            inputs = tokenizer([text for text, _ in batch], padding=True, truncation=True,
                               max_length=40, return_tensors="pt")
            loss = model(**inputs, labels=torch.tensor([label for _, label in batch])).loss
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
    seconds = round(time.perf_counter() - started, 2)
    result = score(torch, model, tokenizer, test_rows)
    model.save_pretrained(output)
    tokenizer.save_pretrained(output)
    return result | {"train_seconds": seconds,
                     "trainable_parameters": sum(p.numel() for p in model.parameters() if p.requires_grad)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=Path, default=Path("artifacts/bert"))
    parser.add_argument("--report", type=Path, default=Path("transformer-benchmark.json"))
    args = parser.parse_args()
    torch, loader, tokenizer = dependencies()
    torch.set_num_threads(2)
    tok = tokenizer.from_pretrained(MODEL, revision=REVISION)
    recipes = tuple(RECIPES)
    train_rows = examples(TRAIN, recipes[:6], (2, 4, 6))
    test_rows = examples(TEST, recipes[6:], (3, 5, 7))
    report = {"model": MODEL, "revision": REVISION, "seed": SEED, "train_examples": len(train_rows)}
    for name, freeze in (("frozen_encoder", True), ("fine_tuned_encoder", False)):
        report[name] = train_variant(torch, loader, tok, train_rows, test_rows, args.artifacts / name, freeze)
    payload = json.dumps(report, indent=2) + "\n"
    args.report.write_text(payload, encoding="utf-8")
    print(payload, end="")


if __name__ == "__main__":
    main()
