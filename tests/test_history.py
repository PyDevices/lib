# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""tools/history.py: a built index keeps each package's newest final, pre-release and dev release.

The indexes are folders read through file: URLs; nothing is fetched.
"""

import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

spec = importlib.util.spec_from_file_location("history", ROOT / "tools" / "history.py")
history = importlib.util.module_from_spec(spec)
sys.modules["history"] = history
spec.loader.exec_module(history)


def short(data):
    return hashlib.sha256(data).hexdigest()[:8]


def write_index(root, packages, latest=None, deps=None):
    """Write an index from {name: {version: {channel: {path: bytes}}}}; latest names each package's latest.json."""
    latest = latest or {}
    listed = []
    for name, releases in packages.items():
        channels = {}
        for version, files_by_channel in releases.items():
            for channel, files in files_by_channel.items():
                hashes = []
                for path, data in files.items():
                    digest = short(data)
                    target = root / "file" / digest[:2] / digest
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                    hashes.append([path, digest])
                folder = root / "package" / channel / name
                folder.mkdir(parents=True, exist_ok=True)
                body = json.dumps({"v": 1, "hashes": hashes, "version": version, "deps": (deps or {}).get(name, [])})
                (folder / f"{version}.json").write_text(body)
                if version == latest.get(name, version):
                    (folder / "latest.json").write_text(body)
                channels.setdefault(channel, []).append(version)
        listed.append({"name": name, "version": latest.get(name, version), "versions": channels, "path": name})
    root.mkdir(parents=True, exist_ok=True)
    (root / "index.json").write_text(json.dumps({"v": 2, "updated": 1, "packages": listed}))


def run(index, *sources, cache=None):
    with redirect_stdout(StringIO()):
        history.carry(index, [str(source) for source in sources], cache)


class Choosing(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(history.kind("0.9.0"), "final")
        self.assertEqual(history.kind("0.9.0.post1"), "final")
        self.assertEqual(history.kind("0.9.1rc1"), "pre")
        self.assertEqual(history.kind("0.9.1b2"), "pre")
        self.assertEqual(history.kind("0.9.1.dev8"), "dev")
        self.assertEqual(history.kind("0.9.1rc1.dev2"), "dev")
        self.assertIsNone(history.kind("main"))

    def test_the_newest_of_each_kind_and_latest(self):
        versions = ["0.8.2", "0.9.0", "0.9.1rc1", "0.9.1a1", "0.9.1.dev7", "0.9.1.dev8", "0.9.0.dev3"]
        self.assertEqual(history.chosen(versions, "0.9.1.dev8"), ["0.9.0", "0.9.1.dev8", "0.9.1rc1"])

    def test_latest_stays_when_it_is_older(self):
        self.assertEqual(history.chosen(["0.9.0", "0.9.1.dev8", "0.9.1.dev2"], "0.9.1.dev2"), ["0.9.0", "0.9.1.dev2", "0.9.1.dev8"])

    def test_one_release_is_kept_once(self):
        self.assertEqual(history.chosen(["0.5.3"], "0.5.3"), ["0.5.3"])


class Carrying(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.live = self.dir / "live"
        self.new = self.dir / "new"

    def served(self, data):
        digest = short(data)
        return (self.new / "file" / digest[:2] / digest).is_file()

    def listed(self, name, channel="py"):
        packages = json.loads((self.new / "index.json").read_text())["packages"]
        return next(p for p in packages if p["name"] == name)["versions"][channel]

    def test_legacy_native_is_withheld_and_v2_files_are_carried(self):
        write_index(self.live, {"pkg": {"0.9.0": {"py": {"a.py": b"python"}, "6": {"a.mpy": b"bytecode"}}}})
        write_index(self.new, {"pkg": {"0.9.1.dev1": {"py": {"a.py": b"new"}, "6": {"a.mpy": b"new bytecode"}}}})
        verified = b"verified native fixture"
        digest = short(verified)
        target = self.live / "file" / digest[:2] / digest
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(verified)
        v2 = {"6.3": {"armv7m": {"A": [["a.mpy", digest]]}}}
        for channel in ("py", "6"):
            source = self.live / "package" / channel / "pkg" / "0.9.0.json"
            body = json.loads(source.read_text())
            body.update({"native": {"6.3": {"armv7m": [["a.mpy", "deadbeef"]]}}, "native_v2": v2,
                         "urls": [["extra.py", "https://example.invalid/extra.py"]], "tags": ["fixture"]})
            source.write_text(json.dumps(body))
        retained = self.new / "package" / "py" / "pkg" / "retained.json"
        retained.write_text(json.dumps({"native": {"6.3": {"armv7m": [["a.mpy", "deadbeef"]]}}, "deps": [["other", "1"]]}))
        current = self.new / "package" / "6" / "pkg" / "latest.json"
        body = json.loads(current.read_text())
        body["native_v2"] = {}
        current.write_text(json.dumps(body))
        untouched = self.new / "package" / "py" / "pkg" / "latest.json"
        before = untouched.read_bytes()
        run(self.new, self.live)
        for channel in ("py", "6"):
            body = json.loads((self.new / "package" / channel / "pkg" / "0.9.0.json").read_text())
            self.assertEqual(body["native"], {})
            self.assertEqual(body["native_v2"], v2)
            self.assertEqual(body["tags"], ["fixture"])
            self.assertEqual(body["urls"], [["extra.py", "https://example.invalid/extra.py"]])
        self.assertEqual(json.loads(retained.read_text())["native"], {})
        self.assertEqual(json.loads(retained.read_text())["deps"], [["other", "1"]])
        self.assertEqual(untouched.read_bytes(), before)
        self.assertTrue(self.served(verified))
        self.assertTrue(self.served(b"python"))
        self.assertTrue(self.served(b"bytecode"))

    def test_old_builder_still_carries_legacy_native(self):
        write_index(self.live, {"pkg": {"0.9.0": {"6": {"a.mpy": b"bytecode"}}}})
        write_index(self.new, {"pkg": {"0.9.1.dev1": {"6": {"a.mpy": b"new bytecode"}}}})
        legacy = b"legacy native fixture"
        digest = short(legacy)
        target = self.live / "file" / digest[:2] / digest
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(legacy)
        source = self.live / "package" / "6" / "pkg" / "0.9.0.json"
        body = json.loads(source.read_text())
        body["native"] = {"6.3": {"armv7m": [["a.mpy", digest]]}}
        source.write_text(json.dumps(body))
        run(self.new, self.live)
        retained = self.new / "package" / "6" / "pkg" / "0.9.0.json"
        self.assertEqual(json.loads(retained.read_text())["native"], body["native"])
        self.assertTrue(self.served(legacy))

    def test_a_dev_release_keeps_the_final_before_it(self):
        write_index(self.live, {"pkg": {"0.9.0": {"py": {"a.py": b"final"}, "6": {"a.mpy": b"final mpy"}}}})
        write_index(self.new, {"pkg": {"0.9.1.dev0": {"py": {"a.py": b"dev0"}, "6": {"a.mpy": b"dev0 mpy"}}}})
        run(self.new, self.live)
        self.assertEqual(self.listed("pkg"), ["0.9.0", "0.9.1.dev0"])
        self.assertEqual(self.listed("pkg", "6"), ["0.9.0", "0.9.1.dev0"])
        self.assertTrue(self.served(b"final"))
        self.assertTrue(self.served(b"final mpy"))
        kept = json.loads((self.new / "package" / "py" / "pkg" / "0.9.0.json").read_text())
        self.assertEqual(kept["version"], "0.9.0")
        latest = json.loads((self.new / "package" / "py" / "pkg" / "latest.json").read_text())
        self.assertEqual(latest["version"], "0.9.1.dev0", "latest.json stays the built release")
        entry = json.loads((self.new / "index.json").read_text())["packages"][0]
        self.assertEqual(entry["version"], "0.9.1.dev0")

    def test_a_newer_release_of_a_kind_replaces_the_older(self):
        write_index(
            self.live,
            {"pkg": {"0.9.0": {"py": {"a.py": b"final"}}, "0.9.1rc1": {"py": {"a.py": b"rc"}}, "0.9.1.dev7": {"py": {"a.py": b"dev7"}}}},
            latest={"pkg": "0.9.1.dev7"},
        )
        write_index(self.new, {"pkg": {"0.9.1.dev8": {"py": {"a.py": b"dev8"}}}})
        run(self.new, self.live)
        self.assertEqual(self.listed("pkg"), ["0.9.0", "0.9.1.dev8", "0.9.1rc1"])
        self.assertFalse((self.new / "package" / "py" / "pkg" / "0.9.1.dev7.json").exists())
        self.assertFalse(self.served(b"dev7"))
        self.assertTrue(self.served(b"rc"))

    def test_a_final_release_replaces_the_final_before_it(self):
        write_index(self.live, {"pkg": {"0.9.0": {"py": {"a.py": b"old"}}, "0.9.1.dev8": {"py": {"a.py": b"dev8"}}}}, latest={"pkg": "0.9.1.dev8"})
        write_index(self.new, {"pkg": {"0.9.1": {"py": {"a.py": b"new"}}}})
        run(self.new, self.live)
        self.assertEqual(self.listed("pkg"), ["0.9.1.dev8", "0.9.1"])
        self.assertFalse(self.served(b"old"))

    def test_exact_applibs_releases_survive_a_backfill_and_the_next_carry(self):
        older = self.dir / "older"
        old_version, new_version = "0.2.1rc11", "0.2.1rc12"
        write_index(
            older,
            {
                "applibs": {old_version: {"py": {}, "6": {}}},
                "chatclient": {old_version: {"py": {"chat.py": b"old chat"}, "6": {"chat.mpy": b"old mpy"}}},
                "retired": {old_version: {"py": {"retired.py": b"retired app library"}}},
                "other": {old_version: {"py": {"other.py": b"old other"}}},
            },
            deps={"applibs": [["chatclient", old_version], ["retired", "latest"]]},
        )
        current = {
            "applibs": {new_version: {"py": {}}},
            "chatclient": {new_version: {"py": {"chat.py": b"new chat"}}},
            "other": {new_version: {"py": {"other.py": b"new other"}}},
        }
        deps = {"applibs": [["chatclient", new_version]]}
        write_index(self.live, current, deps=deps)
        run(self.live, older)
        write_index(self.new, current, deps=deps)
        run(self.new, self.live)

        self.assertEqual(self.listed("applibs"), [old_version, new_version])
        self.assertEqual(self.listed("chatclient"), [old_version, new_version])
        self.assertEqual(self.listed("applibs", "6"), [old_version])
        self.assertEqual(self.listed("chatclient", "6"), [old_version])
        self.assertEqual(self.listed("other"), [new_version])
        self.assertTrue(self.served(b"old chat"))
        self.assertTrue(self.served(b"old mpy"))
        self.assertTrue(self.served(b"retired app library"))
        self.assertFalse(self.served(b"old other"))
        retired = self.new / "package" / "py" / "retired"
        self.assertTrue((retired / f"{old_version}.json").is_file())
        self.assertFalse((retired / "latest.json").exists())
        latest = self.new / "package" / "py" / "applibs" / "latest.json"
        self.assertEqual(json.loads(latest.read_text())["version"], new_version)

    def test_an_applibs_final_expires_only_previous_apps_prereleases(self):
        earliest = "0.1.0"
        old_dev, old_rc, final = "0.2.0.dev1", "0.2.0rc1", "0.2.0"
        current_dev, current_rc = "0.2.1.dev1", "0.2.1rc11"
        prior = (earliest, old_dev, old_rc)
        write_index(
            self.live,
            {
                "applibs": {version: {"py": {}} for version in prior},
                "chatclient": {version: {"py": {"chat.py": version.encode()}} for version in prior},
                "other": {version: {"py": {}} for version in prior},
            },
            deps={"applibs": [["chatclient", "latest"]]},
        )
        run(self.live)

        closing = self.dir / "closing"
        write_index(
            closing,
            {
                "applibs": {final: {"py": {}}},
                "chatclient": {final: {"py": {}}},
                "other": {final: {"py": {}}},
            },
            deps={"applibs": [["chatclient", final]]},
        )
        run(closing, self.live)
        self.assertFalse((closing / "package" / "py" / "applibs" / f"{old_rc}.json").exists())
        self.assertFalse((closing / "package" / "py" / "chatclient" / f"{old_dev}.json").exists())

        seed = self.dir / "seed"
        write_index(seed, {"applibs": {current_dev: {"py": {}}}})
        write_index(self.new, {"applibs": {current_rc: {"py": {}}}, "other": {final: {"py": {}}}})
        run(self.new, seed, closing)
        self.assertEqual(self.listed("applibs"), [earliest, final, current_dev, current_rc])
        self.assertEqual(self.listed("other"), [old_dev, old_rc, final])
        member = self.new / "package" / "py" / "chatclient"
        self.assertTrue((member / f"{earliest}.json").is_file())
        self.assertTrue((member / f"{final}.json").is_file())
        self.assertFalse((member / f"{old_rc}.json").exists())
        self.assertFalse(self.served(old_rc.encode()))

    def test_the_built_copy_of_a_version_wins(self):
        write_index(self.live, {"pkg": {"0.9.1.dev8": {"py": {"a.py": b"before"}}}})
        write_index(self.new, {"pkg": {"0.9.1.dev8": {"py": {"a.py": b"after"}}}})
        run(self.new, self.live)
        self.assertEqual(self.listed("pkg"), ["0.9.1.dev8"])
        self.assertFalse(self.served(b"before"))

    def test_a_package_the_build_dropped_stays_dropped(self):
        write_index(self.live, {"gone": {"0.1.0": {"py": {"g.py": b"gone"}}}, "pkg": {"0.9.0": {"py": {"a.py": b"x"}}}})
        write_index(self.new, {"pkg": {"0.9.1.dev0": {"py": {"a.py": b"y"}}}})
        run(self.new, self.live)
        names = [p["name"] for p in json.loads((self.new / "index.json").read_text())["packages"]]
        self.assertEqual(names, ["pkg"])
        self.assertFalse(self.served(b"gone"))

    def test_an_earlier_source_wins_and_a_later_one_adds(self):
        seed = self.dir / "seed"
        write_index(seed, {"pkg": {"0.9.0": {"py": {"a.py": b"seeded final"}}}})
        write_index(self.live, {"pkg": {"0.9.0": {"py": {"a.py": b"live final"}}, "0.9.1rc1": {"py": {"a.py": b"rc"}}}}, latest={"pkg": "0.9.1rc1"})
        write_index(self.new, {"pkg": {"0.9.1.dev8": {"py": {"a.py": b"dev8"}}}})
        run(self.new, seed, self.live)
        self.assertEqual(self.listed("pkg"), ["0.9.0", "0.9.1.dev8", "0.9.1rc1"])
        self.assertTrue(self.served(b"seeded final"))
        self.assertFalse(self.served(b"live final"))
        self.assertTrue(self.served(b"rc"))

    def test_the_untested_index_is_carried_from_its_own(self):
        write_index(self.live, {"pkg": {"0.9.0": {"py": {"a.py": b"x"}}}})
        write_index(self.live / "untested", {"board": {"0.9.0": {"py": {"b.py": b"untested final"}}}})
        write_index(self.new, {"pkg": {"0.9.1.dev0": {"py": {"a.py": b"y"}}}})
        write_index(self.new / "untested", {"board": {"0.9.1.dev0": {"py": {"b.py": b"untested dev"}}}})
        run(self.new, self.live)
        packages = json.loads((self.new / "untested" / "index.json").read_text())["packages"]
        self.assertEqual(packages[0]["versions"]["py"], ["0.9.0", "0.9.1.dev0"])
        digest = short(b"untested final")
        self.assertTrue((self.new / "untested" / "file" / digest[:2] / digest).is_file())

    def test_a_source_that_is_not_there_fails(self):
        write_index(self.new, {"pkg": {"0.9.1.dev0": {"py": {"a.py": b"y"}}}})
        with self.assertRaises(SystemExit):
            run(self.new, self.dir / "none")

    def test_a_listed_version_with_no_json_fails(self):
        write_index(self.live, {"pkg": {"0.9.0": {"py": {"a.py": b"x"}}}})
        (self.live / "package" / "py" / "pkg" / "0.9.0.json").unlink()
        write_index(self.new, {"pkg": {"0.9.1.dev0": {"py": {"a.py": b"y"}}}})
        with self.assertRaises(SystemExit):
            run(self.new, self.live)

    def test_a_file_that_does_not_match_its_hash_fails(self):
        write_index(self.live, {"pkg": {"0.9.0": {"py": {"a.py": b"x"}}}})
        digest = short(b"x")
        (self.live / "file" / digest[:2] / digest).write_bytes(b"tampered")
        write_index(self.new, {"pkg": {"0.9.1.dev0": {"py": {"a.py": b"y"}}}})
        with self.assertRaises(SystemExit):
            run(self.new, self.live)

    def test_a_cache_is_filled_then_read_before_the_source(self):
        write_index(self.live, {"pkg": {"0.9.0": {"py": {"a.py": b"x"}}}})
        write_index(self.new, {"pkg": {"0.9.1.dev0": {"py": {"a.py": b"y"}}}})
        cache = self.dir / "cache"
        run(self.new, self.live, cache=cache)
        digest = short(b"x")
        self.assertEqual((cache / digest[:2] / digest).read_bytes(), b"x")
        # The live copy goes away: the next build still carries the file, from the cache.
        (self.live / "file" / digest[:2] / digest).unlink()
        write_index(self.new, {"pkg": {"0.9.1.dev0": {"py": {"a.py": b"y"}}}})
        run(self.new, self.live, cache=cache)
        self.assertTrue(self.served(b"x"))

    def test_a_cached_file_that_fails_its_hash_is_fetched_again(self):
        write_index(self.live, {"pkg": {"0.9.0": {"py": {"a.py": b"x"}}}})
        write_index(self.new, {"pkg": {"0.9.1.dev0": {"py": {"a.py": b"y"}}}})
        digest = short(b"x")
        cache = self.dir / "cache"
        (cache / digest[:2]).mkdir(parents=True)
        (cache / digest[:2] / digest).write_bytes(b"corrupt")
        run(self.new, self.live, cache=cache)
        self.assertTrue(self.served(b"x"))
        self.assertEqual((cache / digest[:2] / digest).read_bytes(), b"x")

    def test_the_cache_keeps_only_what_the_run_used(self):
        write_index(self.live, {"pkg": {"0.9.0": {"py": {"a.py": b"x"}}}})
        write_index(self.new, {"pkg": {"0.9.1.dev0": {"py": {"a.py": b"y"}}}})
        cache = self.dir / "cache"
        stale = short(b"stale")
        (cache / stale[:2]).mkdir(parents=True)
        (cache / stale[:2] / stale).write_bytes(b"stale")
        run(self.new, self.live, cache=cache)
        self.assertFalse((cache / stale[:2] / stale).exists())
        self.assertTrue((cache / short(b"x")[:2] / short(b"x")).is_file())

    def test_a_bad_file_is_not_cached(self):
        write_index(self.live, {"pkg": {"0.9.0": {"py": {"a.py": b"x"}}}})
        digest = short(b"x")
        (self.live / "file" / digest[:2] / digest).write_bytes(b"tampered")
        write_index(self.new, {"pkg": {"0.9.1.dev0": {"py": {"a.py": b"y"}}}})
        cache = self.dir / "cache"
        with self.assertRaises(SystemExit):
            run(self.new, self.live, cache=cache)
        self.assertFalse((cache / digest[:2] / digest).exists())


class Busy(unittest.TestCase):
    """A site that answers 429 is waited out across workers, not given up on."""

    def setUp(self):
        import threading

        self.lock = threading.Lock()
        self.now = 0.0
        self.slept = []
        self.saved = (
            history.urllib.request.urlopen,
            history._sleep,
            getattr(history, "_clock", None),
            getattr(history, "_not_before", None),
        )

        def sleep(seconds):
            with self.lock:
                self.slept.append(seconds)
                self.now += seconds

        def clock():
            with self.lock:
                return self.now

        history._sleep = sleep
        history._clock = clock
        history._not_before = 0.0

    def tearDown(self):
        urlopen, sleep, clock, not_before = self.saved
        history.urllib.request.urlopen = urlopen
        history._sleep = sleep
        if clock is not None:
            history._clock = clock
        if not_before is not None:
            history._not_before = not_before

    def _error(self, url, code=429, retry_after=None):
        import urllib.error
        from email.message import Message

        headers = Message()
        if retry_after is not None:
            headers["Retry-After"] = str(retry_after)
        return urllib.error.HTTPError(url, code, "Too Many Requests", headers, None)

    def _response(self, body=b"body"):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                return body

        return Response()

    def test_four_429s_then_the_body(self):
        calls = 0

        def urlopen(url, timeout):
            nonlocal calls
            calls += 1
            if calls <= 4:
                raise self._error(url, 429, retry_after=7)
            return self._response()

        history.urllib.request.urlopen = urlopen
        with redirect_stdout(StringIO()):
            self.assertEqual(history._get("https://example.invalid/file/ab/abcdef12"), b"body")
        self.assertEqual(self.slept, [7.0, 7.0, 7.0, 8.0])

    def test_long_429_is_waited_out(self):
        calls = 0

        def urlopen(url, timeout):
            nonlocal calls
            calls += 1
            if calls <= 8:
                raise self._error(url, 429, retry_after=30)
            return self._response()

        history.urllib.request.urlopen = urlopen
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(history._get("https://example.invalid/file/ab/abcdef12"), b"body")
        self.assertEqual(calls, 9)
        self.assertGreater(sum(self.slept), 31.0)
        self.assertLessEqual(max(self.slept), history._BUSY_MAX_WAIT)
        self.assertIn("answered 429; every request waits", out.getvalue())

    def test_429_past_budget_fails(self):
        def urlopen(url, timeout):
            raise self._error(url, 429, retry_after=30)

        history.urllib.request.urlopen = urlopen
        with redirect_stdout(StringIO()), self.assertRaises(SystemExit):
            history._get("https://example.invalid/file/ab/abcdef12")
        self.assertGreater(sum(self.slept), 31.0)
        self.assertLessEqual(sum(self.slept), history._BUSY_BUDGET)

    def test_gate_makes_a_second_caller_wait(self):
        import threading

        first_waiting = threading.Event()
        release_first = threading.Event()
        seen = {}
        first_calls = 0

        def sleep(seconds):
            with self.lock:
                start = self.now
                self.slept.append((threading.current_thread().name, seconds))
            if threading.current_thread().name == "first":
                first_waiting.set()
                release_first.wait(timeout=5)
            else:
                release_first.set()
            with self.lock:
                self.now = max(self.now, start + seconds)

        def urlopen(url, timeout):
            nonlocal first_calls
            if url.endswith("/one"):
                first_calls += 1
                if first_calls == 1:
                    raise self._error(url, 429, retry_after=30)
                seen["one"] = history._clock()
                return self._response(b"one")
            seen["two"] = history._clock()
            release_first.set()
            return self._response(b"two")

        history._sleep = sleep
        history.urllib.request.urlopen = urlopen
        results = {}

        def fetch(key, url):
            with redirect_stdout(StringIO()):
                results[key] = history._get(url)

        t1 = threading.Thread(target=fetch, args=("one", "https://example.invalid/one"), name="first")
        t2 = threading.Thread(target=fetch, args=("two", "https://example.invalid/two"), name="second")
        t1.start()
        self.assertTrue(first_waiting.wait(timeout=5))
        t2.start()
        t1.join(timeout=5)
        t2.join(timeout=5)
        self.assertFalse(t1.is_alive())
        self.assertFalse(t2.is_alive())
        self.assertEqual(results, {"one": b"one", "two": b"two"})
        self.assertIn(("second", 30.0), self.slept)
        self.assertGreaterEqual(seen["two"], 30.0)


if __name__ == "__main__":
    unittest.main()
