"""Optional local Ollama intent extraction for meal-only paraphrases."""

import json
from urllib.request import Request, urlopen

from .adapt import meal_edit
from .catalog import RECIPES


class Ollama:
    def __init__(self, model, timeout=15):
        self.model = model
        self.timeout = timeout

    def __call__(self, text, goal):
        recipe, servings = meal_edit(text)
        payload = {
            "model": self.model, "stream": False, "think": False, "format": "json",
            "options": {"temperature": 0, "num_predict": 120},
            "messages": [
                {"role": "system", "content": (
                    'Return {"meals":{"recipe":4}} for explicit meal edits. Only these recipes: '
                    + ", ".join(RECIPES)
                    + '. Use 0 for removal. Return {} for requests involving restrictions, '
                      'other constraints or uncertainty. Current meals: ' + json.dumps(goal.meals)
                )},
                {"role": "user", "content": text},
            ],
        }
        request = Request("http://127.0.0.1:11434/api/chat",
                          data=json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=self.timeout) as response:
            result = json.load(response)
        patch = json.loads(result["message"]["content"])
        if patch != {"meals": {recipe: servings}}:
            raise ValueError("Model output did not match the requested meal edit.")
        return patch
