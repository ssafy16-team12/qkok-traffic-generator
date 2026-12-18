import json
import unittest
from collections import Counter
from pathlib import Path

from qkok_traffic_generator.chat import outgoing
from qkok_traffic_generator.config import load
from qkok_traffic_generator.schedule import plan


class EventPresetTest(unittest.TestCase):
    def test_unique_messages_and_askers(self):
        texts = set()
        for name in ("showcase", "careers", "festival"):
            with self.subTest(name=name):
                config = Path(__file__).resolve().parents[1] / "presets" / f"{name}.yaml"
                settings, scenario, expected = load(config)
                items = list(plan(settings, scenario))
                self.assertEqual(len(items), 32)
                questions = [i for i in items if i.question_id]
                self.assertEqual(len({i.participant for i in questions}), 8)
                self.assertEqual(
                    sorted(Counter(expected[i.question_id] for i in questions).values()),
                    [1, 1, 3, 3],
                )
                for item in items:
                    self.assertNotIn(item.text, texts)
                    texts.add(item.text)
                    key, body = outgoing(item.text)
                    self.assertEqual(json.loads(body), {"clientMsgId": key, "text": item.text})
