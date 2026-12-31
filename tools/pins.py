#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Which release of each source the published index is built from.

``pins.json`` names one entry per publication profile:

* ``omnipython`` is the release of the library repository (tag ``vX.Y.Z``)
  that supplies every package living there: omnipython, omnipython-desktop,
  bledev, midiports, the usb-* packages, and every board config and driver.
* ``palettes`` and ``pdwidgets`` are releases of those folders
  (``palettes-vX.Y.Z``, ``pdwidgets-vX.Y.Z``), which release on their own
  trains. When pinned, that tag's folder replaces the one in the
  ``omnipython`` checkout.
* ``pygraphics``, ``audioinstruments``, ``audioeffects`` and ``applibs`` are
  releases of repositories of their own. ``applibs`` comes from the apps
  repository: one package holding applibs.app, applibs.ui and every other library
  in its ``lib/``.
* ``audiocomponent`` and ``audiovorbis`` come from audiodsp. The first
  supplies the controls effects and instruments share. The second is the
  native Ogg Vorbis decoder, one build per architecture.
* The native modules (``pngio``, ``gifio`` and the rest of ``MODULE_PROFILES``)
  are released by omnipython-builds (tags ``<name>-vX.Y.Z``, folder
  ``modules/<name>``) or each by a repository of its own (tags ``vX.Y.Z``,
  the module at the root). To move one, change its ``repository``: the pinned
  omnipython-builds tag is still built from there until the new repository's
  first release replaces it.
* ``boards`` is a commit, not a release: a merge to the library repository's
  main branch that touched ``board_configs/`` or ``drivers/``. When pinned,
  that commit's two folders replace the ones in the ``omnipython`` checkout, so
  a board or driver is published when it merges, over the core of the last
  release. The next ``omnipython`` release clears the pin.
* ``adafruit`` is a release of Adafruit's CircuitPython library bundle (its
  tag is a date, ``YYYYMMDD``). ``tools/adafruit.py`` copies it to the
  ``adafruit/`` folder of the index, for omip on CircuitPython. A scheduled
  run records each new one.

A publication request names a profile, the repository it came from and the
tag (the commit, for ``boards``). ``apply`` checks them against ``pins.json``
and records it. ``record`` is ``apply`` plus a commit pushed to main, retried
against whatever else landed meanwhile; the workflow runs it the moment a
request arrives, before the request waits its turn to build, so a request that
GitHub later replaces in the queue is still in ``pins.json`` for the build
that replaces it.
``fetch`` checks the pinned sources out, ``lock`` writes the pinned tags into
the checkout's ``lib-lock.json`` for its builder (both take ``--pin
profile=ref`` to build other releases than the ones pinned, as the build of
older releases for ``tools/history.py`` does), ``verify`` checks a built
index has every package at the version pinned, and ``overlap`` checks that none
of its names is also one of micropython-lib's.

Standard library and git only.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from history import version_key

PINS = Path(__file__).resolve().parent.parent / "pins.json"

#: micropython-lib's index, whose names ours must not share.
UPSTREAM_INDEX = "https://micropython.org/pi/v2"

#: Profiles whose tag names a folder of the library repository.
FOLDER_PROFILES = ("palettes", "pdwidgets")

#: Packages whose index entries are their native modules from a release, and
#: the repository that releases the ones without a repository of their own,
#: tagging each ``<profile>-vX.Y.Z``.
MODULE_PROFILES = ("pngio", "gifio", "ttfio", "tsmux", "jpegio", "svgio", "pixelops", "qrio", "pymunk", "picotts")
BUILDS_REPOSITORY = "PyDevices/omnipython-builds"

#: The profile whose ref is a commit of the library repository, and the
#: folders that commit supplies over the pinned release.
BOARDS_PROFILE = "boards"
BOARDS_FOLDERS = ("board_configs", "drivers")
COMMIT = re.compile(r"^[0-9a-f]{40}$")

#: The profile that is Adafruit's bundle, copied to the index's adafruit/ folder.
ADAFRUIT_PROFILE = "adafruit"
DATE_TAG = re.compile(r"^[0-9]{8}$")

TAG = re.compile(r"^(?:[a-z][a-z0-9]*-)?v[0-9]+\.[0-9]+\.[0-9]+(?:(?:a|b|rc)[0-9]+|\.dev[0-9]+)?$")


def load() -> dict:
    return json.loads(PINS.read_text(encoding="utf-8"))


def save(pins: dict) -> None:
    PINS.write_text(json.dumps(pins, indent=2) + "\n", encoding="utf-8")


def apply(profile: str, repository: str, ref: str) -> None:
    pins = load()
    if profile not in pins:
        raise SystemExit(f"{profile!r} is not a profile in pins.json ({', '.join(pins)})")
    expected = pins[profile]["repository"]
    if repository != expected:
        raise SystemExit(f"profile {profile!r} comes from {expected}, not {repository}")
    if profile == BOARDS_PROFILE:
        if not COMMIT.match(ref):
            raise SystemExit(f"profile {profile!r} takes a full commit hash, not {ref!r}")
        pins[profile]["ref"] = ref
        save(pins)
        print(f"{profile} -> {ref}")
        return
    if profile == ADAFRUIT_PROFILE:
        if not DATE_TAG.match(ref):
            raise SystemExit(f"profile {profile!r} takes a bundle release tag, YYYYMMDD, not {ref!r}")
        pins[profile]["ref"] = ref
        save(pins)
        print(f"{profile} -> {ref}")
        return
    if not TAG.match(ref):
        raise SystemExit(f"{ref!r} is not a release tag (vX.Y.Z, optionally rcN, aN, bN or .devN)")
    shared = profile in MODULE_PROFILES and expected == BUILDS_REPOSITORY
    prefix = f"{profile}-" if profile in FOLDER_PROFILES or shared else ""
    if prefix and not ref.startswith(prefix):
        raise SystemExit(f"profile {profile!r} takes a tag starting {prefix!r}, not {ref!r}")
    if not prefix and not ref.startswith("v"):
        raise SystemExit(f"profile {profile!r} takes a plain vX.Y.Z tag, not {ref!r}")
    pins[profile]["ref"] = ref
    if profile == "omnipython" and pins.get(BOARDS_PROFILE, {}).get("ref"):
        # A release carries every board and driver merged before it.
        print(f"{BOARDS_PROFILE} {pins[BOARDS_PROFILE]['ref'][:12]} -> released with {ref}")
        pins[BOARDS_PROFILE]["ref"] = None
    save(pins)
    print(f"{profile} -> {ref}")


def _git(*args: str, cwd: Path | None = None) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, stdout=subprocess.DEVNULL)


def _message(profile: str, repository: str, ref: str) -> str:
    if profile == BOARDS_PROFILE:
        return f"Publish boards and drivers from {repository.split('/')[-1]} {ref[:12]}"
    if profile == ADAFRUIT_PROFILE:
        return f"Publish Adafruit's bundle {ref}"
    return f"Publish {repository.split('/')[-1]} {ref}"


def record(profile: str, repository: str, ref: str, remote: str = "origin", branch: str = "main", attempts: int = 6) -> None:
    """Record a request in pins.json and push the commit to ``remote``'s ``branch``.

    Meant for the workflow's own checkout: each attempt first sets the checkout
    to the remote's branch, so a push that lost a race to another request's
    commit starts again from the merged ``pins.json`` rather than conflicting.
    It refuses to start in a checkout with uncommitted changes.
    """
    root = PINS.parent
    if subprocess.run(["git", "status", "--porcelain"], cwd=root, check=True, capture_output=True, text=True).stdout.strip():
        raise SystemExit("record resets the checkout to the remote branch, and this one has uncommitted changes")
    identity = ["-c", "user.name=github-actions[bot]", "-c", "user.email=github-actions[bot]@users.noreply.github.com"]
    for attempt in range(1, attempts + 1):
        _git("fetch", "-q", remote, branch, cwd=root)
        _git("reset", "-q", "--hard", "FETCH_HEAD", cwd=root)
        apply(profile, repository, ref)
        _git("add", PINS.name, cwd=root)
        if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=root).returncode == 0:
            print(f"pins.json already records {profile} {ref}.")
            return
        _git(*identity, "commit", "-q", "-m", _message(profile, repository, ref), cwd=root)
        if subprocess.run(["git", "push", "-q", remote, f"HEAD:{branch}"], cwd=root).returncode == 0:
            print(f"recorded {profile} {ref}")
            return
        print(f"push lost a race (attempt {attempt}); starting again from {remote}/{branch}", file=sys.stderr)
        time.sleep(min(attempt, 3))
    raise SystemExit(f"could not push pins.json after {attempts} attempts")


def _fetch(repository: str, ref: str, destination: Path) -> None:
    destination.mkdir(parents=True)
    _git("init", "-q", cwd=destination)
    _git("fetch", "-q", "--depth", "1", f"https://github.com/{repository}.git", ref, cwd=destination)
    _git("-c", "advice.detachedHead=false", "checkout", "-q", "FETCH_HEAD", cwd=destination)


def with_pins(pins: dict, overrides: list[str]) -> dict:
    """pins with each ``profile=ref`` in overrides in place of the pinned ref.

    A release of omnipython given this way clears the boards commit, which
    sits over the pinned release only.
    """
    pins = json.loads(json.dumps(pins))
    for item in overrides:
        profile, _, ref = item.partition("=")
        if profile not in pins or not ref:
            raise SystemExit(f"--pin takes profile=ref with a profile in pins.json ({', '.join(pins)}), not {item!r}")
        pins[profile]["ref"] = ref
        if profile == "omnipython" and BOARDS_PROFILE in pins:
            pins[BOARDS_PROFILE]["ref"] = None
    return pins


def fetch(out: Path, root_ref: str | None, overrides: list[str] = ()) -> None:
    """Check out the library repository, then lay pinned folders over it."""
    pins = with_pins(load(), overrides)
    root = pins["omnipython"]
    ref = root_ref or root["ref"]
    if not ref:
        raise SystemExit("pins.json has no omnipython release yet; publish one first")
    if out.exists():
        shutil.rmtree(out)
    print(f"{root['repository']} @ {ref}")
    _fetch(root["repository"], ref, out)
    scratch = out.parent / (out.name + "-folders")
    boards = pins.get(BOARDS_PROFILE, {})
    if boards.get("ref") and not root_ref:
        board_ref = boards["ref"]
        print(f"  {', '.join(f'{name}/' for name in BOARDS_FOLDERS)} from {boards['repository']} @ {board_ref}")
        source = scratch / BOARDS_PROFILE
        _fetch(boards["repository"], board_ref, source)
        for name in BOARDS_FOLDERS:
            shutil.rmtree(out / name, ignore_errors=True)
            shutil.copytree(source / name, out / name, ignore=shutil.ignore_patterns(".git"))
    for name in FOLDER_PROFILES:
        pin = pins[name]
        if not pin["ref"]:
            continue
        folder_ref = pin["ref"]
        print(f"  {name}/ from {pin['repository']} @ {folder_ref}")
        source = scratch / name
        _fetch(pin["repository"], folder_ref, source)
        destination = _package_folder(out, name)
        shutil.rmtree(destination, ignore_errors=True)
        shutil.copytree(_package_folder(source, name), destination, ignore=shutil.ignore_patterns(".git"))
    shutil.rmtree(scratch, ignore_errors=True)


def _package_folder(checkout: Path, name: str) -> Path:
    """Where a checkout of the library repository keeps a folder package.

    Releases from 2026-11-02 on keep it under ``packages/``; earlier ones at the
    top. A pinned folder is read from wherever its tag keeps it and laid where
    the pinned release keeps it, which is where its builder looks.
    """
    nested = checkout / "packages" / name
    return nested if nested.is_dir() or (checkout / "packages").is_dir() else checkout / name


def _ref_version(ref: str) -> str:
    return ref.split("-v", 1)[-1].removeprefix("v")


def _module_source(name: str, pin: dict) -> tuple[str, str]:
    """The repository and folder a native module's pinned tag is in.

    The tag's form says which: ``<name>-vX.Y.Z`` is one of omnipython-builds',
    also after the pin names the module's own repository.
    """
    if pin["ref"].startswith(f"{name}-v"):
        return BUILDS_REPOSITORY, f"modules/{name}"
    return pin["repository"], "."


def lock(root: Path, overrides: list[str] = ()) -> None:
    """Write pinned tags into root/lib-lock.json without downgrading native packages."""
    pins = with_pins(load(), overrides)
    overridden = {item.partition("=")[0] for item in overrides}
    path = root / "lib-lock.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for name, entry in data["pinned"].items():
        pin = pins.get(name)
        if pin is None or not pin["ref"]:
            raise SystemExit(f"lib-lock.json pins {name!r}, which pins.json does not")
        # An explicit package or root override can select an older release
        # when building an archive. Normal publication can only move forward.
        archive_override = name in overridden or "omnipython" in overridden
        if entry.get("native") and pin["ref"] != entry["ref"] and not archive_override:
            pinned_version = version_key(_ref_version(pin["ref"]))
            locked_version = version_key(_ref_version(entry["ref"]))
            if pinned_version is None or locked_version is None or pinned_version <= locked_version:
                raise SystemExit(f"{name}: pins.json says {pin['ref']}, lib-lock.json says {entry['ref']}")
        if name in MODULE_PROFILES:
            # A root released before or after a move names the other place.
            if entry["repository"] not in (BUILDS_REPOSITORY, pin["repository"]):
                raise SystemExit(f"{name}: pins.json says {pin['repository']}, lib-lock.json says {entry['repository']}")
            entry["repository"], entry["native"] = _module_source(name, pin)
        elif pin["repository"] != entry["repository"]:
            # A root released before a package moved still names its old
            # repository: pins.json lists that as the package's "formerly".
            if entry["repository"] not in pin.get("formerly", ()):
                raise SystemExit(f"{name}: pins.json says {pin['repository']}, lib-lock.json says {entry['repository']}")
            entry["repository"] = pin["repository"]
        entry["ref"] = pin["ref"]
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _has_native_files(value: object) -> bool:
    if isinstance(value, dict):
        return any(_has_native_files(child) for child in value.values())
    return isinstance(value, list) and bool(value)


def verify(index: Path, root: Path | None = None) -> None:
    """Every pinned package is in the built index at the pinned version.

    With ``root``, a package that root's lib-lock.json doesn't name yet is
    skipped: a pin can land before the release whose lock first names it.
    """
    pins = load()
    named = None
    if root is not None:
        named = json.loads((root / "lib-lock.json").read_text(encoding="utf-8"))["pinned"]
    published = index / "package" / "py"
    bad = []
    for name, pin in pins.items():
        if name == "games":
            if not pin["ref"] and root is not None and (root / "GAMELIBS_REF").is_file():
                bad.append("games: pin the Gamekit release before publishing this OmniPython version")
            if pin["ref"]:
                want = _ref_version(pin["ref"])
                for package in ("gamelibs", "gamelibs-compat", "games"):
                    manifest = published / package / "latest.json"
                    got = json.loads(manifest.read_text(encoding="utf-8"))["version"] if manifest.is_file() else None
                    if got != want:
                        bad.append(f"{package}: index has {got}, games pin says {want}")
                    print(f"  {package} {got} from {pin['repository']} @ {pin['ref']}")
            continue
        special = name in (BOARDS_PROFILE, ADAFRUIT_PROFILE, "omnipython") or name in FOLDER_PROFILES
        if named is not None and not special and name not in named:
            print(f"  {name}: not in this root's lib-lock.json yet")
            continue
        if name == BOARDS_PROFILE:
            # A commit, not a version: its boards and drivers carry the
            # numbers of the release under them.
            if pin["ref"]:
                print(f"  boards and drivers from {pin['ref'][:12]}")
            continue
        if name == ADAFRUIT_PROFILE:
            copied = index / "adafruit" / "index.json"
            if not copied.is_file():
                bad.append(f"{name}: no adafruit/index.json")
                continue
            got = json.loads(copied.read_text(encoding="utf-8"))["bundle"]
            if got != pin["ref"]:
                bad.append(f"{name}: index has bundle {got}, pins.json says {pin['ref']}")
            print(f"  adafruit bundle {got}")
            continue
        if name in FOLDER_PROFILES or name == "omnipython":
            want = None
            if pin["ref"]:
                want = _ref_version(pin["ref"])
        else:
            want = _ref_version(pin["ref"])
        latest = published / name / "latest.json"
        if not latest.is_file():
            bad.append(f"{name}: not in the index")
            continue
        got = json.loads(latest.read_text(encoding="utf-8"))["version"]
        if named is not None and named.get(name, {}).get("native"):
            # A package with Python wrappers can omit native files from py.
            compiled = index / "package" / "6" / name / "latest.json"
            body = json.loads(compiled.read_text(encoding="utf-8")) if compiled.is_file() else {}
            if not _has_native_files(body.get("native_v2", body.get("native"))):
                bad.append(f"{name}: channel 6 omits the locked native asset set")
        if want is not None and got != want:
            bad.append(f"{name}: index has {got}, pins.json says {want}")
        print(f"  {name} {got}")
    if bad:
        raise SystemExit("\n".join(bad))
    print("the index matches pins.json")


def package_names(index: Path) -> set[str]:
    """Every package name a built index publishes, its untested index included."""
    names: set[str] = set()
    for path in (index / "index.json", index / "untested" / "index.json"):
        if path.is_file():
            names.update(p["name"] for p in json.loads(path.read_text(encoding="utf-8"))["packages"])
    return names


def verify_consumer(index: Path, root: Path) -> None:
    """Check that the completed index serves the exact Gamekit All Apps asks for."""
    request = root / "GAMELIBS_REF"
    if not request.is_file():
        return
    tag = request.read_text(encoding="utf-8").strip()
    if not tag.startswith("v") or not TAG.fullmatch(tag):
        raise SystemExit(f"{request}: expected a Gamekit release tag, got {tag!r}")
    version = _ref_version(tag)
    manifest = index / "package" / "py" / "gamelibs" / f"{version}.json"
    if not manifest.is_file() or json.loads(manifest.read_text(encoding="utf-8"))["version"] != version:
        raise SystemExit(f"gamelibs: the index is missing source version {version} required by All Apps")
    print(f"gamelibs {version}: source is available for All Apps")


def overlap(index: Path, upstream: str = UPSTREAM_INDEX) -> None:
    """No package here is named as one of micropython-lib's.

    omip looks here first, so a shared name would hide theirs. Failing to read
    their index only warns: their outage shouldn't hold up a release of ours.
    """
    url = f"{upstream.rstrip('/')}/index.json"
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            theirs = {p["name"] for p in json.loads(response.read())["packages"]}
    except (OSError, ValueError, KeyError) as exc:
        print(f"::warning::can't read {url}, so names weren't compared with micropython-lib's: {exc}")
        return
    ours = package_names(index)
    shared = sorted(ours & theirs)
    if shared:
        raise SystemExit(f"these package names are micropython-lib's too, and omip would hide theirs: {', '.join(shared)}")
    print(f"{len(ours)} package names here, {len(theirs)} in micropython-lib, none shared")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    a = commands.add_parser("apply", help="record a release in pins.json")
    a.add_argument("--profile", required=True)
    a.add_argument("--repository", required=True)
    a.add_argument("--ref", required=True)
    r = commands.add_parser("record", help="apply a request and push the commit to main, retrying when another request lands first")
    r.add_argument("--profile", required=True)
    r.add_argument("--repository", required=True)
    r.add_argument("--ref", required=True)
    f = commands.add_parser("fetch", help="check out the pinned sources")
    f.add_argument("--out", required=True, type=Path)
    f.add_argument("--root-ref", help="build the library repository at this ref instead of the pinned release (a test build)")
    f.add_argument("--pin", action="append", default=[], help="profile=ref, in place of the pinned ref")
    k = commands.add_parser("lock", help="write the pinned tags into a checkout's lib-lock.json")
    k.add_argument("root", type=Path)
    k.add_argument("--pin", action="append", default=[], help="profile=ref, in place of the pinned ref")
    v = commands.add_parser("verify", help="check a built index against pins.json")
    v.add_argument("index", type=Path)
    v.add_argument("--root", type=Path, help="the library checkout the index was built from; pins its lib-lock.json doesn't name are skipped")
    c = commands.add_parser("verify-consumer", help="check the completed index for the Games tag All Apps uses")
    c.add_argument("index", type=Path)
    c.add_argument("--root", type=Path, required=True)
    o = commands.add_parser("overlap", help="check a built index's names against micropython-lib's")
    o.add_argument("index", type=Path)
    o.add_argument("--upstream", default=UPSTREAM_INDEX)
    args = parser.parse_args()
    if args.command == "apply":
        apply(args.profile, args.repository, args.ref)
    elif args.command == "record":
        record(args.profile, args.repository, args.ref)
    elif args.command == "fetch":
        fetch(args.out, args.root_ref, args.pin)
    elif args.command == "lock":
        lock(args.root, args.pin)
    elif args.command == "verify-consumer":
        verify_consumer(args.index, args.root)
    elif args.command == "overlap":
        overlap(args.index, args.upstream)
    else:
        verify(args.index, args.root)


if __name__ == "__main__":
    sys.exit(main())
