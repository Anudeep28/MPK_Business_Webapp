"""Check that the public tunnel reaches the local app and access control works."""

from __future__ import annotations

import sys
import urllib.error
import urllib.request

BASE = "https://palmer-changelog-certificates-vocational.trycloudflare.com"


def status(url: str) -> int:
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except Exception as exc:  # noqa: BLE001
        print(f"ERROR {url}: {type(exc).__name__}: {exc}")
        return 0


def main() -> int:
    checks = {
        "/api/health (should be 200)": f"{BASE}/api/health",
        "/api/properties (should be 403)": f"{BASE}/api/properties",
        "/ (should be 403)": f"{BASE}/",
        "webhook wrong token (should be 403)": (
            f"{BASE}/api/webhooks/whatsapp?hub.mode=subscribe&hub.verify_token=wrong&hub.challenge=1"
        ),
    }
    failed = 0
    for label, url in checks.items():
        code = status(url)
        expected = 200 if "should be 200" in label else 403
        ok = code == expected
        failed += 0 if ok else 1
        print(f"[{'PASS' if ok else 'FAIL'}] {label} -> HTTP {code}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
