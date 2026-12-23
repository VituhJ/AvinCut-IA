"""Consulta apenas os instaladores publicados no repositório oficial."""
import json
import re
from urllib.request import Request, urlopen

from packaging.version import Version

from .. import __version__

REPOSITORY = "VituhJ/AvinCut-IA"
RELEASES = f"https://github.com/{REPOSITORY}/releases"
TAG = re.compile(r"v?(\d+\.\d+\.\d+(?:-(?:alpha|beta|rc)(?:\.?(?:\d+))?)?)")


def newer_installer(releases: list, installed: str) -> tuple[str, str] | None:
    best = Version(installed)
    result = None
    for release in releases:
        tag = release.get("tag_name", "")
        match = TAG.fullmatch(tag)
        if release.get("draft") or not match:
            continue
        version = match[1]
        candidate = Version(version)
        if candidate <= best:
            continue
        name = f"AvinCut-IA-{version}-Setup.exe"
        url = f"{RELEASES}/download/{tag}/{name}"
        if any(asset.get("state") == "uploaded" and asset.get("size", 0) > 0
               and asset.get("name") == name and asset.get("browser_download_url") == url
               for asset in release.get("assets", [])):
            best, result = candidate, (version, url)
    return result


def check() -> tuple[str, str] | None:
    request = Request(f"https://api.github.com/repos/{REPOSITORY}/releases?per_page=100",
                      headers={"Accept": "application/vnd.github+json", "User-Agent": "AvinCut-IA"})
    with urlopen(request, timeout=8) as response:
        releases = json.load(response)
    return newer_installer(releases, __version__)
