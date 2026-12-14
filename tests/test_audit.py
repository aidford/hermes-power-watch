import concurrent.futures
import contextlib
import importlib.util
import sys
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("power_watch", ROOT / "__init__.py",
    submodule_search_locations=[str(ROOT)])
pkg = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pkg
spec.loader.exec_module(pkg)
from power_watch import core
from power_watch.providers import dtek


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = core.Store(Path(self.temp.name))
        self.place = {"id": "fixture", "provider": "dtek"}
        self.inv = {"id": "fixture", "adapter": "ssh_text"}
        self.t = datetime(2026, 1, 1, 12, tzinfo=core.TZ)
        self.clock = patch.object(core, "now", return_value=self.t)
        self.clock.start()
        self.addCleanup(self.clock.stop)

    def race(self, fn, kind):
        # Both callers reach the lock before either obtains it.
        barrier = threading.Barrier(2, timeout=5)
        original = self.store.lock
        @contextlib.contextmanager
        def lock(k, key):
            if k == kind:
                barrier.wait()
            with original(k, key):
                yield
        with patch.object(self.store, "lock", lock):
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                fs = [pool.submit(fn) for _ in range(2)]
                return [f.result(timeout=10) for f in fs]

    def test_utf8_and_atomic_writes(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda n: self.store.write("x", "a", {"text": "Світло", "n": n}), range(30)))
        self.assertEqual(self.store.read("x", "a")["text"], "Світло")
        self.assertFalse(list(Path(self.temp.name).rglob("*.tmp")))

    def test_place_failure_backoff_inside_lock(self):
        with patch.object(core, "get_provider") as get:
            get.return_value.fetch.side_effect = OSError("fixture offline")
            results = self.race(lambda: core.refresh_place({}, self.store, self.place), "places")
            self.assertEqual(get.return_value.fetch.call_count, 1)
        self.assertEqual([r["fails"] for r in results], [1, 1])

    def test_inverter_success_reused_inside_lock(self):
        with patch.object(core, "get_adapter") as get:
            get.return_value.read.return_value = {"bat_pct": "50"}
            results = self.race(lambda: core.read_inverter({}, self.store, self.inv), "inverters")
            self.assertEqual(get.return_value.read.call_count, 1)
        self.assertEqual(results[0], results[1])

    def test_inverter_failure_backoff_inside_lock(self):
        with patch.object(core, "get_adapter") as get:
            get.return_value.read.side_effect = OSError("fixture offline")
            results = self.race(lambda: core.read_inverter({}, self.store, self.inv), "inverters")
            self.assertEqual(get.return_value.read.call_count, 1)
        self.assertEqual([r["fails"] for r in results], [1, 1])

    def test_bad_timestamp_refreshes(self):
        self.store.write("places", "fixture", {"checked": "corrupt", "last_try": "invalid"})
        with patch.object(core, "get_provider") as get:
            get.return_value.fetch.return_value = {"days": {}}
            result = core.refresh_place({}, self.store, self.place)
        self.assertEqual(result["checked"], self.t.isoformat(timespec="seconds"))

    def test_future_timestamp_not_fresh(self):
        self.assertFalse(core._recent("2099-01-01T00:00:00+00:00", 5))

    def test_place_notification_no_duplicate(self):
        day = self.t.date().isoformat()
        self.store.write("notify", "me--fixture", {"days": {day: ["on"] * 48}, "current": None, "warned": []})
        days = {day: ["on"] * 24 + ["off"] * 4 + ["on"] * 20}
        with patch.object(core, "refresh_place", return_value={"days": days}):
            results = self.race(lambda: core.notify_messages({"notify": True, "places": [self.place]}, self.store, "me"), "notify")
        self.assertEqual(sum(map(len, results)), 1)

    def test_inverter_notification_no_duplicate(self):
        self.store.write("notify", "me--inv-fixture", {"episodes": {}, "bat_step": None})
        with patch.object(core, "read_inverter", return_value={"reading": {"mode": "от батареи", "bat_pct": 10}}):
            results = self.race(lambda: core._inverter_alerts({}, self.store, self.inv, "me"), "notify")
        self.assertEqual(sum(map(len, results)), 1)

    def test_missing_browser_script_no_process(self):
        with patch.object(dtek, "REMOTE", Path(self.temp.name)), patch.object(dtek.subprocess, "run") as run:
            with self.assertRaisesRegex(RuntimeError, "eval.ps1"):
                dtek.fetch_browser({"ssh_host": "fixture"}, "https://example.invalid", {})
            run.assert_not_called()

    def test_incomplete_provider_response_not_success(self):
        place = {"site": "https://example.invalid", "group": "fixture"}
        with patch.object(dtek, "fetch_direct", return_value={"result": True}):
            with self.assertRaisesRegex(RuntimeError, "график"):
                dtek.fetch(place, {})
        with patch.object(dtek, "fetch_direct", return_value={"result": True}):
            with self.assertRaisesRegex(RuntimeError, "очередь"):
                dtek.fetch({"site": "https://example.invalid"}, {})


if __name__ == "__main__":
    unittest.main()
