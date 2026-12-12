"""Check that the public tunnel reaches the local app and access control works.

Reads the current tunnel URL from ``data/tunnel_url.txt`` (written by the
operator/scripts) or from the MPK_TUNNEL_URL environment variable.
"""

from __future__ import annotations

import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def current_tunnel() -> str:
    env = os.environ.get("MPK_TUNNEL_URL", "").strip()
    if env:
        return env.rstrip("/")
    saved = ROOT / "data" / "tunnel_url.txt"
    if saved.exists():
        return saved.read_text(encoding="utf-8-sig").strip().rstrip("/")
    return ""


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
    base = current_tunnel()
    if not base:
        print("No tunnel URL found. Set MPK_TUNNEL_URL or write data/tunnel_url.txt.")
        return 2
    print(f"Tunnel: {base}")
    checks = {
        "/api/health (expect 200)": f"{base}/api/health",
        "/api/properties (expect 403)": f"{base}/api/properties",
        "/ (expect 403)": f"{base}/",
        "webhook wrong token (expect 403)": (
            f"{base}/api/webhooks/whatsapp?hub.mode=subscribe&hub.verify_token=wrong&hub.challenge=1"
        ),
    }
    failed = 0
    for label, url in checks.items():
        code = status(url)
        expected = 200 if "expect 200" in label else 403
        ok = code == expected
        failed += 0 if ok else 1
        print(f"[{'PASS' if ok else 'FAIL'}] {label} -> HTTP {code}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
