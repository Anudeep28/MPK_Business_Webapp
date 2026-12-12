"""Download the portable cloudflared.exe into tools/ (Windows quick tunnel helper)."""

from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
TARGET = Path(__file__).resolve().parent.parent / "tools" / "cloudflared.exe"


def main() -> int:
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {URL}")
    with urllib.request.urlopen(URL, timeout=120) as response:
        data = response.read()
    TARGET.write_bytes(data)
    print(f"Saved {TARGET} ({len(data):,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
