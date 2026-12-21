import io
import itertools
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from qkok_traffic_generator.cli import main
from qkok_traffic_generator.config import load, validate_text
from qkok_traffic_generator.schedule import plan

CONFIG = Path(__file__).resolve().parents[1] / "config.example.yaml"


class RehearsalTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"QKOK_BASE_URL": ""})
        env.start()
        self.addCleanup(env.stop)
        self.settings, self.scenario, self.expected = load(CONFIG)

    def test_reproducible_mix_and_distinct_askers(self):
        items = list(plan(self.settings, self.scenario))
        self.assertEqual(items, list(plan(self.settings, self.scenario)))
        self.assertEqual(len(items), 60)
        questions = [item for item in items if item.question_id]
        self.assertEqual(len(questions), 15)
        self.assertEqual(len({item.text for item in items}), 60)
        groups = {}
        for item in questions:
            group = self.expected[item.question_id]
            people = groups.setdefault(group, set())
            self.assertNotIn(item.participant, people)
            people.add(item.participant)
        self.assertEqual(sorted(map(len, groups.values())), [1, 1, 1, 3, 3, 3, 3])

    def test_limits_when_participants_are_scarce(self):
        settings = replace(self.settings, participant_count=2, messages_per_second=10)
        items = list(plan(settings, self.scenario))
        self.assertLess(items[-1].at, settings.duration_seconds)
        for a, b in itertools.pairwise(items):
            self.assertGreaterEqual(b.at - a.at, 0.1 - 1e-8)
        for user in (1, 2):
            times = [item.at for item in items if item.participant == user]
            gaps = [b - a for a, b in itertools.pairwise(times)]
            self.assertGreaterEqual(min(gaps), 1.3)
            self.assertGreater(len(set(gaps)), 1)

    def test_question_exhaustion(self):
        items = list(plan(replace(self.settings, question_ratio=1), self.scenario))
        self.assertEqual(len(items), len(self.expected))
        self.assertTrue(all(i.question_id for i in items))
        self.assertFalse(
            any(
                i.question_id for i in plan(replace(self.settings, question_ratio=0), self.scenario)
            )
        )

    def test_text_boundaries(self):
        validate_text("👏" * 500)
        for value in ("👏" * 501, "", "  ", "안녕\0", "제어\n문자", False):
            with self.assertRaises(ValueError):
                validate_text(value)

    def test_invalid_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.yaml"
            data = CONFIG.read_text(encoding="utf8").replace(
                "scenarios/", (CONFIG.parent / "scenarios").as_posix() + "/"
            )
            for before, after in (
                ("count: 12", "count: true"),
                ("0.25", ".nan"),
                ("second: 3", "second: 0"),
                ("https:", "http:"),
                ("demo.example", "name@demo.example"),
                ("seconds: 60", "seconds: 0"),
            ):
                path.write_text(data.replace(before, after), encoding="utf8")
                with self.subTest(before=before), self.assertRaises(ValueError):
                    load(path)
            path.write_text(data + "seed: 100\n", encoding="utf8")
            with self.assertRaises(ValueError):
                load(path)
            path.write_text("private-example: [", encoding="utf8")
            with self.assertRaises(ValueError) as error:
                load(path)
            self.assertNotIn("private-example", str(error.exception))

    def test_preview_network_free(self):
        output = io.StringIO()
        with (
            patch("sys.argv", ["qkok-traffic", "-c", str(CONFIG)]),
            patch("socket.socket.connect", side_effect=AssertionError),
            redirect_stdout(output),
        ):
            self.assertEqual(main(), 0)
        self.assertIn("실제 전송 0건", output.getvalue())
        self.assertNotIn(self.settings.join_code, output.getvalue())

    def test_live_requires_explicit_config_before_network(self):
        with (
            patch("sys.argv", ["qkok-traffic", "live"]),
            patch("qkok_traffic_generator.cli.load") as read,
            redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit) as error,
        ):
            main()
        self.assertEqual(error.exception.code, 2)
        read.assert_not_called()
