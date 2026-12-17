import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from qkok_traffic_generator.cli import main
from qkok_traffic_generator.config import load
from qkok_traffic_generator.scale import build, check, load_scale
from qkok_traffic_generator.schedule import plan

CONFIG = Path(__file__).resolve().parents[1] / "scale.example.yaml"


class ScaleTest(unittest.TestCase):
    def test_stages(self):
        default = load_scale(CONFIG, None, None)
        self.assertEqual((default.people, default.rooms), (100, 1))
        for i, count in enumerate([100, 500, 1000, 2500, 5000, 7500, 10000], 1):
            for rooms in (1, 2):
                scale = load_scale(CONFIG, i, rooms)
                for profile in ("normal", "first-come", "announcement"):
                    with self.subTest(i=i, rooms=rooms, profile=profile):
                        actions = build(scale, profile)
                        expected = count // (100 if profile == "normal" else 2)
                        self.assertEqual(len(actions), rooms * expected)
                        self.assertEqual(len({a.participant for a in actions}), len(actions))
                        self.assertTrue(
                            all(a.at < (60 if profile == "normal" else 3) for a in actions)
                        )
                        self.assertTrue(
                            all((a.text is None) == (profile == "announcement") for a in actions)
                        )
                        buckets = check(scale, profile, actions)
                        if i == 7 and profile == "first-come":
                            self.assertEqual([buckets[1, t] for t in range(3)], [1667, 1667, 1666])

    def test_invalid_action(self):
        scale = load_scale(CONFIG, 1, 2)
        items = build(scale, "first-come")
        self.assertEqual(items, build(scale, "first-come"))
        for bad in [
            items[1:],
            [items[0], *items],
            *(
                [replace(items[0], **fields), *items[1:]]
                for fields in ({"at": 3}, {"at": 1.2}, {"room": 2}, {"text": None})
            ),
        ]:
            with self.assertRaises(ValueError):
                check(scale, "first-come", bad)

    def test_reject_invalid_scales(self):
        for stage, rooms in [(0, 1), (8, 1), (1, 3), (1, 0)]:
            with self.assertRaises(ValueError):
                load_scale(CONFIG, stage, rooms)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.yaml"
            for steps in ["[]", "[true]", "[101]", "[10100]", "[200,100]", "[100,100]"]:
                path.write_text(
                    "stages: "
                    + steps
                    + "\n"
                    + CONFIG.read_text(encoding="utf8").split("stage: 1")[1]
                    + "stage: 1\n",
                    encoding="utf8",
                )
                with self.assertRaises(ValueError):
                    load_scale(path, None, None)

    def test_custom_large_room(self):
        settings, scenario, _ = load(CONFIG.with_name("config.example.yaml"))
        settings = replace(settings, participant_count=10000, messages_per_second=10)
        items = list(plan(settings, scenario))
        self.assertEqual(len(items), 600)
        last = {}
        for item in items:
            self.assertGreaterEqual(item.at - last.get(item.participant, -10), 1.3)
            last[item.participant] = item.at

    def test_cli(self):
        output = io.StringIO()
        with patch("socket.socket.connect", side_effect=AssertionError), redirect_stdout(output):
            for command in [["stages"], ["preview", "--profile", "first-come", "--stage", "7"]]:
                with patch(
                    "sys.argv", ["qkok-traffic", *command, "-c", str(CONFIG), "--rooms", "2"]
                ):
                    self.assertEqual(main(), 0)
        for value in ("20000명", "전체 10000명", "--stage 6", "실제 전송 0건"):
            self.assertIn(value, output.getvalue())
        for command in [["live", "--profile", "normal"], ["preview", "--stage", "7"]]:
            with (
                patch("sys.argv", ["qkok-traffic", *command]),
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as error,
            ):
                main()
            self.assertEqual(error.exception.code, 2)
