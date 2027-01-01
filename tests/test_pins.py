# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""tools/pins.py: applying a request to pins.json, and recording it on main.

Everything runs against throwaway git repositories; nothing is fetched.
"""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

spec = importlib.util.spec_from_file_location("pins", ROOT / "tools" / "pins.py")
pins = importlib.util.module_from_spec(spec)
sys.modules["pins"] = pins
spec.loader.exec_module(pins)

BOARDS = "1" * 40
BOARDS2 = "2" * 40
PINS = {
    "omnipython": {"repository": "PyDevices/omnipython", "ref": "v0.7.7rc1"},
    "boards": {"repository": "PyDevices/omnipython", "ref": None},
    "palettes": {"repository": "PyDevices/omnipython", "ref": "palettes-v0.0.15rc1"},
    "pdwidgets": {"repository": "PyDevices/omnipython", "ref": None},
    "pygraphics": {"repository": "PyDevices/pygraphics", "ref": "v0.1.0"},
    "pngio": {"repository": "PyDevices/omnipython-builds", "ref": "pngio-v0.1.0"},
    "gifio": {"repository": "PyDevices/omnipython-builds", "ref": "gifio-v0.1.0"},
    "ttfio": {"repository": "PyDevices/omnipython-builds", "ref": "ttfio-v0.1.0"},
    "tsmux": {"repository": "PyDevices/omnipython-builds", "ref": "tsmux-v0.1.0"},
    "jpegio": {"repository": "PyDevices/omnipython-builds", "ref": "jpegio-v0.1.0"},
    "svgio": {"repository": "PyDevices/omnipython-builds", "ref": "svgio-v0.1.0"},
    "pixelops": {"repository": "PyDevices/omnipython-builds", "ref": "pixelops-v0.1.0"},
    "qrio": {"repository": "PyDevices/omnipython-builds", "ref": "qrio-v0.1.0"},
    "picotts": {"repository": "PyDevices/omnipython-builds", "ref": "picotts-v0.1.0"},
    "pymunk": {"repository": "PyDevices/omnipython-builds", "ref": "pymunk-v0.1.0"},
    "adafruit": {"repository": "adafruit/Adafruit_CircuitPython_Bundle", "ref": "20261101"},
}


def git(directory, *args):
    return subprocess.run(["git", "-C", str(directory), *args], check=True, capture_output=True, text=True).stdout.strip()


class Checkout(unittest.TestCase):
    """A bare remote with pins.json on main, and clones of it."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.remote = self.dir / "remote.git"
        git(self.dir, "init", "-q", "--bare", "-b", "main", str(self.remote))
        seed = self.clone("seed")
        (seed / "pins.json").write_text(json.dumps(PINS, indent=2) + "\n")
        git(seed, "add", "pins.json")
        git(seed, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "pins")
        git(seed, "push", "-q", "origin", "HEAD:main")
        self.addCleanup(self.restore_pins_path)
        self.saved = pins.PINS

    def restore_pins_path(self):
        pins.PINS = self.saved

    def clone(self, name):
        path = self.dir / name
        git(self.dir, "clone", "-q", str(self.remote), str(path))
        return path

    def use(self, clone):
        pins.PINS = clone / "pins.json"

    def remote_pins(self):
        return json.loads(git(self.remote, "show", "main:pins.json"))


class Applying(Checkout):
    def test_a_release_sets_its_pin_and_clears_the_boards_pin(self):
        clone = self.clone("a")
        self.use(clone)
        pins.apply("boards", "PyDevices/omnipython", BOARDS)
        self.assertEqual(pins.load()["boards"]["ref"], BOARDS)
        pins.apply("omnipython", "PyDevices/omnipython", "v0.7.7")
        self.assertEqual(pins.load()["omnipython"]["ref"], "v0.7.7")
        self.assertIsNone(pins.load()["boards"]["ref"])

    def test_refuses_what_is_not_a_request(self):
        self.use(self.clone("a"))
        for args in (("boards", "PyDevices/omnipython", "v0.7.7"),
                     ("omnipython", "PyDevices/omnipython", BOARDS),
                     ("palettes", "PyDevices/omnipython", "v0.0.15"),
                     ("pygraphics", "PyDevices/omnipython", "v0.1.1"),
                     ("nothing", "PyDevices/omnipython", "v0.7.7"),
                     ("adafruit", "adafruit/Adafruit_CircuitPython_Bundle", "v0.7.7"),
                     ("adafruit", "PyDevices/omnipython", "20261110"),
                     ("omnipython", "PyDevices/omnipython", "20261110")):
            with self.assertRaises(SystemExit, msg=args):
                pins.apply(*args)

    def test_a_folder_release_pins_its_own_profile(self):
        self.use(self.clone("a"))
        pins.apply("pdwidgets", "PyDevices/omnipython", "pdwidgets-v0.1.0.dev1")
        self.assertEqual(pins.load()["pdwidgets"]["ref"], "pdwidgets-v0.1.0.dev1")

    def test_a_folder_profile_refuses_another_folders_tag(self):
        self.use(self.clone("a"))
        for args in (("pdwidgets", "PyDevices/omnipython", "palettes-v0.0.16"),
                     ("pdwidgets", "PyDevices/omnipython", "v0.1.0"),
                     ("omnipython", "PyDevices/omnipython", "pdwidgets-v0.1.0")):
            with self.assertRaises(SystemExit, msg=args):
                pins.apply(*args)

    def test_pngio_takes_its_own_prefixed_tag(self):
        self.use(self.clone("a"))
        pins.apply("pngio", "PyDevices/omnipython-builds", "pngio-v0.1.1.dev0")
        self.assertEqual(pins.load()["pngio"]["ref"], "pngio-v0.1.1.dev0")
        for args in (("pngio", "PyDevices/omnipython-builds", "v0.1.1"),
                     ("pngio", "PyDevices/omnipython-builds", "ttfio-v0.1.1"),
                     ("pygraphics", "PyDevices/pygraphics", "pngio-v0.1.1")):
            with self.assertRaises(SystemExit, msg=args):
                pins.apply(*args)

    def test_gifio_takes_its_own_prefixed_tag(self):
        self.use(self.clone("a"))
        pins.apply("gifio", "PyDevices/omnipython-builds", "gifio-v0.1.1.dev0")
        self.assertEqual(pins.load()["gifio"]["ref"], "gifio-v0.1.1.dev0")
        for args in (("gifio", "PyDevices/omnipython-builds", "v0.1.1"),
                     ("gifio", "PyDevices/omnipython-builds", "pngio-v0.1.1"),
                     ("pygraphics", "PyDevices/pygraphics", "gifio-v0.1.1")):
            with self.assertRaises(SystemExit, msg=args):
                pins.apply(*args)

    def test_ttfio_takes_its_own_prefixed_tag(self):
        self.use(self.clone("a"))
        pins.apply("ttfio", "PyDevices/omnipython-builds", "ttfio-v0.1.1.dev0")
        self.assertEqual(pins.load()["ttfio"]["ref"], "ttfio-v0.1.1.dev0")
        for args in (("ttfio", "PyDevices/omnipython-builds", "v0.1.1"),
                     ("ttfio", "PyDevices/omnipython-builds", "pngio-v0.1.1"),
                     ("pygraphics", "PyDevices/pygraphics", "ttfio-v0.1.1")):
            with self.assertRaises(SystemExit, msg=args):
                pins.apply(*args)

    def test_a_module_in_its_own_repository_takes_plain_tags(self):
        clone = self.clone("a")
        self.use(clone)
        data = pins.load()
        data["pngio"]["repository"] = "PyDevices/pngio"
        pins.save(data)
        for args in (("pngio", "PyDevices/omnipython-builds", "pngio-v0.1.2"),
                     ("pngio", "PyDevices/pngio", "pngio-v0.2.0"),
                     ("pngio", "PyDevices/gifio", "v0.2.0")):
            with self.assertRaises(SystemExit, msg=args):
                pins.apply(*args)
        pins.apply("pngio", "PyDevices/pngio", "v0.2.0")
        self.assertEqual(pins.load()["pngio"]["ref"], "v0.2.0")

    def test_picotts_takes_its_own_prefixed_tag(self):
        self.use(self.clone("a"))
        pins.apply("picotts", "PyDevices/omnipython-builds", "picotts-v0.1.1.dev0")
        self.assertEqual(pins.load()["picotts"]["ref"], "picotts-v0.1.1.dev0")
        for args in (("picotts", "PyDevices/omnipython-builds", "v0.1.1"),
                     ("picotts", "PyDevices/omnipython-builds", "ttfio-v0.1.1"),
                     ("picotts", "PyDevices/pygraphics", "picotts-v0.1.1"),
                     ("pygraphics", "PyDevices/pygraphics", "picotts-v0.1.1")):
            with self.assertRaises(SystemExit, msg=args):
                pins.apply(*args)

    def test_tsmux_takes_its_own_prefixed_tag(self):
        self.use(self.clone("a"))
        pins.apply("tsmux", "PyDevices/omnipython-builds", "tsmux-v0.1.1.dev0")
        self.assertEqual(pins.load()["tsmux"]["ref"], "tsmux-v0.1.1.dev0")
        for args in (("tsmux", "PyDevices/omnipython-builds", "v0.1.1"),
                     ("tsmux", "PyDevices/omnipython-builds", "pngio-v0.1.1"),
                     ("pygraphics", "PyDevices/pygraphics", "tsmux-v0.1.1")):
            with self.assertRaises(SystemExit, msg=args):
                pins.apply(*args)

    def test_jpegio_takes_its_own_prefixed_tag(self):
        self.use(self.clone("a"))
        pins.apply("jpegio", "PyDevices/omnipython-builds", "jpegio-v0.1.1.dev0")
        self.assertEqual(pins.load()["jpegio"]["ref"], "jpegio-v0.1.1.dev0")
        for args in (("jpegio", "PyDevices/omnipython-builds", "v0.1.1"),
                     ("jpegio", "PyDevices/omnipython-builds", "pngio-v0.1.1"),
                     ("pygraphics", "PyDevices/pygraphics", "jpegio-v0.1.1")):
            with self.assertRaises(SystemExit, msg=args):
                pins.apply(*args)

    def test_svgio_takes_its_own_prefixed_tag(self):
        self.use(self.clone("a"))
        pins.apply("svgio", "PyDevices/omnipython-builds", "svgio-v0.1.1.dev0")
        self.assertEqual(pins.load()["svgio"]["ref"], "svgio-v0.1.1.dev0")
        for args in (("svgio", "PyDevices/omnipython-builds", "v0.1.1"),
                     ("svgio", "PyDevices/omnipython-builds", "pngio-v0.1.1"),
                     ("pygraphics", "PyDevices/pygraphics", "svgio-v0.1.1")):
            with self.assertRaises(SystemExit, msg=args):
                pins.apply(*args)

    def test_pixelops_takes_its_own_prefixed_tag(self):
        self.use(self.clone("a"))
        pins.apply("pixelops", "PyDevices/omnipython-builds", "pixelops-v0.1.1.dev0")
        self.assertEqual(pins.load()["pixelops"]["ref"], "pixelops-v0.1.1.dev0")
        for args in (("pixelops", "PyDevices/omnipython-builds", "v0.1.1"),
                     ("pixelops", "PyDevices/omnipython-builds", "pngio-v0.1.1"),
                     ("pygraphics", "PyDevices/pygraphics", "pixelops-v0.1.1")):
            with self.assertRaises(SystemExit, msg=args):
                pins.apply(*args)

    def test_qrio_takes_its_own_prefixed_tag(self):
        self.use(self.clone("a"))
        pins.apply("qrio", "PyDevices/omnipython-builds", "qrio-v0.1.1.dev0")
        self.assertEqual(pins.load()["qrio"]["ref"], "qrio-v0.1.1.dev0")
        for args in (("qrio", "PyDevices/omnipython-builds", "v0.1.1"),
                     ("qrio", "PyDevices/omnipython-builds", "pngio-v0.1.1"),
                     ("pygraphics", "PyDevices/pygraphics", "qrio-v0.1.1")):
            with self.assertRaises(SystemExit, msg=args):
                pins.apply(*args)

    def test_pymunk_takes_its_own_prefixed_tag(self):
        self.use(self.clone("a"))
        pins.apply("pymunk", "PyDevices/omnipython-builds", "pymunk-v0.1.1.dev0")
        self.assertEqual(pins.load()["pymunk"]["ref"], "pymunk-v0.1.1.dev0")
        for args in (("pymunk", "PyDevices/omnipython-builds", "v0.1.1"),
                     ("pymunk", "PyDevices/omnipython-builds", "qrio-v0.1.1"),
                     ("pygraphics", "PyDevices/pygraphics", "pymunk-v0.1.1")):
            with self.assertRaises(SystemExit, msg=args):
                pins.apply(*args)

    def test_adafruits_bundle_takes_its_date_tag(self):
        self.use(self.clone("a"))
        pins.apply("adafruit", "adafruit/Adafruit_CircuitPython_Bundle", "20261110")
        self.assertEqual(pins.load()["adafruit"]["ref"], "20261110")
        self.assertEqual(pins._message("adafruit", "adafruit/Adafruit_CircuitPython_Bundle", "20261110"), "Publish Adafruit's bundle 20261110")


class Verifying(unittest.TestCase):
    """verify() checks a built index against pins.json, the copy of Adafruit's bundle included."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.saved = pins.PINS
        self.addCleanup(lambda: setattr(pins, "PINS", self.saved))
        pins.PINS = self.dir / "pins.json"
        pins.save({"pygraphics": {"repository": "PyDevices/pygraphics", "ref": "v0.1.0"},
                   "adafruit": {"repository": "adafruit/Adafruit_CircuitPython_Bundle", "ref": "20261110"}})
        self.index = self.dir / "index"
        latest = self.index / "package" / "py" / "pygraphics" / "latest.json"
        latest.parent.mkdir(parents=True)
        latest.write_text(json.dumps({"version": "0.1.0"}))

    def bundle(self, tag):
        (self.index / "adafruit").mkdir(exist_ok=True)
        (self.index / "adafruit" / "index.json").write_text(json.dumps({"bundle": tag, "packages": []}))

    def test_the_pinned_bundle_passes(self):
        self.bundle("20261110")
        with redirect_stdout(StringIO()) as out:
            pins.verify(self.index)
        self.assertIn("adafruit bundle 20261110", out.getvalue())

    def test_another_bundle_fails(self):
        self.bundle("20261101")
        with redirect_stdout(StringIO()), self.assertRaisesRegex(SystemExit, "bundle 20261101"):
            pins.verify(self.index)

    def test_a_prefixed_tag_is_checked_against_its_version(self):
        self.bundle("20261110")
        pins.save({**pins.load(), "pngio": {"repository": "PyDevices/omnipython-builds", "ref": "pngio-v0.1.0"}})
        with redirect_stdout(StringIO()), self.assertRaisesRegex(SystemExit, "pngio: not in the index"):
            pins.verify(self.index)
        latest = self.index / "package" / "py" / "pngio" / "latest.json"
        latest.parent.mkdir(parents=True)
        latest.write_text(json.dumps({"version": "0.1.0"}))
        with redirect_stdout(StringIO()) as out:
            pins.verify(self.index)
        self.assertIn("pngio 0.1.0", out.getvalue())

    def test_a_pin_the_root_does_not_name_yet_is_skipped(self):
        self.bundle("20261110")
        pins.save({**pins.load(), "audiocomponent": {"repository": "PyDevices/audiodsp", "ref": "v0.6.21rc4"}})
        root = self.dir / "src"
        root.mkdir()
        lock = {"pinned": {"pygraphics": {"repository": "PyDevices/pygraphics", "ref": "v0.1.0"}}}
        (root / "lib-lock.json").write_text(json.dumps(lock))
        with redirect_stdout(StringIO()) as out:
            pins.verify(self.index, root)
        self.assertIn("audiocomponent: not in this root's lib-lock.json yet", out.getvalue())
        lock["pinned"]["audiocomponent"] = {"repository": "PyDevices/audiodsp", "ref": "v0.6.21rc4"}
        (root / "lib-lock.json").write_text(json.dumps(lock))
        with redirect_stdout(StringIO()), self.assertRaisesRegex(SystemExit, "audiocomponent: not in the index"):
            pins.verify(self.index, root)

    def test_locked_native_package_requires_assets_in_the_current_index(self):
        self.bundle("20261110")
        pins.save({**pins.load(), "pngio": {"repository": "PyDevices/omnipython-builds", "ref": "pngio-v0.1.1"}})
        root = self.dir / "src"
        root.mkdir()
        (root / "lib-lock.json").write_text(json.dumps({"pinned": {
            "pygraphics": {"repository": "PyDevices/pygraphics", "ref": "v0.1.0"},
            "pngio": {"repository": "PyDevices/omnipython-builds", "ref": "pngio-v0.1.1", "native": "modules/pngio"},
        }}))
        latest = self.index / "package" / "py" / "pngio" / "latest.json"
        latest.parent.mkdir(parents=True)
        latest.write_text(json.dumps({"version": "0.1.1"}))
        with redirect_stdout(StringIO()), self.assertRaisesRegex(SystemExit, "pngio:.*native"):
            pins.verify(self.index, root)
        latest = self.index / "package" / "6" / "pngio" / "latest.json"
        latest.parent.mkdir(parents=True)
        latest.write_text(json.dumps({"version": "0.1.1", "native_v2": {"6.3": {"armv7m": {}}}}))
        with redirect_stdout(StringIO()), self.assertRaisesRegex(SystemExit, "pngio:.*native"):
            pins.verify(self.index, root)
        for field, assets in (
            ("native_v2", {"6.3": {"armv7m": {"A": [["pngio.mpy", "abcd"]]}}}),
            ("native", {"6.3": {"armv7m": [["pngio.mpy", "abcd"]]}}),
        ):
            latest.write_text(json.dumps({"version": "0.1.1", field: assets}))
            with redirect_stdout(StringIO()):
                pins.verify(self.index, root)

    def test_no_copy_fails(self):
        with redirect_stdout(StringIO()), self.assertRaisesRegex(SystemExit, "no adafruit/index.json"):
            pins.verify(self.index)

    def test_all_apps_requires_its_exact_gamekit_source_manifest(self):
        root = self.dir / "src"
        root.mkdir()
        pins.verify_consumer(self.index, root)
        (root / "GAMELIBS_REF").write_text("v0.11.0\n")
        package = self.index / "package" / "py" / "gamelibs"
        package.mkdir()
        (package / "latest.json").write_text('{"version":"0.11.1"}')
        with self.assertRaisesRegex(SystemExit, "missing source version 0.11.0"):
            pins.verify_consumer(self.index, root)
        (package / "0.11.0.json").write_text('{"version":"0.11.0"}')
        with redirect_stdout(StringIO()) as out:
            pins.verify_consumer(self.index, root)
        self.assertIn("gamelibs 0.11.0", out.getvalue())


class Recording(Checkout):
    def test_pushes_the_pin_to_the_remote(self):
        self.use(self.clone("a"))
        pins.record("palettes", "PyDevices/omnipython", "palettes-v0.0.14")
        self.assertEqual(self.remote_pins()["palettes"]["ref"], "palettes-v0.0.14")
        self.assertEqual(git(self.remote, "log", "-1", "--format=%s", "main"), "Publish omnipython palettes-v0.0.14")

    def test_boards_message_names_the_short_commit(self):
        self.use(self.clone("a"))
        pins.record("boards", "PyDevices/omnipython", BOARDS)
        self.assertEqual(git(self.remote, "log", "-1", "--format=%s", "main"),
                         "Publish boards and drivers from omnipython 111111111111")

    def test_the_same_request_twice_commits_once(self):
        self.use(self.clone("a"))
        pins.record("palettes", "PyDevices/omnipython", "palettes-v0.0.14")
        before = git(self.remote, "rev-parse", "main")
        pins.record("palettes", "PyDevices/omnipython", "palettes-v0.0.14")
        self.assertEqual(git(self.remote, "rev-parse", "main"), before)

    def test_a_request_recorded_after_a_stale_checkout_keeps_the_earlier_one(self):
        # The lost-release case: two runs check out main together, the release's
        # record lands first, and the boards request records from a checkout that
        # does not have it. Both must be in main afterwards.
        release, boards = self.clone("release"), self.clone("boards")
        self.use(release)
        pins.record("palettes", "PyDevices/omnipython", "palettes-v0.0.14")
        self.use(boards)  # still at the commit before the release
        pins.record("boards", "PyDevices/omnipython", BOARDS)
        final = self.remote_pins()
        self.assertEqual(final["palettes"]["ref"], "palettes-v0.0.14")
        self.assertEqual(final["boards"]["ref"], BOARDS)

    def test_a_push_that_loses_a_race_starts_again(self):
        mine, other = self.clone("mine"), self.clone("other")
        self.use(other)
        real_run = subprocess.run
        raced = []

        def run(cmd, *args, **kwargs):
            # Just before this run's first push, another run's commit lands.
            if cmd[:2] == ["git", "push"] and not raced:
                raced.append(True)
                pins.PINS = other / "pins.json"
                pins.record("pygraphics", "PyDevices/pygraphics", "v0.1.1")
                pins.PINS = mine / "pins.json"
            return real_run(cmd, *args, **kwargs)

        self.use(mine)
        original = pins.subprocess.run
        pins.subprocess.run = run
        original_sleep = pins.time.sleep
        pins.time.sleep = lambda seconds: None
        self.addCleanup(setattr, pins.subprocess, "run", original)
        self.addCleanup(setattr, pins.time, "sleep", original_sleep)
        pins.record("boards", "PyDevices/omnipython", BOARDS)
        self.assertTrue(raced)
        final = self.remote_pins()
        self.assertEqual(final["boards"]["ref"], BOARDS)
        self.assertEqual(final["pygraphics"]["ref"], "v0.1.1")

    def test_two_records_in_a_row_from_stale_checkouts(self):
        clones = [self.clone(f"c{i}") for i in range(3)]
        requests = [("palettes", "palettes-v0.0.14"), ("boards", BOARDS), ("pygraphics", "v0.1.1")]
        for clone, (profile, ref) in zip(clones, requests):
            self.use(clone)
            repo = "PyDevices/pygraphics" if profile == "pygraphics" else "PyDevices/omnipython"
            pins.record(profile, repo, ref)
        final = self.remote_pins()
        self.assertEqual(final["palettes"]["ref"], "palettes-v0.0.14")
        self.assertEqual(final["boards"]["ref"], BOARDS)
        self.assertEqual(final["pygraphics"]["ref"], "v0.1.1")

    def test_refuses_a_checkout_with_uncommitted_changes(self):
        clone = self.clone("a")
        self.use(clone)
        (clone / "pins.json").write_text("{}\n")
        with self.assertRaises(SystemExit):
            pins.record("boards", "PyDevices/omnipython", BOARDS)

    def test_record_cli_succeeds_when_importing_tools_writes_pycache(self):
        clone = self.clone("cli")
        shutil.copytree(
            ROOT / "tools",
            clone / "tools",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        gitignore = ROOT / ".gitignore"
        if gitignore.is_file():
            shutil.copy2(gitignore, clone / ".gitignore")
        git(clone, "add", ".")
        git(clone, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "tools")
        git(clone, "push", "-q", "origin", "HEAD:main")
        env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
        result = subprocess.run(
            [
                sys.executable,
                "tools/pins.py",
                "record",
                "--profile",
                "palettes",
                "--repository",
                "PyDevices/omnipython",
                "--ref",
                "palettes-v0.0.14",
            ],
            cwd=clone,
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(self.remote_pins()["palettes"]["ref"], "palettes-v0.0.14")

    def test_a_refused_request_pushes_nothing(self):
        self.use(self.clone("a"))
        before = git(self.remote, "rev-parse", "main")
        with self.assertRaises(SystemExit):
            pins.record("boards", "PyDevices/omnipython", "v0.7.7")
        self.assertEqual(git(self.remote, "rev-parse", "main"), before)


if __name__ == "__main__":
    unittest.main()


class Locking(unittest.TestCase):
    """lock() writes pins.json's tags into a root's lib-lock.json."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.saved = pins.PINS
        self.addCleanup(lambda: setattr(pins, "PINS", self.saved))
        pins.PINS = self.dir / "pins.json"

    def lock(self, pin, locked):
        pins.save({"audioinstruments": pin})
        root = self.dir / "root"
        root.mkdir()
        (root / "lib-lock.json").write_text(json.dumps({"pinned": {"audioinstruments": locked}}))
        pins.lock(root)
        return json.loads((root / "lib-lock.json").read_text())["pinned"]["audioinstruments"]

    def test_a_root_that_names_a_former_repository_is_locked_to_the_new_one(self):
        entry = self.lock(
            {"repository": "PyDevices/audioinstruments", "ref": "v0.5.0", "formerly": ["PyDevices/audiocomponents"]},
            {"repository": "PyDevices/audiocomponents", "ref": "v0.4.0"},
        )
        self.assertEqual(entry, {"repository": "PyDevices/audioinstruments", "ref": "v0.5.0"})

    def test_a_root_that_names_another_repository_is_refused(self):
        with self.assertRaises(SystemExit):
            self.lock(
                {"repository": "PyDevices/audioinstruments", "ref": "v0.5.0", "formerly": ["PyDevices/audiocomponents"]},
                {"repository": "PyDevices/somewhere-else", "ref": "v0.4.0"},
            )

    def test_conflicting_native_ref_is_refused_before_the_lock_is_written(self):
        pin = {"repository": "PyDevices/omnipython-builds", "ref": "pngio-v0.1.0"}
        locked = {"repository": "PyDevices/omnipython-builds", "ref": "pngio-v0.1.1", "native": "modules/pngio"}
        pins.save({"pngio": pin})
        root = self.dir / "root"
        root.mkdir()
        path = root / "lib-lock.json"
        original = json.dumps({"pinned": {"pngio": locked}})
        path.write_text(original)
        profiles = {
            "pngio": pin,
            "omnipython": {"repository": "PyDevices/omnipython", "ref": "v0.10.0"},
            "pygraphics": {"repository": "PyDevices/pygraphics", "ref": "v0.3.0"},
        }
        pins.save(profiles)
        for overrides in ((), ["pygraphics=v0.2.0"]):
            with self.assertRaisesRegex(SystemExit, "pngio.*pngio-v0.1.0.*pngio-v0.1.1"):
                pins.lock(root, overrides)
            self.assertEqual(path.read_text(), original)
        pins.lock(root, ["omnipython=v0.9.0"])
        self.assertEqual(json.loads(path.read_text())["pinned"]["pngio"]["ref"], "pngio-v0.1.0")

    def test_a_native_release_can_be_recorded_before_its_root(self):
        repository = "PyDevices/omnipython-builds"
        root = self.dir / "root"
        root.mkdir()
        path = root / "lib-lock.json"
        for root_ref, release in (
            ("pngio-v0.1.1", "pngio-v0.1.2"),
            ("pngio-v0.1.9", "pngio-v0.1.10rc1"),
            ("pngio-v0.1.2rc1", "pngio-v0.1.2"),
        ):
            with self.subTest(root_ref=root_ref, release=release):
                entry = {"repository": repository, "ref": root_ref, "native": "modules/pngio"}
                path.write_text(json.dumps({"pinned": {"pngio": entry}}))
                pins.save({"pngio": {"repository": repository, "ref": root_ref}})
                pins.apply("pngio", repository, release)
                pins.lock(root)
                self.assertEqual(json.loads(path.read_text())["pinned"]["pngio"], {**entry, "ref": release})

    def test_a_pin_given_on_the_command_line_wins(self):
        pins.save({"audioinstruments": {"repository": "PyDevices/audioinstruments", "ref": "v0.5.6.dev1"}})
        root = self.dir / "root"
        root.mkdir()
        (root / "lib-lock.json").write_text(json.dumps({"pinned": {"audioinstruments": {"repository": "PyDevices/audioinstruments", "ref": "v0.5.0"}}}))
        pins.lock(root, ["audioinstruments=v0.5.5"])
        self.assertEqual(json.loads((root / "lib-lock.json").read_text())["pinned"]["audioinstruments"]["ref"], "v0.5.5")
        self.assertEqual(pins.load()["audioinstruments"]["ref"], "v0.5.6.dev1", "pins.json is left as it was")


class ModuleRepositories(unittest.TestCase):
    """A native module's lib-lock.json entry follows its pinned tag."""

    OLD = {"repository": "PyDevices/omnipython-builds", "ref": "pngio-v0.1.1", "native": "modules/pngio"}
    NEW = {"repository": "PyDevices/pngio", "ref": "v0.2.0", "native": "."}

    def locked(self, ref, entry, repository="PyDevices/pngio", overrides=()):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "lib-lock.json").write_text(json.dumps({"pinned": {"pngio": entry}}))
            data = {"pngio": {"repository": repository, "ref": ref}}
            with unittest.mock.patch.object(pins, "load", return_value=data):
                pins.lock(root, list(overrides))
            return json.loads((root / "lib-lock.json").read_text())["pinned"]["pngio"]

    def test_a_release_of_its_own_repository_is_at_the_root(self):
        self.assertEqual(self.locked("v0.2.0", dict(self.OLD)), self.NEW)

    def test_the_old_tag_is_built_from_omnipython_builds_after_the_move(self):
        self.assertEqual(self.locked("pngio-v0.1.1", dict(self.OLD)), self.OLD)

    def test_an_older_release_can_be_built_over_a_newer_root(self):
        got = self.locked("v0.2.0", dict(self.NEW), overrides=["pngio=pngio-v0.1.1"])
        self.assertEqual(got, self.OLD)

    def test_a_root_that_names_a_third_repository_is_refused(self):
        with self.assertRaises(SystemExit):
            self.locked("v0.2.0", dict(self.OLD, repository="PyDevices/gifio"))


class Overrides(unittest.TestCase):
    """with_pins() puts --pin profile=ref in place of the pinned refs."""

    def test_an_omnipython_release_clears_the_boards_commit(self):
        given = dict(PINS, boards={"repository": "PyDevices/omnipython", "ref": BOARDS})
        got = pins.with_pins(given, ["omnipython=v0.9.0", "pygraphics=v0.3.0"])
        self.assertEqual(got["omnipython"]["ref"], "v0.9.0")
        self.assertEqual(got["pygraphics"]["ref"], "v0.3.0")
        self.assertIsNone(got["boards"]["ref"])
        self.assertEqual(given["boards"]["ref"], BOARDS, "the pins given are left as they were")

    def test_refuses_an_unknown_profile_or_no_ref(self):
        for item in ("nothing=v1.0.0", "pygraphics", "pygraphics="):
            with self.assertRaises(SystemExit):
                pins.with_pins(PINS, [item])


class FolderLayout(unittest.TestCase):
    """A pinned folder package is found under packages/ or at the top."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)

    def test_a_release_with_packages_keeps_the_folder_there(self):
        (self.dir / "packages" / "palettes").mkdir(parents=True)
        self.assertEqual(pins._package_folder(self.dir, "palettes"), self.dir / "packages" / "palettes")

    def test_a_release_with_packages_lays_a_missing_folder_there(self):
        (self.dir / "packages").mkdir()
        self.assertEqual(pins._package_folder(self.dir, "palettes"), self.dir / "packages" / "palettes")

    def test_an_older_release_keeps_it_at_the_top(self):
        (self.dir / "palettes").mkdir()
        self.assertEqual(pins._package_folder(self.dir, "palettes"), self.dir / "palettes")


class Overlap(unittest.TestCase):
    """overlap compares a built index with an upstream one, here a folder served from this machine."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.index = self.dir / "index"
        (self.index / "untested").mkdir(parents=True)
        (self.index / "index.json").write_text(json.dumps({"packages": [{"name": "bledev"}]}))
        (self.index / "untested" / "index.json").write_text(json.dumps({"packages": [{"name": "bledev"}, {"name": "gt911"}]}))
        self.upstream = self.dir / "upstream"
        self.upstream.mkdir()

    def theirs(self, *names):
        (self.upstream / "index.json").write_text(json.dumps({"packages": [{"name": n} for n in names]}))
        return self.upstream.as_uri()

    def test_no_shared_name_passes(self):
        with redirect_stdout(StringIO()) as out:
            pins.overlap(self.index, self.theirs("aioble", "sdcard"))
        self.assertIn("none shared", out.getvalue())

    def test_a_shared_name_fails_and_names_it(self):
        with self.assertRaisesRegex(SystemExit, "bledev"):
            pins.overlap(self.index, self.theirs("aioble", "bledev"))

    def test_a_name_only_on_the_untested_index_counts(self):
        with self.assertRaisesRegex(SystemExit, "gt911"):
            pins.overlap(self.index, self.theirs("gt911"))

    def test_an_unreadable_upstream_warns_and_passes(self):
        with redirect_stdout(StringIO()) as out:
            pins.overlap(self.index, (self.dir / "not-there").as_uri())
        self.assertIn("::warning::", out.getvalue())


FINAL = re.compile(r"\Av([0-9]+)\.([0-9]+)\.([0-9]+)\Z")


def games_trails(omnipython_ref, games_ref):
    """True when a final OmniPython pin is ahead of the Games pin.

    Games publishes first in a release, so Games ahead of OmniPython is the
    normal window between the two publishes. An OmniPython pre-release is not
    matched by Games at all.
    """
    omnipython = FINAL.match(omnipython_ref)
    if not omnipython:
        return False
    games = FINAL.match(games_ref)
    if not games:
        return True
    return tuple(map(int, games.groups())) < tuple(map(int, omnipython.groups()))


class ShippedPins(unittest.TestCase):
    def test_games_ref_keeps_up_with_a_final_omnipython_release(self):
        shipped = pins.load()
        omnipython_ref = shipped["omnipython"]["ref"]
        self.assertFalse(
            games_trails(omnipython_ref, shipped["games"]["ref"]),
            f"Publish Games {omnipython_ref} so games.ref in pins.json matches omnipython.ref.",
        )

    def test_games_may_lead_but_not_trail(self):
        self.assertFalse(games_trails("v0.11.0", "v0.11.0"))
        self.assertFalse(games_trails("v0.10.0", "v0.11.0"))
        self.assertFalse(games_trails("v0.11.1rc1", "v0.11.0"))
        self.assertFalse(games_trails("v0.11.1.dev4", "v0.11.0"))
        self.assertTrue(games_trails("v0.11.0", "v0.10.9"))
        self.assertTrue(games_trails("v0.11.0", "main"))

    def test_every_native_module_names_omnipython_builds_or_its_own_repository(self):
        data = json.loads((ROOT / "pins.json").read_text())
        for name in pins.MODULE_PROFILES:
            repository, ref = data[name]["repository"], data[name]["ref"]
            self.assertIn(repository, (pins.BUILDS_REPOSITORY, f"PyDevices/{name}"))
            if repository == pins.BUILDS_REPOSITORY:
                self.assertTrue(ref.startswith(f"{name}-v"), ref)

    def test_every_folder_profile_is_in_pins_json_with_a_matching_tag(self):
        shipped = json.loads((ROOT / "pins.json").read_text(encoding="utf-8"))
        for name in pins.FOLDER_PROFILES:
            self.assertIn(name, shipped)
            ref = shipped[name]["ref"]
            if ref:
                self.assertTrue(ref.startswith(f"{name}-v") and pins.TAG.match(ref), ref)
