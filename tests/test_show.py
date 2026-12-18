import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import yaml

from qkok_traffic_generator import show

CONFIG = Path(__file__).resolve().parents[1] / "presentation.yaml"


class ShowTest(unittest.TestCase):
    def setUp(self):
        self.output = self.enterContext(redirect_stdout(io.StringIO()))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError))

    def test_all_stages(self):
        for stage in range(1, 8):
            scale, scenes = show.load_show(CONFIG, stage)
            self.assertEqual(sum(s.seconds for s in scenes), 180)
            self.assertEqual(len(scenes[3].chats), scale.people // 2)
            self.assertEqual(sum(scenes[5].reads.values()), scale.people // 2)
            self.assertEqual(len({c.participant for c in scenes[3].chats}), scale.people // 2)
            self.assertEqual(sum(bool(c.question_id) for s in scenes for c in s.chats), 12)
            self.assertEqual(show.play(scale, scenes, False, False), 0)
        output = self.output.getvalue()
        self.assertIn("실제 전송 0건", output)
        self.assertNotIn("DEMO2026", output)
        self.assertNotIn("before", output)
        self.assertLess(output.index("a02 |"), output.index("a03 전에"))
        self.assertLess(output.index("a03 전에"), output.index("a03 |"))

    def test_config_guard(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bad.yaml"
            scene = {"title": "scene", "seconds": 1, "lines": ["hello"]}
            short = yaml.safe_load(
                CONFIG.with_name("config.example.yaml").read_text(encoding="utf8")
            )
            for key in ("scenario", "expected_clusters"):
                short[key] = str(CONFIG.parent / short[key])
            short.update(duration_seconds=1, participant_count=1, question_ratio=0)
            (path.parent / "single.yaml").write_text(yaml.safe_dump(short), encoding="utf8")
            for scenes in [
                [scene | {"gates": {1: "cue"}}],
                [scene | {"source": "first-come"}],
                [scene | {"seconds": True}],
                [scene | {"source": "x", "lines": []}],
                [{"title": "rush", "seconds": 2, "source": "first-come"}],
                [
                    {
                        "title": "qa",
                        "seconds": 32,
                        "source": str(CONFIG.parent / "presets/showcase.yaml"),
                    }
                ]
                * 2,
                [{"title": "short", "seconds": 1, "source": "single.yaml"}] * 2,
            ]:
                path.write_text(
                    yaml.safe_dump(
                        {"scale": str(CONFIG.with_name("scale.example.yaml")), "scenes": scenes}
                    ),
                    encoding="utf8",
                )
                with self.assertRaises(ValueError):
                    show.load_show(path, 1)

    def test_realtime_gates_freeze_time(self):
        now = [0.0]

        def sleep(seconds):
            now[0] += seconds

        def approve(prompt):
            sleep(5)
            return ""

        scale, scenes = show.load_show(CONFIG, 1)
        with (
            patch.object(show.time, "monotonic", side_effect=lambda: now[0]),
            patch.object(show.time, "sleep", side_effect=sleep),
            patch("builtins.input", side_effect=approve) as reply,
        ):
            self.assertEqual(show.play(scale, scenes, True, False), 0)
            self.assertEqual(reply.call_count, 8)
            self.assertAlmostEqual(now[0], 180 + 8 * 5 + 0.99)
            self.assertEqual(show.play(scale, scenes, True, True), 0)
            self.assertEqual(reply.call_count, 8)
            self.assertAlmostEqual(now[0], 2 * (180 + 0.99) + 40)

    def test_abort_before_chat(self):
        for stop in (["q"], EOFError, KeyboardInterrupt):
            with (
                patch.object(show.time, "sleep"),
                patch("builtins.input", side_effect=stop),
                patch("sys.argv", ["qkok-show", "rehearse", "-c", str(CONFIG)]),
            ):
                self.assertEqual(show.main(), 130)
        self.assertNotIn("진행표 완료", self.output.getvalue())
