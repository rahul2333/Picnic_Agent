"""Seeded, fictional Dutch grocery assortment and recipe fixtures."""

from dataclasses import dataclass, replace

ITEMS = (
    ("rice", "rijst", "grain"), ("pasta", "pasta", "grain"),
    ("tomato", "tomaat", "produce"), ("chickpeas", "kikkererwten", "pulse"),
    ("lentils", "linzen", "pulse"), ("carrot", "wortel", "produce"),
    ("onion", "ui", "produce"), ("pepper", "paprika", "produce"),
    ("tofu", "tofoe", "protein"), ("spinach", "spinazie", "produce"),
    ("potato", "aardappel", "produce"), ("peas", "erwten", "pulse"),
    ("oats", "havermout", "grain"), ("apple", "appel", "produce"),
    ("yogurt", "yoghurt", "dairy"),
)

RECIPES = {
    "tomato pasta": {"pasta": 100, "tomato": 100, "onion": 30},
    "chickpea rice": {"rice": 80, "chickpeas": 100, "carrot": 70},
    "spinach tofu": {"tofu": 100, "spinach": 80, "rice": 80},
    "lentil stew": {"lentils": 90, "carrot": 80, "potato": 130},
    "pepper pasta": {"pasta": 100, "pepper": 90, "onion": 30},
    "pea potatoes": {"peas": 90, "potato": 180, "onion": 30},
    "tomato lentils": {"lentils": 90, "tomato": 120, "rice": 70},
    "pepper tofu": {"tofu": 100, "pepper": 80, "carrot": 70},
}

@dataclass(frozen=True)
class Product:
    sku: str
    concept: str
    alias: str
    category: str
    grams: int
    cents: int
    stock: int
    allergens: frozenset[str] | None


def catalog(version=1):
    products = {}
    for concept, alias, category in ITEMS:
        intrinsic = {"tofu": {"soy"}, "pasta": {"wheat"}, "yogurt": {"milk"}}
        for index in range(20):
            sku = f"{concept}-{index:02}"
            grams = (250, 500, 750, 1000)[index % 4]
            allergens = intrinsic.get(concept, set()) | ({"peanut"} if index == 0 else set())
            if concept == "pasta" and index in (4, 8, 12, 16):
                allergens = set()
            product = Product(sku, concept, alias, category, grams,
                              72 + grams // 7 + index * 13, 8,
                              None if index == 19 else frozenset(allergens))
            # The next snapshot removes two rice packs and changes tomato pricing.
            if version == 2 and sku in {"rice-01", "rice-02"}:
                product = replace(product, stock=0)
            if version == 2 and concept == "tomato":
                product = replace(product, cents=product.cents + 35)
            products[sku] = product
    return products
