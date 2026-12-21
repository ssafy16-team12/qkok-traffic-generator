import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from qkok_traffic_generator.film_edit import FIELDS, TICK, captions, dashboard, render, samples


class FilmEditTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.take = Path(tmp.name)
        self.meta = {"id": "a" * 32, "version": 1, "side": 320, "start_ns": 42, "state": "finished"}
        self.row = {
            **dict.fromkeys(FIELDS, 0),
            "id": self.meta["id"],
            "mono_ns": 43,
            "version": 1,
            "target": 10000,
            "engine": "go",
            "paused": False,
            "waiting": False,
            "scene": "entry",
            "status": None,
        }
        self.last = {
            **self.row,
            "mono_ns": 42 + TICK * 100,
            "status": "finished",
            "scene": "answer",
        }
        self.path = self.take / "timeline.jsonl"

    def write(self, *rows):
        self.path.write_text("".join(json.dumps(r) + "\n" for r in rows))

    def test_ceil_and_expire_without_filling_gaps(self):
        self.write(self.row, {**self.last, "mono_ns": 42 + TICK * 301})
        rows = samples(self.path, self.meta, 400)
        self.assertEqual([r[0] for r in rows], [1, 301])
        data = captions(rows, 400)
        self.assertIn("10,000", data)
        self.assertIn("0:00:00.01,0:00:02.01", data)
        self.assertNotIn(self.meta["id"], data)

    def test_do_not_present_other_takes_or_partial_results(self):
        for change in (
            {"status": "stopped"},
            {"id": "b" * 32},
            {"status": None},
            {"mono_ns": 43},
            {"mono_ns": 41},
            {"mono_ns": 300 * TICK},
            {"sent": "secret"},
            {"target": 1},
            {"scene": "bogus"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.write(self.row, {**self.last, **change})
                samples(self.path, self.meta, 200)

    def test_scene_visibility(self):
        self.assertIsNone(dashboard({**self.row, "paused": True}))
        for name in (
            "answer",
            "announcement",
            "celebrate",
            "closing",
            "questions",
            "random",
            "encore",
        ):
            self.assertIsNone(dashboard({**self.row, "scene": name}))
        for name in ("questions", "clusters"):
            self.assertIn(
                ("묶음에 편입", "grouped"), dashboard({**self.row, "scene": name, "tracked": 3})[1]
            )
        for name in ("chat", "first"):
            self.assertIn(("개인 접수", "accepted"), dashboard({**self.row, "scene": name})[1])
            self.assertIsNone(dashboard({**self.row, "scene": name, "waiting": True}))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg 필요")
    def test_two_views_and_timed_overlay_after_trim(self):
        (self.take / "record.json").write_text(json.dumps(self.meta))
        self.write(self.row, self.last)
        video = self.take / "screen.mkv"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=red:640x320:r=25:d=2,drawbox=x=320:y=0:w=320:h=320:c=blue:t=fill",
                "-metadata",
                "QKOK_TAKE=" + self.meta["id"],
                "-c:v",
                "libx264",
                video,
            ],
            check=True,
        )
        output = self.take / "편집 본.mp4"
        render(self.take, output, 0.5, 1.5)
        self.assertEqual(output.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(ValueError):
            render(self.take, output)

        def pixels(at, area):
            return subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-ss",
                    at,
                    "-i",
                    output,
                    "-frames:v",
                    "1",
                    "-vf",
                    "crop=" + area,
                    "-pix_fmt",
                    "rgb24",
                    "-f",
                    "rawvideo",
                    "-",
                ]
            )

        self.assertGreater(pixels("0.20", "2:2:450:450")[0], 200)
        self.assertGreater(pixels("0.20", "2:2:1450:450")[2], 200)
        self.assertGreater(max(pixels("0.20", "1800:100:50:970")), 200)
        self.assertLess(max(pixels("0.75", "1800:100:50:970")), 100)
        (self.take / "record.json").write_text(json.dumps({**self.meta, "id": "b" * 32}))
        with self.assertRaises(ValueError):
            render(self.take, self.take / "bad.mp4", overlay=False)
