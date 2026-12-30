#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Keep older package releases on the index.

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

Tagged apps pin applibs exactly. The bundle and its members keep every final
and the pre-releases and dev releases newer than the newest final.
``applibs-history.json`` remembers kept versions of members that leave the bundle.

A version the build made always wins over a copy of the same version from
elsewhere. The untested index under ``untested/`` is carried the same way, from
each source's own ``untested/``.

Every source must answer: a source that can't be read fails the build rather
than drop the releases only it still holds. ``--from`` takes a URL or a local
index folder, and comes in order of preference.

``--cache`` names a folder of files kept between runs. Files are named by their hash
and checked on every read, so a cached file can't be stale or wrong; the folder is
trimmed to the files a run used.

Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

LIVE_INDEX = "https://lib.omnipython.org"
UNTESTED_DIR = "untested"
APPLIBS_HISTORY = "applibs-history.json"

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
    return _sorted_versions(keep)


def _sorted_versions(versions) -> list[str]:
    return sorted(versions, key=lambda v: (version_key(v) is not None, version_key(v) or (), v))


def _base(source: str) -> str:
    """A source as a URL: a folder becomes a file: URL."""
    if "://" in source:
        return source.rstrip("/")
    return Path(source).resolve().as_uri()


#: How many files are read from a site at once. The live index answers 429 to sixteen.
WORKERS = 4
#: How long one URL will wait out 429/503 answers before giving up, and the longest single wait.
_BUSY_BUDGET = 600.0
_BUSY_MAX_WAIT = 120.0

_gate_lock = threading.Lock()
_not_before = 0.0


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _clock() -> float:
    return time.monotonic()


def _wait_for_gate() -> None:
    """Wait until the shared backoff gate lets another request through."""
    target = 0.0
    while True:
        with _gate_lock:
            until = _not_before
            now = _clock()
        if until <= max(now, target):
            return
        _sleep(until - max(now, target))
        target = until


def _push_gate(wait: float) -> bool:
    """Push the shared gate out by wait seconds; report whether it moved meaningfully."""
    global _not_before
    with _gate_lock:
        now = _clock()
        target = now + wait
        if target <= _not_before:
            return False
        announced = _not_before <= now or target > _not_before + 1.0
        _not_before = target
        return announced


def _get(url: str, tries: int = 6) -> bytes | None:
    """The body at url, or None when there's nothing there; other failures end the run after tries.

    A site that says it is busy (429 or 503) pauses every worker together: for
    as long as its Retry-After asks, or for twice as long each time, up to two
    minutes a wait and ten minutes for one URL.
    """
    failure: OSError | None = None
    other_attempts = 0
    busy_attempts = 0
    busy_waited = 0.0
    while True:
        if not url.startswith("file:"):
            _wait_for_gate()
        try:
            with urllib.request.urlopen(url, timeout=60) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            failure = exc
            if exc.code in (429, 503):
                wait = float(2**busy_attempts)
                retry_after = exc.headers.get("Retry-After", "") if exc.headers else ""
                if retry_after.strip().isdigit():
                    wait = max(wait, float(retry_after))
                wait = min(wait, _BUSY_MAX_WAIT)
                busy_attempts += 1
                if busy_waited + wait > _BUSY_BUDGET:
                    break
                busy_waited += wait
                if _push_gate(wait):
                    print(f"history: {url} answered {exc.code}; every request waits {wait:g} s", flush=True)
                continue
        except urllib.error.URLError as exc:
            if url.startswith("file:"):
                return None
            failure = exc
        except OSError as exc:
            failure = exc
        other_attempts += 1
        if other_attempts >= tries:
            break
        _sleep(min(float(2 ** (other_attempts - 1)), 60.0))
    raise SystemExit(f"can't read {url}: {failure}")


def _hashes(body: dict) -> set[str]:
    """Every file hash a package JSON names, its native builds' included."""
    found = {short for _path, short in body.get("hashes", ())}
    for builds in body.get("native", {}).values():
        for files in builds.values():
            found.update(short for _path, short in files)
    for builds in body.get("native_v2", {}).values():
        for representations in builds.values():
            for files in representations.values():
                found.update(short for _path, short in files)
    return found


def _read_packages(base: str) -> dict[str, dict]:
    raw = _get(f"{base}/index.json")
    if raw is None:
        raise SystemExit(f"{base}/index.json isn't there, and the releases only it holds would be lost")
    return {package["name"]: package for package in json.loads(raw)["packages"]}


def _applibs_versions(base: str, packages: dict[str, dict]) -> Iterator[tuple[str, str, str]]:
    """Yield (folder, channel, version) for the bundle and each exact member."""
    raw = _get(f"{base}/{APPLIBS_HISTORY}")
    archived = json.loads(raw) if raw is not None else {}
    for folder, channels in archived.items():
        for channel, versions in channels.items():
            for version in versions:
                yield folder, channel, version

    bundle = packages.get("applibs")
    if bundle is None:
        return
    folder = bundle.get("path", "applibs")
    for channel, versions in bundle["versions"].items():
        for version in versions:
            if version in archived.get(folder, {}).get(channel, ()):
                continue
            url = f"{base}/package/{channel}/{folder}/{version}.json"
            raw = _get(url)
            if raw is None:
                raise SystemExit(f"{url} isn't there, though its index.json lists that version")
            yield folder, channel, version
            for name, wanted in json.loads(raw).get("deps", ()):
                # Older bundles named their members with "latest".
                member_version = version if wanted == "latest" else wanted
                member = packages.get(name)
                if member is not None and member_version in member["versions"].get(channel, ()):
                    yield member.get("path", name), channel, member_version


def _expired_applibs(archive: dict[str, dict[str, dict[str, str]]]) -> set[str]:
    """App release versions that belong to a series with a final."""
    newest_final = max(
        (
            version_key(version)
            for versions in archive.get("applibs", {}).values()
            for version in versions
            if kind(version) == "final"
        ),
        default=None,
    )
    if newest_final is None:
        return set()
    return {
        version
        for channels in archive.values()
        for versions in channels.values()
        for version in versions
        if kind(version) in ("pre", "dev") and version_key(version) <= newest_final
    }


def _cached(cache: Path | None, short: str) -> bytes | None:
    """A file kept from an earlier run, if it is there and still hashes as its name says."""
    if cache is None:
        return None
    try:
        data = (cache / short[:2] / short).read_bytes()
    except FileNotFoundError:
        return None
    return data if hashlib.sha256(data).hexdigest().startswith(short) else None


def carry_one(index: Path, sources: list[str], cache: Path | None = None, used: set[str] | None = None) -> int:
    """Carry the kept versions from sources (URLs) into one index folder. Returns how many it copied.

    With a cache folder, a file is read from there before the network, and every file
    fetched is stored there once its hash checks. A file's name is its hash, so a cached
    file is never stale; one that no longer hashes as named is fetched again.
    ``used`` collects the hashes this run needed, for ``prune``.
    """
    path = index / "index.json"
    built = json.loads(path.read_text(encoding="utf-8"))
    listed = [(base, _read_packages(base)) for base in sources]
    built_packages = {entry["name"]: entry for entry in built["packages"]}
    built_base = index.resolve().as_uri()
    built_manifests = list((index / "package").rglob("*.json"))
    # A pre-transition publisher can still run from the old index pins.
    retire_legacy = any("native_v2" in json.loads(manifest.read_text(encoding="utf-8")) for manifest in built_manifests)
    archive: dict[str, dict[str, dict[str, str]]] = {}
    wanted: dict[Path, str] = {}
    for base, packages in [(built_base, built_packages), *listed]:
        for folder, channel, version in _applibs_versions(base, packages):
            archive.setdefault(folder, {}).setdefault(channel, {}).setdefault(version, base)

    expired = _expired_applibs(archive)
    releases: dict[str, dict[str, list[str]]] = {}
    for folder, channels in archive.items():
        for channel, versions in channels.items():
            kept = _sorted_versions(versions.keys() - expired)
            if kept:
                releases.setdefault(folder, {})[channel] = kept
            for version in kept:
                base = versions[version]
                if base != built_base:
                    relative = f"package/{channel}/{folder}/{version}.json"
                    wanted[index / relative] = f"{base}/{relative}"

    for entry in built["packages"]:
        name = entry["name"]
        folder = entry.get("path", name)
        kept_applibs = releases.get(folder, {})
        for channel, have in entry["versions"].items():
            offered: dict[str, str | None] = {version: None for version in have}
            for base, packages in listed:
                other = packages.get(name)
                if other is not None:
                    for version in other.get("versions", {}).get(channel, ()):
                        offered.setdefault(version, base)
            archived = archive.get(folder, {}).get(channel, {})
            # An expired app version cannot come back through ordinary history.
            eligible = [version for version in offered if version not in archived or version not in expired]
            keep = chosen(eligible, entry["version"])
            if name in ("gamelibs", "gamelibs-compat", "games") or name.startswith("game-"):
                # An All Apps build names an exact gamelibs source release.
                keep = _sorted_versions(set(keep).union(eligible))
            if channel in kept_applibs:
                keep = _sorted_versions(set(keep).union(kept_applibs[channel]))
            for version in keep:
                relative = f"package/{channel}/{folder}/{version}.json"
                if version in have:
                    wanted.pop(index / relative, None)
                    continue
                base = offered.get(version)
                if base is not None:
                    wanted[index / relative] = f"{base}/{relative}"
            entry["versions"][channel] = keep
        for channel, kept in kept_applibs.items():
            entry["versions"].setdefault(channel, kept)

    def fetch_json(item: tuple[str, Path]) -> tuple[str, Path, bytes | None]:
        target, url = item
        return url, target, _get(url)

    files: dict[str, str] = {}
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for url, target, raw in pool.map(fetch_json, wanted.items()):
            if raw is None:
                raise SystemExit(f"{url} isn't there, though its index.json lists that version")
            target.parent.mkdir(parents=True, exist_ok=True)
            body = json.loads(raw)
            if retire_legacy and body.get("native"):
                body["native"] = {}
                raw = (json.dumps(body) + "\n").encode()
            target.write_bytes(raw)
            base = url.split("/package/", 1)[0]
            for short in _hashes(body):
                if not (index / "file" / short[:2] / short).is_file():
                    files.setdefault(short, base)

    def fetch_file(item: tuple[str, str]) -> tuple[str, str, bytes | None, bool]:
        short, base = item
        data = _cached(cache, short)
        if data is not None:
            return short, base, data, True
        return short, base, _get(f"{base}/file/{short[:2]}/{short}"), False

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for short, base, data, from_cache in pool.map(fetch_file, files.items()):
            if data is None or not hashlib.sha256(data).hexdigest().startswith(short):
                raise SystemExit(f"{base}/file/{short[:2]}/{short} isn't served as its hash says")
            target = index / "file" / short[:2] / short
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            if cache is not None and not from_cache:
                (cache / short[:2]).mkdir(parents=True, exist_ok=True)
                (cache / short[:2] / short).write_bytes(data)
    if used is not None:
        used.update(files)
    # Built and retained manifests can also be served by their direct URLs.
    if retire_legacy:
        for manifest in built_manifests:
            body = json.loads(manifest.read_text(encoding="utf-8"))
            if body.get("native"):
                body["native"] = {}
                manifest.write_text(json.dumps(body) + "\n", encoding="utf-8")
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(built, handle, indent=2)
        handle.write("\n")
    if releases:
        (index / APPLIBS_HISTORY).write_text(json.dumps(releases, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{index}: {len(wanted)} older releases kept, with {len(files)} files only they use")
    return len(wanted)


def prune(cache: Path, used: set[str]) -> int:
    """Delete the cached files this run didn't need, so the cache doesn't grow with every release."""
    gone = 0
    for path in cache.glob("??/*"):
        if path.name not in used:
            path.unlink()
            gone += 1
    return gone


def carry(index: Path, sources: list[str], cache: Path | None = None) -> None:
    """Carry the kept versions into index, and into its untested index when it has one."""
    bases = [_base(source) for source in sources]
    used: set[str] = set()
    carry_one(index, bases, cache, used)
    if (index / UNTESTED_DIR / "index.json").is_file():
        carry_one(index / UNTESTED_DIR, [f"{base}/{UNTESTED_DIR}" for base in bases], cache, used)
    if cache is not None:
        print(f"{cache}: {len(used)} files in use, {prune(cache, used)} dropped")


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
    c.add_argument(
        "--cache",
        type=Path,
        help="a folder of files kept from earlier runs, read before the network and filled as files arrive",
    )
    args = parser.parse_args()
    carry(args.index, args.sources or [LIVE_INDEX], args.cache)


if __name__ == "__main__":
    sys.exit(main())
