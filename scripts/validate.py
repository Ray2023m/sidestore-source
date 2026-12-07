#!/usr/bin/env python3
"""Validate the generated AltSource JSON and its upstream download links."""
import json
import sys
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
path = ROOT / "apps.json"


def fail(message):
    print(f"INVALID: {message}", file=sys.stderr)
    raise SystemExit(1)


if not path.exists():
    fail("apps.json does not exist; run scripts/sync.py first")

try:
    data = json.loads(path.read_text(encoding="utf-8"))
except Exception as exc:
    fail(f"invalid JSON: {exc}")

for key in ("name", "subtitle", "description", "iconURL", "website", "tintColor", "apps"):
    if key not in data:
        fail(f"missing top-level key: {key}")
if not isinstance(data["apps"], list) or not data["apps"]:
    fail("apps must be a non-empty array")

seen = set()
for index, app in enumerate(data["apps"]):
    for key in ("name", "bundleIdentifier", "developerName", "versions"):
        if not app.get(key):
            fail(f"apps[{index}] missing {key}")
    bundle = app["bundleIdentifier"]
    if bundle in seen:
        fail(f"duplicate bundleIdentifier: {bundle}")
    seen.add(bundle)
    if not isinstance(app["versions"], list) or not app["versions"]:
        fail(f"apps[{index}].versions must be a non-empty array")
    if not isinstance(app.get("appPermissions"), dict):
        fail(f"apps[{index}].appPermissions must be an object")
    if not app.get("category"):
        fail(f"apps[{index}] missing category")
    icon = app.get("iconURL")
    if not isinstance(icon, str) or not icon.startswith("https://"):
        fail(f"apps[{index}].iconURL must be an HTTPS URL")
    for version in app["versions"]:
        for key in ("version", "date", "downloadURL"):
            if not version.get(key):
                fail(f"apps[{index}] version missing {key}")
        parsed = urlparse(version["downloadURL"])
        if parsed.scheme != "https" or not parsed.netloc:
            fail(f"apps[{index}] has a non-HTTPS downloadURL")
        if "-pre." in version["downloadURL"].lower():
            fail(f"apps[{index}] contains a prerelease IPA; this source is stable-only")
        if str(version.get("localizedDescription", "")).startswith("【预发布版】"):
            fail(f"apps[{index}] contains prerelease metadata; this source is stable-only")

print(f"Valid AltSource JSON: {len(data['apps'])} app(s)")
