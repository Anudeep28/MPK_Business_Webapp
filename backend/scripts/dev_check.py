"""Developer integration check (not part of the test suite).

Exercises the data-engineering + CRUD endpoints against a throwaway database:

    $env:MPK_DATABASE_URL = "sqlite:///C:/temp/mpk_dev_check.sqlite3"
    $env:MPK_SEED_DEMO_DATA = "false"
    ..\\.venv\\Scripts\\python.exe scripts\\dev_check.py
"""

from __future__ import annotations

import json
import os
import sys

from fastapi.testclient import TestClient

from app.main import app


def main() -> int:
    with TestClient(app) as client:
        failures = 0

        def show(name: str, response) -> None:
            nonlocal failures
            marker = "PASS" if response.status_code < 400 else "FAIL"
            if response.status_code >= 400:
                failures += 1
            body = response.text[:220].replace("\n", " ")
            print(f"[{marker}] {name} {response.status_code} {body}")

        contact = client.post(
            "/api/contacts",
            json={"name": "Integration Buyer", "phone_raw": "+919822011223", "roles": ["buyer", "broker"]},
        )
        show("create contact", contact)
        contact_id = contact.json()["id"]

        prop = client.post(
            "/api/properties",
            json={
                "title": "2 BHK in Kothrud",
                "transaction_type": "sale",
                "property_type": "flat",
                "locality": "Kothrud",
                "area_input_value": 950,
                "area_input_unit": "sqft",
                "price_inr": 8500000,
                "bhk": 2,
                "source_contact_id": contact_id,
            },
        )
        show("create property", prop)
        prop_id = prop.json()["id"]

        duplicate = client.post(
            "/api/properties",
            json={
                "title": "Kothrud 2BHK flat for sale",
                "transaction_type": "sale",
                "property_type": "flat",
                "locality": "Kothrud",
                "area_sqft": 955,
                "price_inr": 8600000,
                "bhk": 2,
            },
        )
        show("create duplicate property", duplicate)

        req = client.post(
            "/api/requirements",
            json={
                "intent": "buy",
                "localities": ["Kothrud", "Karve Nagar"],
                "budget_max": 9000000,
                "bhk": [2, 3],
                "contact_id": contact_id,
            },
        )
        show("create requirement", req)
        req_id = req.json()["id"]

        show("refresh matches", client.post(f"/api/requirements/{req_id}/refresh-matches"))
        show("requirement matches", client.get(f"/api/requirements/{req_id}/matches"))
        show("property matches", client.get(f"/api/properties/{prop_id}/matches"))
        show("property duplicates", client.get(f"/api/properties/{prop_id}/duplicates"))
        show("property detail", client.get(f"/api/properties/{prop_id}"))
        show("properties list", client.get("/api/properties"))
        show("properties export", client.get("/api/properties/export"))
        show("dashboard", client.get("/api/dashboard/summary"))
        show("quality overview", client.get("/api/quality/overview"))
        show("quality scan", client.post("/api/quality/scan", json={"auto_merge": False, "limit": 50}))
        show("quality reviews", client.get("/api/quality/reviews"))
        show("quality duplicate groups", client.get("/api/quality/duplicates"))
        show("matches list", client.get("/api/matches"))
        show("contacts list", client.get("/api/contacts"))
        show("contact detail", client.get(f"/api/contacts/{contact_id}"))
        show("tasks", client.get("/api/tasks"))

        dashboard = client.get("/api/dashboard/summary").json()
        if dashboard.get("kpis"):
            print("dashboard kpis:", json.dumps(dashboard["kpis"][:3])[:300])
        return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
