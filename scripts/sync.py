#!/usr/bin/env python3
"""Build an AltSource-compatible apps.json using upstream IPA URLs only."""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from plistlib import loads as plist_loads

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "apps.json"
OUTPUT = ROOT / "apps.json"
TOKEN = os.getenv("GITHUB_TOKEN", "")


def request(url: str, *, api: bool = False) -> bytes:
    headers = {"User-Agent": "my-ipa-source-sync/1.0"}
    if api:
        headers["Accept"] = "application/vnd.github+json"
        if TOKEN:
            headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=60) as response:
        return response.read()


def github_release(
    repo: str,
    *,
    include_prereleases: bool = False,
    include_patterns: list[str],
    exclude_patterns: list[str],
) -> tuple[dict, dict]:
    """Return the newest release that contains an IPA matching our platform patterns."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        raise ValueError(f"Invalid GitHub repo: {repo}")
    url = f"https://api.github.com/repos/{repo}/releases?per_page=100"
    releases = json.loads(request(url, api=True))
    for release in releases:
        if release.get("draft") or bool(release.get("prerelease")) != include_prereleases:
            continue
        try:
            asset = matching_asset(release.get("assets", []), include_patterns, exclude_patterns)
        except ValueError:
            # A release may contain only Android/desktop assets, or unrelated IPA assets.
            continue
        return release, asset
    mode = "prerelease" if include_prereleases else "stable"
    raise ValueError(f"No {mode} release contains an IPA matching asset_patterns")


def matching_asset(assets: list, include: list[str], exclude: list[str]) -> dict:
    candidates = []
    for asset in assets:
        name = asset.get("name", "")
        if not name.lower().endswith(".ipa"):
            continue
        if include and not any(re.search(p, name, re.I) for p in include):
            continue
        if any(re.search(p, name, re.I) for p in exclude):
            continue
        candidates.append(asset)
    if not candidates:
        raise ValueError("No IPA asset matched asset_patterns/exclude_patterns")
    return max(candidates, key=lambda item: int(item.get("size", 0)))


def download_temp(url: str) -> Path:
    fd, name = tempfile.mkstemp(suffix=".ipa")
    os.close(fd)
    path = Path(name)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "my-ipa-source-sync/1.0"})
        with urllib.request.urlopen(req, timeout=120) as response, path.open("wb") as out:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
        return path
    except Exception:
        path.unlink(missing_ok=True)
        raise


def ipa_metadata(path: Path) -> dict:
    with zipfile.ZipFile(path) as archive:
        plist_names = [
            n for n in archive.namelist()
            if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", n)
        ]
        if not plist_names:
            raise ValueError("IPA does not contain Payload/*.app/Info.plist")
        plist_names.sort(key=len)
        info = plist_loads(archive.read(plist_names[0]))
    bundle = info.get("CFBundleIdentifier")
    version = info.get("CFBundleShortVersionString")
    build = info.get("CFBundleVersion")
    if not bundle or not version:
        raise ValueError("IPA is missing CFBundleIdentifier or CFBundleShortVersionString")
    return {
        "bundleIdentifier": str(bundle),
        "version": str(version),
        "buildVersion": str(build or version),
        "name": str(info.get("CFBundleDisplayName") or info.get("CFBundleName") or ""),
        "minimumOSVersion": str(info.get("MinimumOSVersion") or ""),
    }


def build_one(item: dict) -> dict:
    kind = item.get("source")
    versions = []
    meta = None

    if kind == "github_release":
        include_patterns = item.get("asset_patterns", [r".*\\.ipa$"])
        exclude_patterns = item.get("exclude_patterns", [])
        release_modes = [False]
        if item.get("include_prereleases", False):
            release_modes.append(True)

        for is_prerelease in release_modes:
            release, asset = github_release(
                item["repo"],
                include_prereleases=is_prerelease,
                include_patterns=include_patterns,
                exclude_patterns=exclude_patterns,
            )
            download_url = asset["browser_download_url"]
            temp = download_temp(download_url)
            try:
                current_meta = ipa_metadata(temp)
                actual_size = temp.stat().st_size
            finally:
                temp.unlink(missing_ok=True)

            if meta is None:
                meta = current_meta
            elif current_meta["bundleIdentifier"] != meta["bundleIdentifier"]:
                raise ValueError("Stable and prerelease IPA bundle identifiers do not match")

            published = release.get("published_at") or release.get("created_at")
            release_notes = release.get("body") or item.get("localizedDescription", "")
            entry = {
                "version": str(item.get("version") or current_meta["version"]),
                "date": str(published or datetime.now(timezone.utc).isoformat()),
                "downloadURL": download_url,
                "size": actual_size or int(asset.get("size", 0)),
                "buildVersion": str(item.get("buildVersion") or current_meta["buildVersion"]),
            }
            if current_meta.get("minimumOSVersion"):
                entry["minOSVersion"] = current_meta["minimumOSVersion"]
            if release_notes:
                notes = str(release_notes)[:4000]
                entry["localizedDescription"] = (
                    "【预发布版】\\n" + notes if is_prerelease else notes
                )
            elif is_prerelease:
                entry["localizedDescription"] = "【预发布版】此版本来自上游预发布渠道。"
            versions.append(entry)

    elif kind == "direct_url":
        download_url = item["downloadURL"]
        if not download_url.startswith("https://"):
            raise ValueError("direct_url entries must use HTTPS")
        published = item.get("date") or datetime.now(timezone.utc).isoformat()
        temp = download_temp(download_url)
        try:
            meta = ipa_metadata(temp)
            actual_size = temp.stat().st_size
        finally:
            temp.unlink(missing_ok=True)
        entry = {
            "version": str(item.get("version") or meta["version"]),
            "date": str(published),
            "downloadURL": download_url,
            "size": actual_size,
            "buildVersion": str(item.get("buildVersion") or meta["buildVersion"]),
        }
        if meta.get("minimumOSVersion"):
            entry["minOSVersion"] = meta["minimumOSVersion"]
        if item.get("localizedDescription"):
            entry["localizedDescription"] = str(item["localizedDescription"])[:4000]
        versions.append(entry)
    else:
        raise ValueError(f"Unsupported source type: {kind}")

    if not versions or meta is None:
        raise ValueError("No IPA versions were generated")

    app_name = item.get("name") or meta.get("name") or meta["bundleIdentifier"]
    app = {
        "name": app_name,
        "bundleIdentifier": meta["bundleIdentifier"],
        "developerName": item.get("developerName", "Unknown Developer"),
        "subtitle": item.get("subtitle", "IPA 下载"),
        "category": item.get("category", "other"),
        # Stable release is intentionally first; prereleases follow and are labeled.
        "versions": versions,
        "appPermissions": {"entitlements": [], "privacy": {}},
    }
    if item.get("iconURL"):
        app["iconURL"] = item["iconURL"]
    if item.get("localizedDescription"):
        app["localizedDescription"] = item["localizedDescription"]
    if item.get("tintColor"):
        app["tintColor"] = item["tintColor"]
    return app

def main() -> int:
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    source = config["source"]
    apps = []
    failures = []
    seen = set()

    # Keep the previously published catalog as history. A sync should add or
    # refresh versions, not erase versions that were already published.
    previous_by_bundle = {}
    if OUTPUT.exists():
        try:
            previous = json.loads(OUTPUT.read_text(encoding="utf-8"))
            previous_by_bundle = {
                app.get("bundleIdentifier"): app
                for app in previous.get("apps", [])
                if app.get("bundleIdentifier")
            }
        except (OSError, json.JSONDecodeError):
            print("Warning: existing apps.json could not be read; starting fresh.", file=sys.stderr)

    for item in config.get("apps", []):
        if not item.get("enabled", True):
            continue
        label = item.get("name") or item.get("repo") or item.get("downloadURL", "unnamed")
        try:
            app = build_one(item)
            bundle = app["bundleIdentifier"]
            if bundle in seen:
                raise ValueError(f"Duplicate bundle identifier: {bundle}")
            seen.add(bundle)

            # Merge by downloadURL, keeping the newest entry first and retaining
            # older versions already present in the published AltSource.
            previous_app = previous_by_bundle.get(bundle, {})
            previous_versions = previous_app.get("versions", [])
            merged = list(app.get("versions", []))
            current_urls = {v.get("downloadURL") for v in merged}
            merged.extend(
                v for v in previous_versions
                if v.get("downloadURL") and v.get("downloadURL") not in current_urls
            )
            app["versions"] = merged

            apps.append(app)
            print(f"OK  {label}: {bundle} {app['versions'][0]['version']} ({len(merged)} version(s))")
        except Exception as exc:
            failures.append((label, str(exc)))
            print(f"ERR {label}: {exc}", file=sys.stderr)

    if not apps:
        print("No apps were generated. Enable and configure at least one valid app.", file=sys.stderr)
        return 1

    result = {
        "name": source["name"],
        "subtitle": source.get("subtitle", ""),
        "description": source.get("description", ""),
        "iconURL": source.get("iconURL", ""),
        "website": source.get("website", ""),
        "tintColor": source.get("tintColor", "#4F7FFF"),
        "apps": apps,
    }
    OUTPUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUTPUT} with {len(apps)} app(s).")
    if failures:
        print(f"{len(failures)} app(s) failed; see log above.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
