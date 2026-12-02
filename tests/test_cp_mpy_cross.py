# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""tools/cp_mpy_cross.py: the programs it lists for $CP_MPY_CROSS, and the check on each.

Stand-in programs answer --version; nothing is cloned or built.
"""

import importlib.util
import os
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

spec = importlib.util.spec_from_file_location("cp_mpy_cross", ROOT / "tools" / "cp_mpy_cross.py")
cp_mpy_cross = importlib.util.module_from_spec(spec)
sys.modules["cp_mpy_cross"] = cp_mpy_cross
spec.loader.exec_module(cp_mpy_cross)


class Listing(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.out = Path(scratch.name)

    def place(self, tag, says):
        path = cp_mpy_cross.program(self.out, tag)
        path.parent.mkdir(parents=True)
        path.write_text(f"#!{sys.executable}\nprint({says!r})\n", encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IEXEC)
        return path

    def run_list(self, *tags):
        with redirect_stdout(StringIO()) as printed:
            cp_mpy_cross.main(["--list", "--out", str(self.out), *tags])
        return printed.getvalue().strip()

    def test_lists_each_program_for_libbuild(self):
        ten = self.place("10.3.2", "CircuitPython 10.3.2 on 2026-12-02; mpy-cross emitting mpy v6.3")
        eleven = self.place("11.0.0-beta.0", "CircuitPython 11.0.0-beta.0 on 2026-12-02; mpy-cross emitting mpy v6.3")
        self.assertEqual(self.run_list("10.3.2", "11.0.0-beta.0"), os.pathsep.join([str(ten), str(eleven)]))

    def test_a_program_that_isnt_the_tags_is_refused(self):
        self.place("10.3.2", "MicroPython v1.29.0 on 2026-08-29; mpy-cross emitting mpy v6.3")
        with self.assertRaisesRegex(SystemExit, "not CircuitPython 10.3.2"):
            self.run_list("10.3.2")

    def test_a_missing_program_is_refused(self):
        with self.assertRaises(FileNotFoundError):
            self.run_list("10.3.2")


if __name__ == "__main__":
    unittest.main()
