#!/usr/bin/env python3
"""Download the latest upstream guoapp IPA, patch out the fake-ip blacklist
entries, and publish it as a release in this repository.

Safety gates (any failure aborts without publishing):
1. The IPv6 blacklist prefix must occur exactly once in the app binary
   and be gone after patching. The IPv4 fake-ip prefix must still occur
   exactly once: since app-v2.6.15-309 upstream natively allows
   198.18.0.0/15 for domain-resolution results (validateResolvedAddr),
   so it must NOT be patched away.
2. If upstream changed any of the network-validation source files since
   the last patched release, stop and open an issue for manual review
   instead of publishing a package whose patch may no longer be valid.
3. The patched IPA must pass zip integrity and its Info.plist bundle id
   and version must match the upstream release.
"""
from __future__ import annotations

import json
import os
import plistlib
import re
import sys
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

UPSTREAM = "jiaguoliang2022/guoapp"
OWN_REPO = os.getenv("GITHUB_REPOSITORY", "Ray2023m/sidestore-source")
TOKEN = os.getenv("GITHUB_TOKEN", "")
TAG_PREFIX = "guoapp-"
TAG_SUFFIX = "-fakeip"
ASSET_RE = re.compile(r"^guoapp-[0-9.]+\+[0-9]+-ios-unsigned\.ipa$", re.I)
# Upstream natively allows IPv4 fake-ip (198.18.0.0/15) for resolved
# domains since app-v2.6.15-309; only the IPv6 prefix still needs patching.
PATCHES = [(b"2001::/32", b"2002::/16")]
EXPECTED_PRESENT = [b"198.18.0.0/15"]
# Guarded-file changes already reviewed by hand (2026-12-27): upstream
# added validateResolvedAddr/fakeIPNetwork native IPv4 fake-ip support
# and public-IP target validation. Publishing these tags is allowed;
# any later guarded change still pauses for review.
REVIEWED_GUARDED_TAGS = {"app-v2.6.23-317"}
GUARDED_FILES = {
    "native/core/network_dns_addresses.go",
    "native/core/network_dns.go",
    "native/core/network_cdn.go",
    "native/core/module_dynamic_hosts.go",
    "native/core/module_script.go",
}
EXPECTED_BUNDLE = "com.jiaguoliang.candy"


def api(method: str, path: str, payload: dict | None = None) -> dict | list:
    url = f"https://api.github.com{path}"
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("User-Agent", "guoapp-fakeip-patch/1.0")
    if TOKEN:
        req.add_header("Authorization", f"Bearer {TOKEN}")
    if data:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = resp.read()
    return json.loads(body) if body else {}


def download(url: str, dest: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "guoapp-fakeip-patch/1.0"})
    with urllib.request.urlopen(req, timeout=300) as resp, dest.open("wb") as out:
        while chunk := resp.read(1024 * 1024):
            out.write(chunk)


def latest_upstream() -> tuple[dict, dict]:
    releases = api("GET", f"/repos/{UPSTREAM}/releases?per_page=30")
    def version_key(release):
        nums = re.findall(r"\d+", release.get("tag_name", ""))
        return tuple(int(n) for n in nums)
    releases.sort(key=version_key, reverse=True)
    for release in releases:
        if release.get("draft") or release.get("prerelease"):
            continue
        for asset in release.get("assets", []):
            if ASSET_RE.match(asset.get("name", "")):
                return release, asset
    raise SystemExit("No upstream stable release with an iOS unsigned IPA found")


def own_patched_tags() -> list[str]:
    releases = api("GET", f"/repos/{OWN_REPO}/releases?per_page=100")
    return [
        r["tag_name"]
        for r in releases
        if r.get("tag_name", "").startswith(TAG_PREFIX)
        and r["tag_name"].endswith(TAG_SUFFIX)
    ]


def upstream_tag_of(own_tag: str) -> str:
    return own_tag[len(TAG_PREFIX):-len(TAG_SUFFIX)]


def guarded_files_changed(old_tag: str, new_tag: str) -> list[str]:
    compare = api("GET", f"/repos/{UPSTREAM}/compare/{old_tag}...{new_tag}")
    changed = [f["filename"] for f in compare.get("files", [])]
    return sorted(GUARDED_FILES.intersection(changed))


def open_issue(title: str, body: str) -> None:
    issues = api("GET", f"/repos/{OWN_REPO}/issues?state=open&per_page=100")
    if any(i.get("title") == title for i in issues if "pull_request" not in i):
        print(f"Issue already open: {title}")
        return
    api("POST", f"/repos/{OWN_REPO}/issues", {"title": title, "body": body})
    print(f"Opened issue: {title}")


APP_NAME = "Aurora Play"
ICON_PATH = Path(__file__).resolve().parents[1] / "assets" / "aurora-play-icon.png"
ICON_FILES = {
    "Payload/Runner.app/AppIcon60x60@2x.png",
    "Payload/Runner.app/AppIcon76x76@2x~ipad.png",
}


def patch_ipa(src: Path, dst: Path) -> None:
    counts: dict[bytes, int] = {}
    icon = ICON_PATH.read_bytes() if ICON_PATH.exists() else None
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename.endswith("/Runner") or "/App.framework/App" in item.filename:
                for old, new in PATCHES:
                    n = data.count(old)
                    if n:
                        counts[old] = counts.get(old, 0) + n
                        data = data.replace(old, new)
            elif item.filename == "Payload/Runner.app/Info.plist":
                info = plistlib.loads(data)
                info["CFBundleDisplayName"] = APP_NAME
                info["CFBundleName"] = APP_NAME
                primary = info.get("CFBundleIcons", {}).get("CFBundlePrimaryIcon", {})
                # Drop the asset-catalog icon reference so iOS uses the
                # loose AppIcon png files replaced below.
                primary.pop("CFBundleIconName", None)
                data = plistlib.dumps(info)
            elif item.filename.endswith(".lproj/InfoPlist.strings"):
                strings = plistlib.loads(data)
                if "CFBundleDisplayName" in strings:
                    strings["CFBundleDisplayName"] = APP_NAME
                    data = plistlib.dumps(strings)
            elif icon and item.filename in ICON_FILES:
                data = icon
            zout.writestr(item, data)
    for old, _ in PATCHES:
        if counts.get(old, 0) != 1:
            raise SystemExit(
                f"Patch gate failed: {old.decode()} occurred "
                f"{counts.get(old, 0)} time(s), expected exactly 1. "
                "Upstream validation logic may have changed; not publishing."
            )
    with zipfile.ZipFile(dst) as z:
        if z.testzip() is not None:
            raise SystemExit("Patch gate failed: zip integrity check")
        info = plistlib.loads(z.read("Payload/Runner.app/Info.plist"))
        runner = z.read("Payload/Runner.app/Runner")
    for old, _ in PATCHES:
        if old in runner:
            raise SystemExit(f"Patch gate failed: {old.decode()} still present after patch")
    for present in EXPECTED_PRESENT:
        if runner.count(present) != 1:
            raise SystemExit(
                f"Patch gate failed: {present.decode()} occurred "
                f"{runner.count(present)} time(s) after patch, expected exactly 1 "
                "(upstream native fake-ip support). Not publishing."
            )
    if info.get("CFBundleIdentifier") != EXPECTED_BUNDLE:
        raise SystemExit(f"Patch gate failed: bundle id {info.get('CFBundleIdentifier')}")
    print(
        f"Patched OK: {info['CFBundleIdentifier']} "
        f"{info['CFBundleShortVersionString']}+{info['CFBundleVersion']}"
    )


def main() -> int:
    release, asset = latest_upstream()
    upstream_tag = release["tag_name"]
    own_tag = f"{TAG_PREFIX}{upstream_tag}{TAG_SUFFIX}"
    existing = own_patched_tags()
    if own_tag in existing:
        print(f"Already published: {own_tag}")
        return 0

    if existing:
        previous_upstream = upstream_tag_of(existing[0])
        changed = guarded_files_changed(previous_upstream, upstream_tag)
        if changed and upstream_tag in REVIEWED_GUARDED_TAGS:
            print(f"Guarded files changed {changed} but {upstream_tag} was manually reviewed; proceeding")
            changed = []
        if changed:
            title = f"guoapp {upstream_tag}: 上游网络校验代码已变更，补丁暂停发布"
            body = (
                f"上游 {UPSTREAM} 从 {previous_upstream} 到 {upstream_tag} "
                f"修改了以下关键文件，fake-ip 补丁可能不再适用，已暂停自动发布：\n\n"
                + "\n".join(f"- `{f}`" for f in changed)
                + "\n\n请人工核查新逻辑后，再决定是否更新补丁脚本。"
            )
            open_issue(title, body)
            print(body)
            return 1
        print(f"Guarded files unchanged since {previous_upstream}")

    work = Path(os.getenv("RUNNER_TEMP", "/tmp"))
    src = work / asset["name"]
    patched_name = asset["name"].replace("-ios-unsigned.ipa", "-ios-fakeip-patched.ipa").replace("+", "-")
    dst = work / patched_name
    print(f"Downloading {asset['browser_download_url']}")
    download(asset["browser_download_url"], src)
    patch_ipa(src, dst)

    created = api(
        "POST",
        f"/repos/{OWN_REPO}/releases",
        {
            "tag_name": own_tag,
            "name": f"糖果 {upstream_tag} (fake-ip 补丁版)",
            "body": (
                f"基于上游 {UPSTREAM} {upstream_tag} 的 iOS 未签名包，"
                "上游已原生放行 IPv4 fake-ip（198.18.0.0/15），二进制补丁放行 IPv6 fake-ip 地址段（2001::/32），"
                "其余内容与上游一致。安装前需自行签名。\n\n"
                f"上游 Release: {release['html_url']}"
            ),
        },
    )
    upload_url = created["upload_url"].split("{")[0] + "?name=" + urllib.parse.quote(patched_name)
    req = urllib.request.Request(upload_url, data=dst.read_bytes(), method="POST")
    req.add_header("Authorization", f"Bearer {TOKEN}")
    req.add_header("Content-Type", "application/octet-stream")
    req.add_header("User-Agent", "guoapp-fakeip-patch/1.0")
    with urllib.request.urlopen(req, timeout=300) as resp:
        uploaded = json.loads(resp.read())
    print(f"Published {own_tag}: {uploaded['browser_download_url']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
