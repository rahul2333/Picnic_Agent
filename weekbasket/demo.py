"""Play the flagship scenario through the same service as the web demo."""

from pathlib import Path
from tempfile import TemporaryDirectory

from .catalog import catalog
from .planning import eligible
from .service import Conflict, Service


def main():
    with TemporaryDirectory() as directory:
        service = Service(Path(directory) / "demo.sqlite")
        session = service.create()["session"]
        initial = service.edit(session, 1, "chickpea rice for 4; spinach tofu for 4;"
                               " tomato pasta for 4; budget 45; pantry 100g rijst; no peanut")
        revised = service.edit(session, initial["version"], "chickpea rice for 6")
        refreshed = service.refresh(session, revised["version"])
        for label, view in (("Initial", initial), ("Serve six", revised), ("Stock changed", refreshed)):
            print(f"{label}: EUR {view['draft']['total_cents'] / 100:.2f}")
            print("  Changed SKUs:", ", ".join(line["sku"] for line in view["changes"]))
        candidate = catalog(2)["rice-00"]
        print(f"{candidate.sku} eligible: {eligible(candidate, {'peanut'})}")
        try:
            service.confirm(session, revised["version"], "old")
        except Conflict as error:
            print("Stale approval blocked:", error)
        print(service.confirm(session, refreshed["version"], "new")["status"])


if __name__ == "__main__":
    main()
