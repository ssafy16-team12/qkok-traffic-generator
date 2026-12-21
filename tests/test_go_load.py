import asyncio
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from qkok_traffic_generator import config, go_load, load_test, scale
from qkok_traffic_generator.service import Participant

ROOT = Path(__file__).resolve().parents[1]


class GoLoadTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.cfg = replace(
            config.load(ROOT / "config.example.yaml")[0],
            base_url="https://localhost:58443",
            participant_count=500,
        )
        self.spec = scale.load_scale(ROOT / "scale.example.yaml", 1, None)
        self.batch = (1, [Participant(i, f"private.{i}.token") for i in range(1, 501)], 2**35)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.binary = Path(directory.name) / "qkok-go-worker"

    def test_equivalent_actions(self):
        for idx in range(1, 8):
            for profile in ("normal", "first-come"):
                spec = replace(self.spec, stage=idx)
                actions = scale.build(spec, profile)
                plan = json.loads(go_load.payload(self.cfg, profile, self.batch, actions))
                self.assertEqual(
                    [(item["Participant"], item["Text"]) for item in plan["Actions"]],
                    [(a.participant, a.text) for a in actions],
                )
                self.assertEqual(set(plan["Actions"][0]), {"Participant", "Text"})

    def test_no_path_fallback(self):
        with patch.object(go_load.sys, "executable", str(self.binary.with_name("python"))):
            with self.assertRaises(ValueError):
                go_load.executable()
            self.binary.symlink_to("/bin/true")
            with self.assertRaises(ValueError):
                go_load.executable()

    async def test_worker_pipe_and_stop(self):
        self.binary.write_text(
            """#!/usr/bin/env python3
import json,os,sys
assert len(sys.argv)==1 and "QKOK_TEST" not in os.environ
p=json.loads(sys.stdin.readline())
assert len(p["People"])==100 and len(p["Actions"])==50
assert p["People"][0]["Token"]=="private.1.token"
print(p["People"][0]["Token"],file=sys.stderr)
print(json.dumps(dict(status="done",approved=100,sent=49,accepted=49,received=4900,missing=0)),flush=True)
assert not sys.stdin.read()
"""
        )
        self.binary.chmod(0o700)
        report = io.StringIO()
        with patch.dict("os.environ", QKOK_TEST="private"), redirect_stdout(io.StringIO()):
            status = await load_test.run_stages(
                self.cfg, self.spec, 2, "first-come", self.batch, {}, report, binary=self.binary
            )
        self.assertEqual(status, 1)
        self.assertNotIn("private", report.getvalue())
        row = json.loads(report.getvalue())
        self.assertEqual(row["status"], "missed_window")
        self.assertIn("worker", row["processes"])
        self.assertEqual(row["engine"], "go")

    async def test_memory_abort_closes_pipe(self):
        self.binary.write_text("#!/bin/sh\nread -r plan\nread -r more\n")
        self.binary.chmod(0o700)
        row = {"profile": "normal"}
        with (
            patch.object(go_load.Resources, "sample", side_effect=[None, MemoryError]),
            self.assertRaises(MemoryError),
        ):
            async with asyncio.timeout(2):
                await go_load.launch(row, self.cfg, self.batch, [], {}, self.binary)

    def test_same_verdict(self):
        data = {
            "approved": 100,
            "sent": 1,
            "accepted": 1,
            "missing": 0,
            "unmatched_sequences": 0,
            "duplicates": 0,
            "out_of_order": 0,
        }
        for key, expected in (
            ("approved", "missed_window"),
            ("sent", "missed_window"),
            ("accepted", "incomplete"),
            ("missing", "incomplete"),
            ("duplicates", "delivery_order"),
            ("out_of_order", "delivery_order"),
            ("unmatched_sequences", "incomplete"),
        ):
            self.assertEqual(load_test.verdict({**data, key: 2}, 100, 1, ""), expected)
        self.assertEqual(load_test.verdict(data, 100, 1, ""), "passed")
