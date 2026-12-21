# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""tools/keep.py: a new index still serves the files the live one names.

The live index and the new one are folders read through file: URLs; nothing is fetched.
"""

import importlib.util
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

spec = importlib.util.spec_from_file_location("keep", ROOT / "tools" / "keep.py")
keep = importlib.util.module_from_spec(spec)
sys.modules["keep"] = keep
spec.loader.exec_module(keep)


def write_index(root, packages):
    """Write an index whose packages map name -> {"py": {file: bytes}}; return nothing."""
    listed = []
    for name, channels in packages.items():
        listed.append({"name": name, "path": name, "versions": {c: ["1"] for c in channels}})
        for channel, files in channels.items():
            hashes = []
            for path, data in files.items():
                digest = keep.file_hash(data)
                target = root / "file" / digest[:2] / digest
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                hashes.append([path, digest])
            folder = root / "package" / channel / name
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "latest.json").write_text(json.dumps({"v": 1, "hashes": hashes, "version": "1"}))
    (root / "index.json").write_text(json.dumps({"v": 2, "packages": listed}))


def run(*args):
    with redirect_stdout(StringIO()):
        keep.keep(*args)


class KeepTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.live = Path(self.tmp.name) / "live"
        self.new = Path(self.tmp.name) / "new"
        self.live.mkdir()
        self.new.mkdir()

    def served(self, root, data):
        digest = keep.file_hash(data)
        return (root / "file" / digest[:2] / digest).is_file()

    def test_old_file_survives_a_republish(self):
        write_index(self.live, {"pkg": {"py": {"a.py": b"old", "b.py": b"same"}}})
        write_index(self.new, {"pkg": {"py": {"a.py": b"new", "b.py": b"same"}}})
        self.assertFalse(self.served(self.new, b"old"))
        run(self.new, self.live.as_uri(), 1000)
        self.assertTrue(self.served(self.new, b"old"))
        self.assertTrue(self.served(self.new, b"new"))

    def test_kept_files_stay_for_the_next_publish_then_expire(self):
        write_index(self.live, {"pkg": {"py": {"a.py": b"one"}}})
        mid = Path(self.tmp.name) / "mid"
        mid.mkdir()
        write_index(mid, {"pkg": {"py": {"a.py": b"two"}}})
        run(mid, self.live.as_uri(), 1000)
        last = Path(self.tmp.name) / "last"
        last.mkdir()
        write_index(last, {"pkg": {"py": {"a.py": b"three"}}})
        run(last, mid.as_uri(), 1500)
        self.assertTrue(self.served(last, b"one"), "two publishes inside the window")
        after = Path(self.tmp.name) / "after"
        after.mkdir()
        write_index(after, {"pkg": {"py": {"a.py": b"four"}}})
        run(after, last.as_uri(), 1000 + keep.KEEP_SECONDS + 1)
        self.assertFalse(self.served(after, b"one"))
        self.assertTrue(self.served(after, b"three"))

    def test_files_of_every_listed_version_are_kept(self):
        write_index(self.live, {"pkg": {"py": {"a.py": b"dev"}}})
        # The live index also lists a final, 0.9.0, whose files differ.
        data = b"final"
        digest = keep.file_hash(data)
        (self.live / "file" / digest[:2]).mkdir(parents=True, exist_ok=True)
        (self.live / "file" / digest[:2] / digest).write_bytes(data)
        (self.live / "package" / "py" / "pkg" / "0.9.0.json").write_text(json.dumps({"v": 1, "hashes": [["a.py", digest]], "version": "0.9.0"}))
        index = json.loads((self.live / "index.json").read_text())
        index["packages"][0]["version"] = "1"
        index["packages"][0]["versions"]["py"] = ["0.9.0", "1"]
        (self.live / "index.json").write_text(json.dumps(index))
        write_index(self.new, {"pkg": {"py": {"a.py": b"new"}}})
        run(self.new, self.live.as_uri(), 1000)
        self.assertTrue(self.served(self.new, b"final"))
        self.assertTrue(self.served(self.new, b"dev"))

    def test_native_v2_files_survive_a_republish(self):
        write_index(self.live, {"pkg": {"py": {"a.py": b"python"}}})
        write_index(self.new, {"pkg": {"py": {"a.py": b"new"}}})
        data = b"verified native fixture"
        digest = keep.file_hash(data)
        target = self.live / "file" / digest[:2] / digest
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        manifest = self.live / "package" / "py" / "pkg" / "latest.json"
        body = json.loads(manifest.read_text())
        body["native_v2"] = {"6.3": {"armv7m": {"A": [["a.mpy", digest]]}}}
        manifest.write_text(json.dumps(body))
        run(self.new, self.live.as_uri(), 1000)
        self.assertTrue(self.served(self.new, data))

    def test_first_publish_with_no_live_index(self):
        write_index(self.new, {"pkg": {"py": {"a.py": b"x"}}})
        run(self.new, (Path(self.tmp.name) / "none").as_uri(), 1000)
        self.assertTrue(self.served(self.new, b"x"))


if __name__ == "__main__":
    unittest.main()
