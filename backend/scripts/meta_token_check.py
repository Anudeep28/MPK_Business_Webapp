"""Check the saved Meta WhatsApp access token against the Graph API (no secrets printed)."""

from __future__ import annotations

import json
import sys

import httpx

from app.db import init_db, session_scope
from app.services import settings_store


def main() -> int:
    init_db()
    with session_scope() as session:
        version = settings_store.get_str(session, "meta_api_version", "v23.0").strip() or "v23.0"
        phone_id = settings_store.get_str(session, "meta_phone_number_id").strip()
        token = settings_store.get_secret(session, "meta_access_token").strip()
    print(f"api_version={version} phone_number_id_set={bool(phone_id)} token_len={len(token)}")
    if not phone_id or not token:
        print("MISSING phone number ID or access token in Settings.")
        return 2
    url = f"https://graph.facebook.com/{version}/{phone_id}"
    try:
        response = httpx.get(
            url,
            params={"fields": "verified_name,display_phone_number,quality_rating", "access_token": token},
            timeout=30,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"NETWORK ERROR: {type(exc).__name__}: {exc}")
        return 1
    print(f"HTTP {response.status_code}")
    try:
        body = response.json()
    except Exception:  # noqa: BLE001
        body = response.text[:500]
    print(json.dumps(body, indent=2, ensure_ascii=False)[:1500])
    return 0 if response.status_code == 200 else 1


if __name__ == "__main__":
    sys.exit(main())
