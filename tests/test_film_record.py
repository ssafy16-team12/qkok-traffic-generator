import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from qkok_traffic_generator.film_record import command, record


class RecordTest(unittest.TestCase):
    def test_local_adjacent_frames_only(self):
        args = command(":11.0", 50, 72, 900, 30, "test")
        self.assertEqual(args[args.index("-i") + 1], ":11.0+50,72")
        self.assertIn("1800x900", args)
        self.assertEqual(args.count("-i"), 1)
        for bad in [
            ("host:1", 0, 0, 900, 1),
            (":0", -1, 0, 900, 1),
            (":0", 0, 0, 901, 1),
            (":0", 0, 0, 900, 0),
        ]:
            with self.assertRaises(ValueError):
                command(*bad, "test")

    def test_never_reuse_existing_directory(self):
        with tempfile.TemporaryDirectory() as folder, patch("subprocess.Popen") as child:
            with self.assertRaises(FileExistsError):
                record(Path(folder), ":9", 0, 0, 900, 1)
            child.assert_not_called()

    def test_failure_does_not_publish_a_finished_take(self):
        with tempfile.TemporaryDirectory() as folder, patch("subprocess.Popen") as child:
            proc = child.return_value.__enter__.return_value
            proc.stderr = []
            proc.returncode = 1
            take = Path(folder) / "bad"
            with self.assertRaises(ValueError):
                record(take, ":9", 0, 0, 900, 1)
            self.assertFalse((take / "record.json").exists())

    @unittest.skipUnless(
        all(shutil.which(tool) for tool in ("xvfb-run", "ffmpeg", "ffprobe", "xauth")),
        "가상 화면과 FFmpeg 필요",
    )
    def test_only_virtual_display_is_captured(self):
        with tempfile.TemporaryDirectory() as folder:
            take = Path(folder) / "isolated test"
            subprocess.run(
                [
                    "xvfb-run",
                    "-a",
                    "-s",
                    "-screen 0 800x600x24",
                    sys.executable,
                    "-m",
                    "qkok_traffic_generator.film_record",
                    str(take),
                    "--side",
                    "320",
                    "--seconds",
                    "1",
                ],
                check=True,
                timeout=15,
                env={**os.environ, "DISPLAY": ""},
            )
            meta = json.loads((take / "record.json").read_text())
            self.assertEqual(meta["state"], "finished")
            self.assertEqual(take.stat().st_mode & 0o777, 0o700)
            info = json.loads(
                subprocess.check_output(
                    [
                        "ffprobe",
                        "-v",
                        "error",
                        "-show_format",
                        "-show_streams",
                        "-of",
                        "json",
                        take / "screen.mkv",
                    ]
                )
            )
            (stream,) = info["streams"]
            self.assertEqual((stream["width"], stream["height"]), (640, 320))
            self.assertEqual(info["format"]["tags"]["QKOK_TAKE"], meta["id"])
            self.assertAlmostEqual(float(info["format"]["duration"]), 1, delta=0.2)
