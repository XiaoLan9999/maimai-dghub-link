"""Dependency-free update checker for the DGHub plugin."""

import json
import re
import urllib.parse
import urllib.request


UPDATE_MANIFEST_URL = (
    "https://raw.githubusercontent.com/XiaoLan9999/"
    "maimai-dghub-link/main/latest.json"
)
RELEASE_PATH_PREFIX = "/XiaoLan9999/maimai-dghub-link/"
MAX_MANIFEST_BYTES = 64 * 1024
_VERSION_PATTERN = re.compile(r"^[0-9]+(?:\.[0-9]+){1,3}$")


def version_tuple(value):
    text = str(value or "").strip()
    if not _VERSION_PATTERN.fullmatch(text):
        raise ValueError("invalid version: {0}".format(text))
    parts = tuple(int(part) for part in text.split("."))
    return parts + (0,) * (4 - len(parts))


def fetch_update_manifest(url=UPDATE_MANIFEST_URL, timeout=4.0, opener=None):
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "Maimai-DGHub-Link-UpdateChecker"},
    )
    open_url = opener or urllib.request.urlopen
    with open_url(request, timeout=timeout) as response:
        payload = response.read(MAX_MANIFEST_BYTES + 1)
    if len(payload) > MAX_MANIFEST_BYTES:
        raise ValueError("update manifest is too large")
    manifest = json.loads(payload.decode("utf-8-sig"))
    if int(manifest.get("schema_version", 0)) != 1:
        raise ValueError("unsupported update manifest")
    plugin_version = str(manifest.get("plugin_version", "")).strip()
    bridge_version = str(manifest.get("bridge_version", "")).strip()
    version_tuple(plugin_version)
    version_tuple(bridge_version)
    release_url = str(manifest.get("release_url", "")).strip()
    parsed = urllib.parse.urlparse(release_url)
    if (
        parsed.scheme != "https"
        or parsed.hostname != "github.com"
        or not parsed.path.startswith(RELEASE_PATH_PREFIX)
    ):
        raise ValueError("invalid release URL")
    return {
        "plugin_version": plugin_version,
        "bridge_version": bridge_version,
        "release_url": release_url,
    }


def check_for_updates(current_version, opener=None):
    manifest = fetch_update_manifest(opener=opener)
    latest = manifest["plugin_version"]
    return {
        "state": (
            "update"
            if version_tuple(latest) > version_tuple(current_version)
            else "current"
        ),
        "current_version": str(current_version),
        "latest_version": latest,
        "bridge_version": manifest["bridge_version"],
        "release_url": manifest["release_url"],
    }
