import asyncio
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from qkok_traffic_generator import config, scale
from qkok_traffic_generator import load_test as load
from qkok_traffic_generator.service import Participant

ROOT = Path(__file__).resolve().parents[1]


class LocalLoadTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.cfg = replace(
            config.load(ROOT / "config.example.yaml")[0],
            base_url="https://localhost:58443",
            participant_count=500,
            duration_seconds=3,
        )
        self.spec = scale.load_scale(ROOT / "scale.example.yaml", 1, None)
        self.people = [Participant(i, f"private{i}") for i in range(1, 501)]
        self.batch = (42, self.people, 2**40)
        self.report = io.StringIO()

    async def test_only_localhost(self):
        load.validate(self.cfg, self.spec, 2)
        for address in (
            "https://example.org",
            "https://localhost:8443.evil",
            "http://localhost:443",
        ):
            with self.assertRaises(ValueError):
                load.validate(replace(self.cfg, base_url=address), self.spec, 1)
        resolver = load.PinnedResolver()
        self.assertEqual((await resolver.resolve("localhost", 444))[0]["host"], "127.0.0.1")
        with self.assertRaises(PermissionError):
            await resolver.resolve("other")

    def test_limits(self):
        for spec, last in [
            (replace(self.spec, rooms=2), 1),
            (self.spec, 3),
            (self.spec, 0),
            (replace(self.spec, connections_per_second=101), 1),
        ]:
            with self.assertRaises(ValueError):
                load.validate(self.cfg, spec, last)

    async def test_burst_drops_expired_batches(self):
        stage = load.Stage(self.cfg, *self.batch, Mock())
        now = [100.0]
        actions = scale.build(self.spec, "first-come")
        stage.send = AsyncMock()
        for item in actions:
            stage.room.results.starts[item.participant] = 99
            stage.room.results.approve(item.participant, 0)

        async def sleep(delay):
            now[0] += delay + (0.51 if now[0] == 100 else 0)

        with (
            patch.object(load, "time", SimpleNamespace(monotonic=lambda: now[0])),
            patch.object(load.asyncio, "sleep", sleep),
        ):
            await stage.play(actions)
        sent = stage.room.results.sent_at
        self.assertEqual(set(sent), {a.participant for a in actions if not 0.25 <= a.at < 0.75})
        self.assertLess(max(sent.values()), 103)
        self.assertEqual(stage.send.await_count, len(sent))

    async def test_no_approval_no_send(self):
        stage = load.Stage(self.cfg, *self.batch, Mock())
        stage.send = AsyncMock()
        with self.assertRaises(PermissionError):
            await stage.play(scale.build(self.spec, "first-come"))
        stage.send.assert_not_awaited()

    async def simulate(self, execute, files=True):
        with (
            patch.object(load.Stage, "execute", execute),
            patch.object(load, "enough_files", return_value=files),
            patch.object(load, "Resources") as resources,
            redirect_stdout(io.StringIO()),
        ):
            resources.return_value.report.return_value = {}
            return await load.run_stages(
                self.cfg, self.spec, 2, "first-come", self.batch, {}, self.report
            )

    async def test_failed_stage_stops_and_redacts(self):
        execute = AsyncMock(side_effect=PermissionError("private1"))
        self.assertEqual(await self.simulate(execute), 1)
        execute.assert_awaited_once()
        self.assertNotIn("private", self.report.getvalue())
        self.assertEqual(json.loads(self.report.getvalue())["status"], "aborted")

    async def test_cancel_records_partial_result(self):
        with self.assertRaises(asyncio.CancelledError):
            await self.simulate(AsyncMock(side_effect=asyncio.CancelledError))
        self.assertEqual(json.loads(self.report.getvalue())["status"], "interrupted")

    async def test_memory_aborts(self):
        self.assertEqual(await self.simulate(AsyncMock(side_effect=MemoryError)), 1)
        self.assertEqual(json.loads(self.report.getvalue())["status"], "memory")

    async def test_descriptor_preflight(self):
        execute = AsyncMock()
        self.assertEqual(await self.simulate(execute, False), 1)
        execute.assert_not_called()
        self.assertEqual(json.loads(self.report.getvalue())["status"], "file_limit")
        if Path("/proc/self/limits").exists():
            self.assertTrue(load.enough_files(os.getpid(), 1))

    def test_private_report_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "report"
            args = [
                "qkok-load",
                "--stage",
                "1",
                "--profile",
                "normal",
                "--report",
                str(path),
                "-c",
                "local",
            ]
            with (
                patch("sys.argv", args),
                patch.object(config, "load", return_value=(self.cfg, None, None)),
                patch.object(load, "read_batch", return_value=self.batch),
                patch.object(load, "run_stages", AsyncMock(return_value=0)),
                patch("sys.stderr", io.StringIO()),
            ):
                self.assertEqual(load.main(), 0)
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                with self.assertRaises(SystemExit):
                    load.main()

    async def test_nested_timeout_redacts_error(self):
        error = ExceptionGroup("private", [TimeoutError("private")])
        self.assertEqual(await self.simulate(AsyncMock(side_effect=error)), 1)
        self.assertNotIn("private", self.report.getvalue())
        self.assertEqual(json.loads(self.report.getvalue())["status"], "timeout")
