#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""Build CircuitPython's mpy-cross for each tag given, from adafruit/circuitpython.

CircuitPython's ``.mpy`` files are its own, and change with its major version,
so the index has a channel for each major, compiled by that major's mpy-cross.
For each tag this clones the tag alone, without submodules (mpy-cross needs
none), builds ``mpy-cross/`` and keeps the program as
``<out>/<tag>/mpy-cross``. It checks that the program says it is the
CircuitPython it was built from.

    python tools/cp_mpy_cross.py --out cp-mpy-cross 10.3.2 11.0.0-beta.0
    python tools/cp_mpy_cross.py --list --out cp-mpy-cross 10.3.2 11.0.0-beta.0

``--list`` builds nothing: it prints the programs' paths joined by the path
separator, the form ``libbuild.py`` reads from ``$CP_MPY_CROSS``, and fails if
one is missing.

Needs git, make, a C compiler, and the ``huffman`` Python package, which the
build's translation step imports.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPOSITORY = "https://github.com/adafruit/circuitpython.git"


def program(out: Path, tag: str) -> Path:
    return out / tag / "mpy-cross"


def banner(path: Path) -> str:
    return subprocess.run([str(path), "--version"], check=True, capture_output=True, text=True).stdout.strip()


def check(path: Path, tag: str) -> None:
    """Fail unless the program at path says it's CircuitPython ``tag``'s."""
    said = banner(path)
    if not said.startswith(f"CircuitPython {tag} "):
        raise SystemExit(f"{path} says {said!r}, not CircuitPython {tag}")


def build(out: Path, tag: str, repository: str = REPOSITORY) -> Path:
    with tempfile.TemporaryDirectory(prefix="cp-mpy-cross-") as scratch:
        tree = Path(scratch) / "circuitpython"
        subprocess.run(["git", "clone", "--quiet", "--depth", "1", "--branch", tag, repository, str(tree)], check=True)
        subprocess.run(["make", "-C", str(tree / "mpy-cross"), f"-j{os.cpu_count() or 2}"], check=True)
        dest = program(out, tag)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(tree / "mpy-cross" / "build" / "mpy-cross", dest)
    check(dest, tag)
    print(f"{tag}: {banner(dest)}")
    return dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("tags", nargs="+", help="CircuitPython release tags, one for each major")
    parser.add_argument("--out", required=True, help="where each program goes, as <out>/<tag>/mpy-cross")
    parser.add_argument("--list", action="store_true", help="print the built programs' paths for $CP_MPY_CROSS, building nothing")
    parser.add_argument("--repository", default=REPOSITORY, help="the CircuitPython repository to clone (default: adafruit's)")
    args = parser.parse_args(argv)
    out = Path(args.out).resolve()
    if args.list:
        paths = [program(out, tag) for tag in args.tags]
        for tag, path in zip(args.tags, paths):
            check(path, tag)
        print(os.pathsep.join(str(path) for path in paths))
        return 0
    for tag in args.tags:
        build(out, tag, args.repository)
    return 0


if __name__ == "__main__":
    sys.exit(main())
