import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from qkok_traffic_generator import resources
from qkok_traffic_generator.measure import StageResults, distribution


class MetricsTest(unittest.IsolatedAsyncioTestCase):
    def test_percentile(self):
        self.assertIsNone(distribution([])["p95"])
        self.assertEqual(distribution(range(1, 101))["p95"], 95000)
        self.assertEqual(distribution([0.0001])["p99"], 0.1)

    async def test_batch_before_ack_and_missing(self):
        stats = StageResults(starts={1: 1, 2: 1})
        with patch("qkok_traffic_generator.measure.time") as clock:
            clock.monotonic.return_value = 2
            for uid in (1, 2):
                stats.approve(uid, 5)
            key = await stats.send(AsyncMock(), 1, "발화", 3)
            clock.monotonic.return_value = 3.1
            stats.observe(1, 5)
            stats.observe(1, 6)
            stats.observe(1, 6)
            stats.acknowledge(
                1, "CHAT_ACCEPTED", {"clientMsgId": key, "seq": 6, "acceptedAt": "now"}, 3.2
            )
            report = stats.report()
            self.assertEqual(report["missing"], 1)
            self.assertEqual(report["duplicates"], 1)
            self.assertEqual(report["before_boundary"], 1)
            self.assertEqual(report["first_ms"]["p50"], 100)
            self.assertEqual(report["ack_ms"]["p95"], 200)
            self.assertEqual(report["all_ms"]["n"], 0)
            clock.monotonic.return_value = 3.4
            stats.observe(2, 6)
            self.assertEqual(stats.report()["all_ms"]["p99"], 400)
            self.assertEqual(stats.report()["missing"], 0)
            with self.assertRaises(ValueError):
                await stats.send(AsyncMock(), 1, "중복", 4)
            self.assertNotIn("발화", str(stats.report()))

    @unittest.skipUnless(os.path.exists("/proc/net/dev"), "Linux 자원 측정")
    def test_monitor(self):
        r = resources.Resources({})
        with (
            patch.object(resources, "memory_fraction", return_value=0.86),
            self.assertRaises(MemoryError),
        ):
            r.sample()
        self.assertGreater(r.report()["processes"]["generator"]["peak_rss_mib"], 0)
        self.assertEqual(r.report()["peak_cgroup_pct"], 86)

    def test_nested_cgroup_and_parent_limit(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "cgroup").write_text("0::/slice/parent/worker.scope" + chr(10))
        (root / "mountinfo").write_text(f"1 0 0:24 /slice {root} ro - cgroup2 cgroup2 rw")
        worker = root / "parent/worker.scope"
        worker.mkdir(parents=True)
        for path, usage in ((worker, 90), (worker.parent, 60)):
            (path / "memory.max").write_text("100")
            (path / "memory.current").write_text(str(usage))
            (path / "memory.stat").write_text("inactive_file 3")
        self.assertAlmostEqual(resources.memory_fraction(root), 0.87)
        (worker / "memory.max").write_text("max")
        self.assertAlmostEqual(resources.memory_fraction(root), 0.57)
