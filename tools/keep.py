#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Keep the files the live index names, so an install that started before a publish can finish.

A package's JSON lists the hash of each file, and the file is fetched from
``file/<hash[:2]>/<hash>``. Each publish replaces the whole site, and the
package lists a reader already has (from a cache, or from an install already
under way) can name a file the new index no longer holds, so the install fails
with ``File not found``.

``keep`` is run on the built index before it is deployed. It reads the live
index, and copies into the new one every file the live package lists name that
the new index lacks. ``kept.json`` at the index's root records when each was
first kept, so a file survives every publish for a day and is then dropped:
the index grows by the files that changed in that day, not by every version
ever published.

Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

#: How long a file stays after the last index that listed it, in seconds.
KEEP_SECONDS = 24 * 60 * 60

LIVE_INDEX = "https://lib.omnipython.org"


def file_hash(data: bytes) -> str:
    """The name the index gives a file: the first eight hex digits of its sha256."""
    return hashlib.sha256(data).hexdigest()[:8]


def _get(url: str) -> bytes | None:
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            return response.read()
    except OSError:
        return None


def _live_hashes(live: str) -> set[str]:
    """Every file hash named by a package list of each channel in the live index: latest and every version it lists."""
    raw = _get(f"{live}/index.json")
    if raw is None:
        print("no live index to read, so nothing to keep")
        return set()
    urls = []
    for package in json.loads(raw)["packages"]:
        for channel, versions in package["versions"].items():
            urls.append(f"{live}/package/{channel}/{package['path']}/latest.json")
            urls.extend(f"{live}/package/{channel}/{package['path']}/{v}.json" for v in versions if v != package.get("version"))
    with ThreadPoolExecutor(max_workers=16) as pool:
        listed = list(pool.map(_get, urls))
    hashes = set()
    for url, raw in zip(urls, listed):
        if raw is None:
            print(f"::warning::can't read {url}")
            continue
        body = json.loads(raw)
        hashes.update(h for _, h in body.get("hashes", []))
        for builds in body.get("native_v2", {}).values():
            for representations in builds.values():
                for files in representations.values():
                    hashes.update(h for _, h in files)
    return hashes


def _live_kept(live: str) -> dict[str, int]:
    raw = _get(f"{live}/kept.json")
    return json.loads(raw) if raw else {}


def keep(index: Path, live: str, now: int | None = None) -> None:
    """Copy into `index` the files the live index at `live` (a URL) names and `index` lacks."""
    now = int(time.time()) if now is None else now
    wanted = {h: now for h in _live_hashes(live)}
    # Files kept before and not yet expired: two publishes inside a few minutes
    # must not lose the one before them.
    for digest, since in _live_kept(live).items():
        if now - since <= KEEP_SECONDS:
            wanted.setdefault(digest, since)
    missing = [h for h in wanted if not (index / "file" / h[:2] / h).is_file()]

    def fetch(digest: str) -> tuple[str, bytes | None]:
        return digest, _get(f"{live}/file/{digest[:2]}/{digest}")

    kept = {}
    with ThreadPoolExecutor(max_workers=16) as pool:
        for digest, data in pool.map(fetch, missing):
            if data is None or file_hash(data) != digest:
                print(f"::warning::can't keep {digest}: the live index doesn't serve it")
                continue
            target = index / "file" / digest[:2] / digest
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            kept[digest] = wanted[digest]
    (index / "kept.json").write_text(json.dumps(kept, sort_keys=True) + "\n", encoding="utf-8")
    print(f"kept {len(kept)} files the live index names that this one doesn't")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("index", type=Path, help="the built index")
    parser.add_argument("--live", default=LIVE_INDEX, help="URL of the index being replaced")
    args = parser.parse_args()
    keep(args.index, args.live.rstrip("/"))


if __name__ == "__main__":
    sys.exit(main())
