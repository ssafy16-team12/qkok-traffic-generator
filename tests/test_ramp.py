import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from qkok_traffic_generator import ramp
from qkok_traffic_generator.cli import main
from qkok_traffic_generator.scale import load_scale

CONFIG = Path(__file__).resolve().parents[1] / "scale.example.yaml"


class RampTest(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.output = self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError))
        self.enterContext(patch.object(ramp.time, "monotonic", side_effect=lambda: self.now))
        self.sleep = self.enterContext(patch.object(ramp.time, "sleep", side_effect=self.advance))
        self.scale = load_scale(CONFIG, 1, 2)
        self.report = Path(self.enterContext(tempfile.TemporaryDirectory())) / "run.jsonl"

    def advance(self, duration):
        self.now += duration

    def records(self):
        return [json.loads(line) for line in self.report.read_text().splitlines()]

    def test_ramp_cli(self):
        with patch(
            "sys.argv",
            [
                "qkok-traffic",
                "ramp",
                "-c",
                str(CONFIG),
                "--profile",
                "first-come",
                "--stage",
                "1",
                "--to-stage",
                "2",
                "--rooms",
                "2",
                "--report",
                str(self.report),
            ],
        ):
            self.assertEqual(main(), 0)
        rows = self.records()
        self.assertEqual([row["frames"] for row in rows], [100, 500])
        self.assertEqual([row["prepared"] for row in rows], [200, 1000])
        for row in rows:
            self.assertGreater(row["encoded_bytes"], 0)
            self.assertEqual(row["status"], "completed")
        with self.assertRaises(FileExistsError):
            ramp.run_ramp(self.scale, "normal", 2, self.report)
        self.assertEqual(self.records(), rows)

    def test_default_single_stage(self):
        self.assertEqual(ramp.run_ramp(self.scale, "normal", None, self.report), 0)
        self.assertEqual([row["frames"] for row in self.records()], [2])

    def test_read_cues_have_no_body(self):
        with patch.object(ramp, "roundtrip", side_effect=AssertionError):
            ramp.run_ramp(self.scale, "announcement", 1, self.report)
        self.assertEqual(self.records()[0]["read_cues"], 100)

    def test_slow_stop_and_invalid_range(self):
        for end in (0, 8):
            with self.assertRaises(ValueError):
                ramp.run_ramp(self.scale, "normal", end, self.report)

        def slow(*args):
            self.advance(0.5)
            return 1

        with patch.object(ramp, "roundtrip", side_effect=slow):
            self.assertEqual(ramp.run_ramp(self.scale, "first-come", 3, self.report), 1)
        self.assertEqual([(r["frames"], r["status"]) for r in self.records()], [(1, "late")])

    def test_interrupted(self):
        self.sleep.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            ramp.run_ramp(self.scale, "normal", 2, self.report)
        self.assertEqual(self.records()[0]["status"], "interrupted")
