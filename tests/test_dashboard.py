import io
import os
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from qkok_traffic_generator import cli, dashboard, show

ROOT = Path(__file__).resolve().parents[1]


class DashboardTest(unittest.TestCase):
    def setUp(self):
        self.output = self.enterContext(redirect_stdout(io.StringIO()))
        self.now = 0.0
        self.enterContext(patch.object(dashboard.time, "monotonic", side_effect=lambda: self.now))
        self.enterContext(patch.object(dashboard.time, "sleep", side_effect=self.advance))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError))

    def advance(self, seconds):
        self.now += seconds

    def test_pause_and_gate_excluded(self):
        board = dashboard.Dashboard()
        board.keys = True
        inputs = iter(["p", "", "x", "\n", "q"])

        def key(wait):
            value = next(inputs)
            self.advance(3 if value in ("p", "x", "\n") else wait)
            return value

        with patch.object(board, "read_key", side_effect=key):
            board.hold()
            self.assertEqual(board.monotonic(), 0)
            board.sleep(0.05)
            board.hold(host=True)
            self.assertAlmostEqual(board.monotonic(), 0.05)
            with self.assertRaises(KeyboardInterrupt):
                board.sleep(1)

    def test_show_no_escape_or_secret(self):
        with patch(
            "sys.argv",
            [
                "qkok-show",
                "rehearse",
                "--auto",
                "--dashboard",
                "-c",
                str(ROOT / "presentation.yaml"),
            ],
        ):
            self.assertEqual(show.main(), 0)
        text = self.output.getvalue()
        for expected in (
            "[8/8]",
            "질문 12건",
            "조회 50명",
            "실제 전송 0건",
            "미검증",
            "촬영 진행표 완료",
        ):
            self.assertIn(expected, text)
        self.assertNotIn("\033", text)
        self.assertNotIn("DEMO2026", text)
        self.assertAlmostEqual(self.now, 180.99)

    def test_load_no_server_metrics(self):
        with patch(
            "sys.argv",
            [
                "qkok-traffic",
                "ramp",
                "--profile",
                "first-come",
                "--dashboard",
                "-c",
                str(ROOT / "scale.example.yaml"),
            ],
        ):
            self.assertEqual(cli.main(), 0)
        output = self.output.getvalue()
        self.assertIn("프레임 50건", output)
        self.assertIn("서버 접수·수신·AI·당첨 미검증", output)
        self.assertNotIn("\033", output)

    def test_terminal_width_and_controls(self):
        self.assertEqual(dashboard.fit("A질문", 4), "A질")
        board = dashboard.Dashboard()
        board.screen = True
        board.keys = True
        with patch.object(
            dashboard.shutil, "get_terminal_size", return_value=os.terminal_size((30, 10))
        ):
            board.draw("질문", 2, 3, ["장면"], "테스트")
        self.assertIn("P 일시정지", self.output.getvalue())
        self.assertIn("\033[2J", self.output.getvalue())
