from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from weekbasket.__main__ import handler_for
from weekbasket.adapt import IntentClassifier, train
from weekbasket.catalog import Product, catalog
from weekbasket.evaluate import scenarios, violations
from weekbasket.planning import choose_packs, eligible, retrieve
from weekbasket.service import Conflict, Service

SAMPLE = ("tomato pasta for 4; chickpea rice for 4; spinach tofu for 4;"
          " budget 45; pantry 100g rijst; no peanut")


class WeekbasketTest(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.db = Path(self.directory.name) / "test.sqlite"
        self.service = Service(self.db)
        self.session = self.service.create()["session"]

    def test_review_after_revision_and_stock_event(self):
        initial = self.service.edit(self.session, 1, SAMPLE)
        revised = self.service.edit(self.session, initial["version"], "chickpea rice for 6")
        self.assertEqual(revised["goal"]["meals"]["spinach tofu"], 4)
        self.assertEqual(revised["goal"]["exclusions"], ["peanut"])
        self.assertIn("rice-02", [line["sku"] for line in revised["draft"]["lines"]])
        refreshed = self.service.refresh(self.session, revised["version"])
        self.assertNotIn("rice-02", [line["sku"] for line in refreshed["draft"]["lines"]])
        self.assertTrue(refreshed["changes"])
        with self.assertRaises(Conflict):
            self.service.confirm(self.session, revised["version"], "stale")
        approved = self.service.confirm(self.session, refreshed["version"], "fresh")
        self.assertEqual(approved["status"], "approved_simulated_draft")
        self.assertEqual(approved, self.service.confirm(self.session, refreshed["version"], "fresh"))
        with self.assertRaises(Conflict):
            self.service.confirm(self.session, revised["version"], "fresh")

    def test_concurrent_edits_conflict(self):
        def attempt(count):
            try:
                self.service.edit(self.session, 1, f"tomato pasta for {count}")
                return True
            except Conflict:
                return False
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(attempt, (4, 6))), 1)
        self.assertEqual(Service(self.db).read(self.session)["version"], 2)

    def test_infeasible_draft_cannot_be_confirmed(self):
        view = self.service.edit(self.session, 1, "spinach tofu for 4; budget 45; no soy")
        self.assertEqual(view["draft"]["missing"], ["tofu"])
        with self.assertRaises(Conflict):
            self.service.confirm(self.session, 2, "infeasible")

    def test_locked_pack_requires_new_customer_choice_if_unavailable(self):
        initial = self.service.edit(self.session, 1, SAMPLE + "; keep rice-02")
        self.assertTrue(initial["draft"]["ready"])
        refreshed = self.service.refresh(self.session, initial["version"])
        self.assertEqual(refreshed["goal"]["locks"], {"rice": "rice-02"})
        self.assertEqual(refreshed["draft"]["missing"], ["rice"])
        with self.assertRaises(Conflict):
            self.service.confirm(self.session, refreshed["version"], "locked")
        resolved = self.service.edit(self.session, refreshed["version"], "unlock rijst")
        self.assertTrue(resolved["draft"]["ready"])

    def test_invalid_edit_is_atomic(self):
        with self.assertRaises(ValueError):
            self.service.edit(self.session, 1, "tomato pasta for 4; no unspecified")
        self.assertEqual(self.service.read(self.session)["goal"]["meals"], {})

    def test_ollama_timeout_preserves_draft(self):
        def fail(*_):
            raise TimeoutError()
        service = Service(self.db, model=fail)
        with self.assertRaisesRegex(ValueError, "unchanged"):
            service.edit(self.session, 1, "Cook something", model_assist=True)
        self.assertEqual(service.read(self.session)["version"], 1)

    def test_intent_assist_does_not_accept_unparsed_constraints(self):
        service = Service(self.db, model=IntentClassifier(train()))
        view = service.edit(self.session, 1, SAMPLE)
        with self.assertRaises(ValueError):
            service.edit(self.session, view["version"],
                         "Please adjust chickpea rice to 5 portions unless it contains soy", True)
        changed = service.edit(self.session, view["version"],
                               "Please adjust chickpea rice to 5 portions", True)
        self.assertEqual(changed["goal"]["meals"]["chickpea rice"], 5)
        self.assertEqual(changed["goal"]["exclusions"], ["peanut"])

    def test_retrieval_and_eligibility(self):
        products = catalog()
        self.assertEqual(len(products), 300)
        self.assertEqual([product.sku for product in retrieve("rice-19", products)], ["rice-19"])
        self.assertEqual(retrieve("rijst", products), retrieve("rice", products))
        self.assertFalse(retrieve("garbanzo", products))
        self.assertEqual(retrieve("garbanzo", products, True), retrieve("chickpeas", products))
        self.assertFalse(eligible(products["rice-00"], {"peanut"}))
        self.assertFalse(eligible(products["rice-19"], {"peanut"}))

    def test_pack_solver_uses_stock_and_integer_packs(self):
        small = Product("small", "rice", "rijst", "grain", 250, 30, 1, frozenset())
        large = Product("large", "rice", "rijst", "grain", 500, 100, 1, frozenset())
        self.assertEqual(choose_packs(750, [small, large]), (("small", 1), ("large", 1)))
        self.assertFalse(choose_packs(751, [small, large]))

    def test_oracle_flags_tampered_result(self):
        case = next(iter(scenarios()))
        view = self.service.edit(self.session, 1, case["initial"])
        self.assertFalse(violations(view, case))
        view["draft"]["lines"][0]["line_cents"] += 1
        self.assertIn("price_or_pack", violations(view, case))

    def test_http_smoke(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), handler_for(self.service)) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                root = f"http://127.0.0.1:{server.server_port}"
                with urlopen(root, timeout=5) as response:
                    self.assertIn(b"Basket review", response.read())

                def post(path, body):
                    request = Request(root + path, json.dumps(body).encode(),
                                      {"Content-Type": "application/json"})
                    with urlopen(request, timeout=5) as response:
                        return json.load(response)

                view = post("/sessions", {})
                path = "/sessions/" + view["session"]
                latest = post(path + "/edit", {"text": SAMPLE, "version": 1})
                with urlopen(root + path + "/search?q=rijst", timeout=5) as response:
                    products = json.load(response)["products"]
                self.assertTrue(products)
                self.assertTrue(all(item["sku"].startswith("rice-") for item in products))
                self.assertNotIn("rice-00", {item["sku"] for item in products})
                with self.assertRaises(HTTPError) as error:
                    post(path + "/confirm", {"key": "test", "version": 1})
                self.assertEqual(error.exception.code, 409)
                error.exception.close()
                approved = post(path + "/confirm", {"key": "test", "version": latest["version"]})
                self.assertEqual(approved["status"], "approved_simulated_draft")
            finally:
                server.shutdown()
                worker.join()
