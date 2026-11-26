"""Read-only product discovery with optional pretrained dense retrieval."""

import argparse
import json
from pathlib import Path
import re
import time

from .catalog import ITEMS, catalog
from .planning import eligible, retrieve

DOCUMENTS = {
    "rice": "rice grains risotto pilaf",
    "pasta": "pasta noodles spaghetti macaroni",
    "tomato": "tomato tomatoes passata red fruit",
    "chickpeas": "chickpeas beans pulse hummus falafel",
    "lentils": "lentils legumes dal pulse soup",
    "carrot": "carrot crunchy orange root vegetable",
    "onion": "onions onion bulb vegetable",
    "pepper": "pepper capsicum sweet bell vegetable",
    "tofu": "tofu bean curd plant protein soy",
    "spinach": "spinach dark leafy greens salad",
    "potato": "potatoes potato baked fries starchy tuber",
    "peas": "peas sweet garden green legumes",
    "oats": "oats rolled oatmeal porridge breakfast",
    "apple": "apple apples fruit orchard crisp",
    "yogurt": "yogurt fermented dairy yoghurt",
}

QUERIES = (
    ("rice-02", "rice"), ("rijst", "rice"), ("wortel", "carrot"),
    ("spinazie", "spinach"), ("havermout", "oats"), ("apple", "apple"),
    ("spaghetti", "pasta"), ("hummus ingredient", "chickpeas"),
    ("rolled porridge grain", "oats"), ("soy bean curd", "tofu"),
    ("baked starchy tuber", "potato"), ("passata", "tomato"),
    ("fermented dairy snack", "yogurt"), ("leafy cooking greens", "spinach"),
    ("orange crunchy root", "carrot"),
)


class DenseSearch:
    def __init__(self):
        import torch
        from transformers import AutoModel, AutoTokenizer
        from .transformer import MODEL, REVISION

        self.torch = torch
        torch.set_num_threads(2)
        self.tokenizer = AutoTokenizer.from_pretrained(MODEL, revision=REVISION)
        self.encoder = AutoModel.from_pretrained(MODEL, revision=REVISION).eval()
        self.concepts = [concept for concept, _, _ in ITEMS]
        self.documents = [DOCUMENTS[concept] + " " + alias for concept, alias, _ in ITEMS]
        self.matrix = self.embed(self.documents)

    def embed(self, texts):
        data = self.tokenizer(texts, padding=True, truncation=True, max_length=40, return_tensors="pt")
        with self.torch.inference_mode():
            hidden = self.encoder(**data).last_hidden_state
            mask = data["attention_mask"].unsqueeze(-1)
            average = (hidden * mask).sum(dim=1) / mask.sum(dim=1)
            return self.torch.nn.functional.normalize(average, dim=1)

    def rank(self, query):
        lexical = keyword_rank(query)
        similarity = (self.matrix @ self.embed([query])[0]).tolist()
        dense = sorted(range(len(similarity)), key=lambda index: (-similarity[index], index))
        scores = {self.concepts[index]: 1 / (10 + rank) for rank, index in enumerate(dense, 1)}
        for rank, concept in enumerate(lexical, 1):
            scores[concept] += 1 / (10 + rank)
        return sorted(scores, key=lambda concept: (-scores[concept], concept))


def keyword_rank(query):
    query_words = set(re.findall(r"\w+", query.casefold()))
    scores = {concept: len(query_words & set(document.split()))
              for concept, document in DOCUMENTS.items()}
    return sorted((concept for concept in scores if scores[concept]),
                  key=lambda concept: (-scores[concept], concept))


def search(query, snapshot=1, exclusions=None, rank=None, synonyms=True):
    products = catalog(snapshot)
    excluded = set(exclusions or ())
    exact = retrieve(query, products, synonyms)
    result = [product for product in exact if eligible(product, excluded)]
    if exact or rank is None:
        return result[:5]
    for concept in rank(query):
        matches = [product for product in products.values()
                   if product.concept == concept and eligible(product, excluded)]
        if matches:
            result.append(min(matches, key=lambda product: (product.cents, product.sku)))
            if len(result) == 5:
                break
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    dense = DenseSearch()
    results = {}
    for name, ranker in (("aliases", None), ("keywords", keyword_rank), ("hybrid", dense.rank)):
        started = time.perf_counter()
        outcomes = []
        for query, concept in QUERIES:
            products = search(query, exclusions={"peanut"}, rank=ranker)
            outcomes.append({"query": query, "expected": concept,
                             "returned": list(dict.fromkeys(item.concept for item in products))})
        results[name] = {
            "queries": len(outcomes),
            "hits_at_1": sum(row["returned"][:1] == [row["expected"]] for row in outcomes),
            "hits_at_5": sum(row["expected"] in row["returned"] for row in outcomes),
            "mean_query_ms": round((time.perf_counter() - started) * 1000 / len(outcomes), 3),
            "cases": outcomes,
        }
    payload = json.dumps(results, indent=2) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8")
    print(payload, end="")


if __name__ == "__main__":
    main()
