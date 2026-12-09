#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Keep each package's newest final, pre-release and dev release on the index.

The build makes each package at one version, the release ``pins.json`` names,
and that is what ``latest.json`` holds: what ``mip``, ``mpremote`` and ``omip``'s
``install`` take. ``carry`` runs on the built index before it is deployed. For
each package and channel it reads the versions the index being replaced lists
(and any other index given), and keeps the newest of each kind:

* a final release (``0.9.0``, ``0.9.0.post1``),
* a pre-release (``0.9.1a1``, ``0.9.1b1``, ``0.9.1rc1``),
* a dev release (``0.9.1.dev8``).

Each kept version's ``package/<channel>/<name>/<version>.json`` is copied in
with the files it names, and ``index.json`` lists it under ``versions``. So
``omip.outdated()`` and ``omip.update()`` still find a final release after a dev
release is published, and a newer release of a kind replaces the one before.

A version the build made always wins over a copy of the same version from
elsewhere. The untested index under ``untested/`` is carried the same way, from
each source's own ``untested/``.

Every source must answer: a source that can't be read fails the build rather
than drop the releases only it still holds. ``--from`` takes a URL or a local
index folder, and comes in order of preference.

Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

LIVE_INDEX = "https://lib.omnipython.org"
UNTESTED_DIR = "untested"

# Where a pre-release sorts among the releases of one version, as omip sorts them.
_PRE = (("rc", 3), ("a", 1), ("b", 2))


def version_key(text: str) -> tuple | None:
    """A key that sorts versions as omip's ``_version_key`` does; None for text that isn't one."""
    release: list[int] = []
    pre = None
    post = -1
    dev = None
    for part in text.split("."):
        if part.startswith("dev") and part[3:].isdigit() and release:
            dev = int(part[3:])
            continue
        if part.startswith("post") and part[4:].isdigit() and release:
            post = int(part[4:])
            continue
        digits = 0
        while digits < len(part) and part[digits].isdigit():
            digits += 1
        if not digits or pre is not None or post >= 0 or dev is not None:
            return None
        release.append(int(part[:digits]))
        tail = part[digits:]
        if tail:
            for tag, rank in _PRE:
                if tail.startswith(tag) and tail[len(tag) :].isdigit():
                    pre = (rank, int(tail[len(tag) :]))
                    break
            else:
                return None
    while len(release) > 1 and release[-1] == 0:
        release.pop()
    if pre is None:
        pre = (0, 0) if dev is not None and post < 0 else (4, 0)
    return tuple(release), pre, post, (1 << 30) if dev is None else dev


def kind(text: str) -> str | None:
    """``"final"``, ``"pre"`` (aN, bN, rcN) or ``"dev"`` (any .devN); None for text that isn't a version."""
    key = version_key(text)
    if key is None:
        return None
    if key[3] != 1 << 30:
        return "dev"
    return "final" if key[1][0] == 4 else "pre"


def chosen(versions, latest: str) -> list[str]:
    """The versions to keep, oldest first: the newest of each kind, and latest whatever it is."""
    best: dict[str, str] = {}
    for version in versions:
        this = kind(version)
        if this and (this not in best or version_key(version) > version_key(best[this])):
            best[this] = version
    keep = set(best.values()) | {latest}
    return sorted(keep, key=lambda v: (version_key(v) is not None, version_key(v) or ()))


def _base(source: str) -> str:
    """A source as a URL: a folder becomes a file: URL."""
    if "://" in source:
        return source.rstrip("/")
    return Path(source).resolve().as_uri()


#: How many files are read from a site at once. The live index answers 429 to sixteen.
WORKERS = 4


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _get(url: str, tries: int = 6) -> bytes | None:
    """The body at url, or None when there's nothing there; other failures end the run after tries.

    A site that says it is busy (429 or 503) is waited out: for as long as its
    Retry-After asks, or for twice as long each time, up to a minute.
    """
    failure: OSError | None = None
    for attempt in range(tries):
        wait = float(2**attempt)
        try:
            with urllib.request.urlopen(url, timeout=60) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            failure = exc
            if exc.code in (429, 503):
                retry_after = exc.headers.get("Retry-After", "") if exc.headers else ""
                if retry_after.strip().isdigit():
                    wait = max(wait, float(retry_after))
        except urllib.error.URLError as exc:
            if url.startswith("file:"):
                return None
            failure = exc
        except OSError as exc:
            failure = exc
        if attempt + 1 < tries:
            _sleep(min(wait, 60.0))
    raise SystemExit(f"can't read {url}: {failure}")


def _hashes(body: dict) -> set[str]:
    """Every file hash a package JSON names, its native builds' included."""
    found = {short for _path, short in body.get("hashes", ())}
    for builds in body.get("native", {}).values():
        for files in builds.values():
            found.update(short for _path, short in files)
    return found


def _read_packages(base: str) -> dict[str, dict]:
    raw = _get(f"{base}/index.json")
    if raw is None:
        raise SystemExit(f"{base}/index.json isn't there, and the releases only it holds would be lost")
    return {package["name"]: package for package in json.loads(raw)["packages"]}


def carry_one(index: Path, sources: list[str]) -> int:
    """Carry the kept versions from sources (URLs) into one index folder. Returns how many it copied."""
    path = index / "index.json"
    built = json.loads(path.read_text(encoding="utf-8"))
    listed = [(base, _read_packages(base)) for base in sources]
    wanted: list[tuple[str, Path]] = []
    for entry in built["packages"]:
        name = entry["name"]
        folder = entry.get("path", name)
        for channel, have in entry["versions"].items():
            offered: dict[str, str | None] = {version: None for version in have}
            for base, packages in listed:
                other = packages.get(name)
                if other is not None:
                    for version in other.get("versions", {}).get(channel, ()):
                        offered.setdefault(version, base)
            keep = chosen(offered, entry["version"])
            for version in keep:
                base = offered[version]
                if base is not None:
                    relative = f"package/{channel}/{folder}/{version}.json"
                    wanted.append((f"{base}/{relative}", index / relative))
            entry["versions"][channel] = keep

    def fetch_json(item: tuple[str, Path]) -> tuple[str, Path, bytes | None]:
        url, target = item
        return url, target, _get(url)

    files: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for url, target, raw in pool.map(fetch_json, wanted):
            if raw is None:
                raise SystemExit(f"{url} isn't there, though its index.json lists that version")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
            base = url.split("/package/", 1)[0]
            for short in _hashes(json.loads(raw)):
                if not (index / "file" / short[:2] / short).is_file():
                    files.setdefault(short, base)

    def fetch_file(item: tuple[str, str]) -> tuple[str, str, bytes | None]:
        short, base = item
        return short, base, _get(f"{base}/file/{short[:2]}/{short}")

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for short, base, data in pool.map(fetch_file, files.items()):
            if data is None or not hashlib.sha256(data).hexdigest().startswith(short):
                raise SystemExit(f"{base}/file/{short[:2]}/{short} isn't served as its hash says")
            target = index / "file" / short[:2] / short
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(built, handle, indent=2)
        handle.write("\n")
    print(f"{index}: {len(wanted)} older releases kept, with {len(files)} files only they use")
    return len(wanted)


def carry(index: Path, sources: list[str]) -> None:
    """Carry the kept versions into index, and into its untested index when it has one."""
    bases = [_base(source) for source in sources]
    carry_one(index, bases)
    if (index / UNTESTED_DIR / "index.json").is_file():
        carry_one(index / UNTESTED_DIR, [f"{base}/{UNTESTED_DIR}" for base in bases])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    c = commands.add_parser("carry", help="add the kept older releases to a built index")
    c.add_argument("index", type=Path, help="the built index")
    c.add_argument(
        "--from",
        dest="sources",
        action="append",
        help=f"an index to carry releases from, a URL or a folder, in order of preference (default {LIVE_INDEX})",
    )
    args = parser.parse_args()
    carry(args.index, args.sources or [LIVE_INDEX])


if __name__ == "__main__":
    sys.exit(main())
