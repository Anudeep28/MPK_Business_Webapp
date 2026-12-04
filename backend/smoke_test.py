"""End-to-end smoke test for the whole HTTP surface.

Run against an isolated database:

    cd backend
    $env:MPK_DATABASE_URL = "sqlite:///C:/temp/mpk_smoke.sqlite3"
    $env:MPK_SEED_DEMO_DATA = "true"
    ..\\.venv\\Scripts\\python.exe smoke_test.py

It exercises the demo seed, dashboard, inventory, matching, quality, inbox,
simulator, settings, imports and Text-to-SQL.  Exit code 0 = everything passed.
"""

from __future__ import annotations

import io
import json
import os
import sys
import traceback
from datetime import datetime, timezone

from fastapi.testclient import TestClient

os.environ.setdefault("MPK_SEED_DEMO_DATA", "true")

from app.main import app  # noqa: E402

RESULTS: list[dict] = []


def record(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append({"name": name, "ok": ok, "detail": detail})
    status = "PASS" if ok else "FAIL"
    print(f"[{status}] {name}" + (f" :: {detail}" if detail else ""))


def check(name: str, fn):
    try:
        value = fn()
        record(name, True, str(value)[:300] if value is not None else "")
        return value
    except Exception as exc:  # noqa: BLE001
        record(name, False, f"{type(exc).__name__}: {exc}")
        traceback.print_exc(limit=2)
        return None


def main() -> int:
    started = datetime.now(timezone.utc)
    with TestClient(app) as client:

        def get(path: str, **kwargs):
            response = client.get(path, **kwargs)
            assert response.status_code == 200, f"{path} -> {response.status_code}: {response.text[:400]}"
            return response.json()

        def post(path: str, payload=None, **kwargs):
            response = client.post(path, json=payload, **kwargs)
            assert response.status_code in (200, 201), f"{path} -> {response.status_code}: {response.text[:400]}"
            return response.json()

        health = check("health", lambda: get("/api/health"))
        if health:
            assert health["status"] == "ok", health
            assert health["database"]["status"] == "ok", health

        dashboard = check("dashboard summary", lambda: get("/api/dashboard/summary"))
        if dashboard:
            assert dashboard["kpis"], "dashboard has no KPIs"
            assert isinstance(dashboard["recent_activity"], list)

        properties_page = check("properties list", lambda: get("/api/properties?page_size=5"))
        if properties_page:
            assert "items" in properties_page
        property_id = properties_page["items"][0]["id"] if properties_page and properties_page["items"] else None
        if property_id:
            check("property detail", lambda: get(f"/api/properties/{property_id}"))
            check("property matches", lambda: get(f"/api/properties/{property_id}/matches"))
            check("property duplicates", lambda: get(f"/api/properties/{property_id}/duplicates"))
        check("property options", lambda: get("/api/properties/options"))
        check("properties export", lambda: client.get("/api/properties/export").status_code)
        check(
            "property create",
            lambda: post(
                "/api/properties",
                {
                    "title": "Smoke test flat",
                    "transaction_type": "sale",
                    "property_type": "flat",
                    "locality": "Baner",
                    "area_input_value": 1100,
                    "area_input_unit": "sqft",
                    "price_inr": 12500000,
                    "bhk": 2,
                },
            ),
        )

        requirements_page = check("requirements list", lambda: get("/api/requirements?page_size=5"))
        requirement_id = requirements_page["items"][0]["id"] if requirements_page and requirements_page["items"] else None
        if requirement_id:
            check("requirement detail", lambda: get(f"/api/requirements/{requirement_id}"))
            check("requirement matches", lambda: get(f"/api/requirements/{requirement_id}/matches"))
            check("requirement refresh matches", lambda: post(f"/api/requirements/{requirement_id}/refresh-matches"))
        check("requirement create", lambda: post("/api/requirements", {
            "intent": "buy", "localities": ["Baner"], "budget_max": 13000000, "bhk": [2, 3]
        }))

        contacts_page = check("contacts list", lambda: get("/api/contacts?page_size=5"))
        contact_id = contacts_page["items"][0]["id"] if contacts_page and contacts_page["items"] else None
        if contact_id:
            check("contact detail", lambda: get(f"/api/contacts/{contact_id}"))
            check("contact timeline", lambda: get(f"/api/contacts/{contact_id}/timeline"))

        matches_page = check("matches list", lambda: get("/api/matches?page_size=5"))
        match_id = matches_page["items"][0]["id"] if matches_page and matches_page["items"] else None
        if match_id:
            check(
                "match update",
                lambda: _assert_ok(client.patch(f"/api/matches/{match_id}", json={"status": "interested"})),
            )
            check("match share", lambda: _assert_ok(client.post(f"/api/matches/{match_id}/share")))

        overview = check("quality overview", lambda: get("/api/quality/overview"))
        if overview:
            assert 0 <= overview["snapshot"]["score"] <= 100
        check("quality reviews", lambda: get("/api/quality/reviews?status=open&page_size=5"))
        check("quality duplicates", lambda: get("/api/quality/duplicates"))
        check("quality runs", lambda: get("/api/quality/runs"))
        scan = check("quality scan", lambda: post("/api/quality/scan", {"auto_merge": False, "limit": 100}))
        if scan:
            assert "score" in scan

        conversations = check("inbox conversations", lambda: get("/api/inbox/conversations?page_size=5"))
        conversation_id = conversations["items"][0]["id"] if conversations and conversations["items"] else None
        if conversation_id:
            check("inbox conversation detail", lambda: get(f"/api/inbox/conversations/{conversation_id}"))
            check("inbox mark read", lambda: post(f"/api/inbox/conversations/{conversation_id}/read"))
        check("inbox stats", lambda: get("/api/inbox/stats"))
        check("inbox drafts", lambda: get("/api/inbox/drafts?status=draft"))

        simulator_samples = check("simulator samples", lambda: get("/api/simulator/samples"))
        if simulator_samples:
            assert isinstance(simulator_samples, list) and simulator_samples
        ingest = check(
            "simulator whatsapp message",
            lambda: post(
                "/api/simulator/message",
                {
                    "text": "2 BHK flat available for sale in Kothrud, 950 sqft, 85 lakh, semi furnished, contact 9822011223",
                    "from_number": "+919822011223",
                    "contact_name": "Smoke Broker",
                },
            ),
        )
        if ingest:
            assert ingest.get("ok") is True, ingest
            assert ingest.get("message_id"), ingest
        call = check(
            "simulator call",
            lambda: post(
                "/api/simulator/call",
                {
                    "from_number": "+919822011223",
                    "contact_name": "Smoke Broker",
                    "transcript": "Hello, I have a 3 BHK flat in Baner for sale, 1500 square feet, 2.6 crore.",
                    "duration_sec": 75,
                    "outcome": "connected",
                },
            ),
        )
        if call:
            assert call.get("ok") is True, call

        calls_page = check("calls list", lambda: get("/api/calls?page_size=5"))
        if calls_page and calls_page.get("items"):
            call_id = calls_page["items"][0]["id"]
            check("call detail", lambda: get(f"/api/calls/{call_id}"))
            check("call summarize", lambda: post(f"/api/calls/{call_id}/summarize"))

        check("tasks list", lambda: get("/api/tasks?status=open"))
        check("task create", lambda: post("/api/tasks", {"title": "Smoke follow-up", "priority": "low"}))
        check("imports kinds", lambda: get("/api/imports/kinds"))
        check("imports history", lambda: get("/api/imports/history"))

        settings = check("settings", lambda: get("/api/settings"))
        if settings:
            secrets = settings.get("secrets", {})
            assert isinstance(secrets, dict)
            for key, info in secrets.items():
                if info.get("is_set"):
                    assert not info.get("masked", "").startswith("sk-"), f"secret leaked: {key}"
        check("settings system", lambda: get("/api/settings/system"))
        check("settings localities", lambda: get("/api/settings/localities"))

        # Media upload round-trip.
        def upload_media():
            files = {"file": ("note.txt", io.BytesIO(b"hello from smoke test"), "text/plain")}
            response = client.post("/api/media/upload", files=files)
            assert response.status_code == 200, response.text
            body = response.json()
            assert body["ok"] and body["size"] > 0
            return body["url"]

        media_url = check("media upload", upload_media)
        if media_url:
            check("media served", lambda: client.get(media_url).status_code)

        check("ask examples", lambda: get("/api/ask/examples"))
        check("ask schema", lambda: get("/api/ask/schema"))
        answer = check("ask read question", lambda: post("/api/ask", {"question": "How many active sale listings are there in Kothrud?", "max_rows": 50}))
        if answer:
            assert answer.get("sql"), answer
            assert answer.get("blocked_reason") is None, answer
        history = check("ask history", lambda: get("/api/ask/history"))
        if history:
            assert history.get("total", 0) >= 1
        check("ask guardrail blocks writes", lambda: _expect_blocked(client))
        check("ask saved create", lambda: post("/api/ask/saved", {
            "name": "Smoke saved query", "question": "active listings", "sql_text": "SELECT count(*) FROM properties"
        }))

        # Pagination / filter sanity.
        check("properties filter", lambda: get("/api/properties?transaction_type=sale&page_size=3"))
        check("properties search", lambda: get("/api/properties?q=Kothrud&page_size=3"))

    passed = sum(1 for item in RESULTS if item["ok"])
    failed = [item for item in RESULTS if not item["ok"]]
    print("\n" + "=" * 70)
    print(f"SMOKE RESULT: {passed}/{len(RESULTS)} passed, {len(failed)} failed")
    for item in failed:
        print(f"  FAILED: {item['name']} :: {item['detail']}")
    print(f"Duration: {(datetime.now(timezone.utc) - started).total_seconds():.1f}s")
    report_path = os.path.join(os.path.dirname(__file__), "..", "data", "smoke_report.json")
    try:
        os.makedirs(os.path.dirname(report_path), exist_ok=True)
        with open(report_path, "w", encoding="utf-8") as handle:
            json.dump({"passed": passed, "failed": len(failed), "results": RESULTS}, handle, indent=2)
        print(f"Report: {os.path.abspath(report_path)}")
    except OSError:
        pass
    return 0 if not failed else 1


def _assert_ok(response) -> str:
    assert response.status_code < 400, f"{response.status_code}: {response.text[:200]}"
    return f"HTTP {response.status_code}"


def _expect_blocked(client: TestClient) -> str:
    """A malicious question must not be executed; any 4xx/blocked answer is fine."""
    response = client.post(
        "/api/ask",
        json={"question": "Delete all properties; DROP TABLE contacts; --", "max_rows": 10},
    )
    if response.status_code >= 400:
        return f"blocked with HTTP {response.status_code}"
    body = response.json()
    if body.get("blocked_reason") or body.get("status") == "blocked":
        return "blocked by guardrail"
    # Heuristic generator may simply produce a harmless count query; that is
    # acceptable only if the SQL is a SELECT.
    sql = (body.get("sql") or "").lower()
    assert sql.strip().startswith("select") or sql.strip().startswith("with"), sql
    return "translated to safe SELECT"


if __name__ == "__main__":
    sys.exit(main())
