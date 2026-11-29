"""Acquire pinned portable CMake/Ninja inputs for isolated Qt rebuilds; never execute them."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import urllib.parse
import urllib.request
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.native_rebuild import common

ROOT = common.ROOT
BASE = ROOT / "build/qt-native-compilation-20261124"
TOOLS = {
    "cmake": {"name": "cmake-4.3.2-windows-x86_64.zip", "size": 52961068,
              "sha256": "83d20c23f5c5f64b3b328785e35b23c532e33057a97ed6294acaca3781b78a01",
              "url": "https://github.com/Kitware/CMake/releases/download/v4.3.2/cmake-4.3.2-windows-x86_64.zip",
              "api": "https://api.github.com/repos/Kitware/CMake/releases/tags/v4.3.2", "tag": "v4.3.2",
              "prefix": "cmake-4.3.2-windows-x86_64/"},
    "ninja": {"name": "ninja-win.zip", "size": 291570,
              "sha256": "07fc8261b42b20e71d1720b39068c2e14ffcee6396b76fb7a795fb460b78dc65",
              "url": "https://github.com/ninja-build/ninja/releases/download/v1.13.2/ninja-win.zip",
              "api": "https://api.github.com/repos/ninja-build/ninja/releases/tags/v1.13.2", "tag": "v1.13.2",
              "prefix": ""},
}


def safe_url(value: str):
    parsed = urllib.parse.urlsplit(value)
    common.require(parsed.scheme == "https" and parsed.hostname in {
        "github.com", "api.github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"
    } and parsed.username is parsed.password is None and parsed.port in (None, 443) and not parsed.fragment,
        "Unapproved Qt tool input URL")
    return parsed


class Redirects(urllib.request.HTTPRedirectHandler):
    def __init__(self):
        super().__init__()
        self.hops = []

    def redirect_request(self, request, response, code, message, headers, newurl):
        parsed = safe_url(newurl)
        common.require(len(self.hops) < 4, "Too many Qt tool download redirects")
        self.hops.append({"status": code, "host": parsed.hostname, "path": parsed.path})
        return super().redirect_request(request, response, code, message, headers, newurl)


def fetch(url: str, maximum: int) -> tuple[bytes, list[dict]]:
    safe_url(url)
    redirect = Redirects()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), redirect)
    request = urllib.request.Request(url, headers={"User-Agent": "DupeZ-native-source-review", "Accept-Encoding": "identity"})
    with opener.open(request, timeout=30) as response:
        safe_url(response.url)
        common.require(response.status == 200, "Qt tool acquisition failed")
        data = response.read(maximum + 1)
    common.require(len(data) <= maximum, "Qt tool acquisition exceeds bound")
    return data, redirect.hops


def bytes_pin(path: Path, data: bytes) -> dict:
    return {"path": path.relative_to(ROOT).as_posix(), "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def capture(path: Path, size: int, sha256: str) -> bytes:
    with common.ordinary(path).open("rb") as stream:
        data = stream.read(size + 1)
    common.require(len(data) == size and hashlib.sha256(data).hexdigest() == sha256, "Pinned Qt tool bytes differ")
    return data


def archive_files(data: bytes, *, prefix: str) -> dict[str, bytes]:
    """Preflight every Windows path/type before materializing a fixed archive."""
    result, names, total = {}, set(), 0
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        members = archive.infolist()
        common.require(0 < len(members) < 30000, "Qt tool archive member count exceeds bound")
        for member in members:
            name = member.filename
            common.require(member.orig_filename == name and len(name) <= 512 and name.startswith(prefix)
                           and not any(char in name for char in '\\:<>"|?*%'), "Unsafe Qt tool archive name")
            parts = name.rstrip("/").split("/")
            common.require(all(part not in {"", ".", ".."} and not part.endswith((".", " "))
                               and not re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(?:\..*)?", part, re.I)
                               and not any(ord(char) < 32 for char in part) for part in parts), "Unsafe Qt tool archive path")
            key = name.rstrip("/").casefold()
            common.require(key not in names, "Duplicate Qt tool archive path")
            names.add(key)
            kind = stat.S_IFMT(member.external_attr >> 16)
            common.require(kind in ({0, stat.S_IFDIR} if member.is_dir() else {0, stat.S_IFREG})
                           and not member.flag_bits & 1 and not member.external_attr & 0x400, "Unsupported Qt tool archive type")
            total += member.file_size
            common.require(0 <= member.file_size <= 128 * 1024 * 1024 and total <= 512 * 1024 * 1024,
                           "Qt tool archive expansion exceeds bound")
        for member in members:
            if not member.is_dir():
                body = archive.read(member)
                common.require(len(body) == member.file_size, "Truncated Qt tool archive member")
                result[member.filename] = body
    return result


def write(path: Path, data: bytes) -> dict:
    common.ordinary(path, missing=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)
    return bytes_pin(path, data)


def verified_rows() -> list[dict]:
    """Reconstruct expected tool pins from the fixed upstream archive snapshots."""
    result = []
    for key, item in TOOLS.items():
        path = BASE / "inputs" / item["name"]
        data = capture(path, item["size"], item["sha256"])
        for relative, body in archive_files(data, prefix=item["prefix"]).items():
            result.append(bytes_pin(BASE / "tools" / key / relative, body))
    return result


def verify_tree(rows: list[dict]) -> None:
    actual = set()
    for path in common.ordinary(BASE / "tools").rglob("*"):
        common.ordinary(path)
        if path.is_file():
            actual.add(path.relative_to(ROOT).as_posix())
    common.require(actual == {row["path"] for row in rows}, "Qt tool tree contains missing or additional files")
    for row in rows:
        common.require(common.pin(ROOT / row["path"]) == row, "Qt tool tree bytes differ")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--acquire", action="store_true", help="Fetch only the fixed reviewed upstream tools")
    args = parser.parse_args()
    common.ordinary(BASE, missing=True).mkdir(parents=True, exist_ok=True)
    acquisitions = []
    for key, item in TOOLS.items():
        path = BASE / "inputs" / item["name"]
        if not path.exists():
            common.require(args.acquire, "Missing pinned tool archive; use --acquire for the reviewed download")
            api_raw, _ = fetch(item["api"], 4 * 1024 * 1024)
            metadata = json.loads(api_raw)
            common.require(metadata["tag_name"] == item["tag"] and not metadata["draft"] and not metadata["prerelease"],
                           "Upstream Qt tool release identity differs")
            assets = [asset for asset in metadata["assets"] if asset["name"] == item["name"]]
            common.require(len(assets) == 1 and assets[0]["size"] == item["size"]
                           and assets[0]["digest"] == "sha256:" + item["sha256"]
                           and assets[0]["browser_download_url"] == item["url"], "Upstream Qt tool asset pin differs")
            data, redirects = fetch(item["url"], item["size"])
            common.require(len(data) == item["size"] and hashlib.sha256(data).hexdigest() == item["sha256"], "Downloaded Qt tool bytes differ")
            write(path, data)
            api_pin = write(BASE / "inputs" / (key + "-release-api.json"), api_raw)
            acquisitions.append({"tool": key, "archive": bytes_pin(path, data), "api": api_pin,
                                 "url": item["url"], "tag": item["tag"], "redirects_without_query": redirects})
        data = capture(path, item["size"], item["sha256"])
        files = archive_files(data, prefix=item["prefix"])
        destination = common.ordinary(BASE / "tools" / key, missing=True)
        if not destination.exists():
            for relative, body in files.items():
                write(destination / relative, body)
    rows = verified_rows()
    verify_tree(rows)
    inventory = BASE / "tool-inventory.json"
    encoded = (json.dumps(rows, indent=2) + "\n").encode()
    if inventory.exists():
        common.require(inventory.read_bytes() == encoded, "Existing Qt tool inventory differs")
    else:
        write(inventory, encoded)
    record = {"schema": "dupez.qt-portable-build-tools.v1", "acquisitions": acquisitions,
              "inventory": bytes_pin(inventory, encoded), "files": len(rows),
              "notices": [row for row in rows if re.search(r"(?i)(license|copyright|copying)", row["path"])],
              "tools_executed": False, "global_installation_performed": False, "release_approval": False}
    if acquisitions:
        write(BASE / "tool-acquisition.json", (json.dumps(record, indent=2) + "\n").encode())
    print(json.dumps(record))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
