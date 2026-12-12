"""Live provider check (developer utility, no keys are printed).

Reads credentials from the environment / .env (MPK_DEEPSEEK_API_KEY,
MPK_ELEVENLABS_API_KEY), verifies each provider and runs one real extraction.

    cd backend
    ..\\.venv\\Scripts\\python.exe scripts\\live_provider_check.py
"""

from __future__ import annotations

import json
import sys

from app.db import init_db, session_scope
from app.services.ai.registry import test_provider
from app.services.extraction import extract_message


def main() -> int:
    init_db()
    failures = 0
    with session_scope() as session:
        for kind in ("llm", "stt", "tts"):
            try:
                result = test_provider(session, kind)
            except Exception as exc:  # noqa: BLE001
                result = {"ok": False, "message": f"{type(exc).__name__}: {exc}"}
            ok = bool(result.get("ok"))
            failures += 0 if ok else 1
            safe = {key: value for key, value in result.items() if "key" not in key.lower()}
            print(f"[{'PASS' if ok else 'FAIL'}] {kind}: {json.dumps(safe, default=str)[:600]}")

        print("\n-- live extraction (DeepSeek) --")
        try:
            outcome = extract_message(
                session,
                text=(
                    "2 BHK flat available for sale in Kothrud, 950 sqft, 85 lakh, "
                    "semi furnished, 3rd floor, good society. Contact 9822011223."
                ),
                contact_name="Rohit Deshpande",
            )
            payload = outcome.payload
            print("provider:", outcome.provider)
            print("intent:", payload.intent, "| confidence:", payload.confidence, "| language:", payload.language)
            print("summary:", payload.summary)
            print("property:", json.dumps(payload.property.model_dump(exclude_none=True), default=str, ensure_ascii=False)[:1200])
            if outcome.error:
                print("error:", outcome.error)
            if outcome.provider in ("deepseek", "openai_compatible") and not payload.property:
                failures += 1
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print("FAIL extraction:", type(exc).__name__, exc)

    print(f"\nLive provider check: {'PASS' if failures == 0 else f'{failures} failure(s)'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
