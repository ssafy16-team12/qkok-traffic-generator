import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import yaml

from qkok_traffic_generator.chat import outgoing
from qkok_traffic_generator.config import load
from qkok_traffic_generator.schedule import plan
from qkok_traffic_generator.verification import compare, main

ROOT = Path(__file__).resolve().parents[1]
QA = ROOT / "presets/qa.yaml"


class VerificationTest(unittest.TestCase):
    def run_cli(self, *args):
        output = io.StringIO()
        with (
            patch("sys.argv", ["qkok-check", "-c", str(QA), *args]),
            redirect_stdout(output),
            patch("socket.socket.connect", side_effect=AssertionError),
        ):
            status = main()
        return status, output.getvalue()

    def test_timeline_and_chat_body(self):
        for name, times, sizes in [
            ("qa", [1, 4, 8, 11, 14, 18], [1, 2, 3]),
            ("answer", [4, 14, 24, 34], [2, 2]),
        ]:
            settings, scenario, labels = load(QA.with_name(name + ".yaml"))
            questions = [i for i in plan(settings, scenario) if i.question_id]
            self.assertEqual([q.at for q in questions], times)
            askers = {}
            for item in questions:
                group = labels[item.question_id]
                askers.setdefault(group, set()).add(item.participant)
                key, body = outgoing(item.text)
                self.assertEqual(json.loads(body), {"clientMsgId": key, "text": item.text})
            self.assertEqual(sorted(map(len, askers.values())), sizes)

    def test_observation_template_and_comparison(self):
        status, plan_text = self.run_cli()
        self.assertEqual(status, 0)
        self.assertIn("AI 군집 미검증", plan_text)
        status, template = self.run_cli("--template")
        keys = [f"qa0{i}" for i in range(1, 7)]
        self.assertEqual(yaml.safe_load(template), {"groups": dict.fromkeys(keys)})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "observed.yaml"
            path.write_text(template, encoding="utf8")
            self.assertEqual(self.run_cli("--observed", str(path))[0], 1)
            for numbers, code in [
                ([8, 2, 8, 8, 2, 9], 0),
                ([8, 2, 8, 7, 2, 9], 1),
                ([8, 2, 8, 8, 2, 2], 1),
            ]:
                path.write_text(
                    yaml.safe_dump({"groups": dict(zip(keys, numbers, strict=True))}),
                    encoding="utf8",
                )
                self.assertEqual(self.run_cli("--observed", str(path))[0], code)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.run_cli("--observed", str(ROOT / "scenarios/qa.expected.yaml"))

    def test_failure_pending_and_missing_never_pass(self):
        with redirect_stdout(io.StringIO()):
            for value in ("PENDING", "FAILED", "REJECTED", None):
                self.assertFalse(compare({"q": "independent"}, {"groups": {"q": value}}))
            self.assertFalse(compare({"q": "independent"}, {"groups": {}}))
            for data in (
                {"wrong": 1},
                {"q": True},
                {"q": 0},
                {"q": 2**63},
                {"q": "token"},
                {"q": []},
            ):
                with self.assertRaises(ValueError):
                    compare({"q": "independent"}, {"groups": data})

    def test_partial_merge_reports_only_affected_ids(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertFalse(
                compare(
                    {"a": "topic", "b": "topic", "c": "single"},
                    {"groups": {"a": 1, "b": 2, "c": 2}},
                )
            )
        self.assertIn("분리 | a, b", output.getvalue())
        self.assertIn("잘못된 병합 | b, c", output.getvalue())
