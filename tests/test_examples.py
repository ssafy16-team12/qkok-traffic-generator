"""설치 직후 팀원이 사용할 저장소 예시 파일의 기본 검증."""

import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


class ExampleTest(unittest.TestCase):
    def test_example_scenario_is_available(self):
        settings = yaml.safe_load((ROOT / "config.example.yaml").read_text(encoding="utf-8"))
        self.assertGreater(settings["participant_count"], 0)
        scenario_path = (ROOT / settings["scenario"]).resolve()
        self.assertTrue(scenario_path.is_relative_to(ROOT / "scenarios"))
        scenario = yaml.safe_load(scenario_path.read_text(encoding="utf-8"))
        self.assertIsInstance(scenario, dict)
        self.assertTrue(scenario)
