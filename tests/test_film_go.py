import asyncio
import json
import time
import unittest
from collections import Counter
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from qkok_traffic_generator import config
from qkok_traffic_generator.film_go import GoFilm, Viewer
from qkok_traffic_generator.film_plan import load_script, prepare
from qkok_traffic_generator.service import Participant

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "film.large.yaml"


class GoFilmTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        cfg, self.scenario, _ = config.load(ROOT / "config.example.yaml")
        self.cfg = replace(cfg, base_url="https://localhost:58443", participant_count=2500)
        self.spec = load_script(SCRIPT)
        people = [Participant(i + 100, f"private{i}") for i in range(2500)]
        batch = (42, people, int(time.time()) + 850)
        resources = Mock()
        resources.report.return_value = {}
        with patch("qkok_traffic_generator.go_load.executable", return_value="worker"):
            self.f = GoFilm(self.cfg, batch, SCRIPT, self.spec, resources, {"first": 8})
        self.f.worker = Mock(stdout=asyncio.StreamReader())

    def plan(self, n, *scenes):
        return prepare(
            SCRIPT,
            self.spec,
            replace(self.cfg, participant_count=n),
            self.scenario,
            self.f.questions,
            scenes,
            go=True,
        )

    def test_split_takes_and_limits(self):
        normal, _ = self.plan(10000, "chat")
        self.assertEqual(len({m.text for m in normal["chat"].messages}), 100)
        self.assertEqual((normal["chat"].seconds, len(normal["chat"].messages)), (60, 100))
        burst, reads = self.plan(2500, "first", "announcement")
        self.assertEqual((burst["first"].delay, burst["first"].seconds), (5, 3))
        slots = Counter(x.at for x in burst["first"].messages)
        self.assertEqual((len(slots), max(slots.values()), sum(slots.values())), (12, 105, 1250))
        self.assertEqual(reads, (100, 5))
        with self.assertRaises(ValueError):
            self.plan(2501, "first")
        self.spec["first"]["ratio"] = 0.51
        with self.assertRaises(ValueError):
            self.plan(2500, "first")
        self.spec["announcement"] = {"ratio": 0.5, "seconds": 20}
        with self.assertRaises(ValueError):
            self.plan(2500, "announcement")

    def feed(self, **row):
        self.f.worker.stdout.feed_data(json.dumps(row).encode() + b"\n")

    async def test_partial_bucket_unchanged_ordinal_and_no_retry(self):
        burst, _ = self.plan(2500, "first")
        group = burst["first"].messages[:105]
        self.feed(op="sent", count=100)
        step = {"sent": 0, "missed": 0}
        await self.f.dispatch(group, self.f.control.now(), 0.25, step, True)
        self.assertEqual(step, {"sent": 100, "missed": 5})
        await self.f.dispatch(group, self.f.control.now() - 1, 0.25, step, True)
        self.f.worker.stdin.write.assert_called_once()
        self.assertEqual(self.f.ordinal, 100)
        self.assertEqual(step["missed"], 110)

    async def test_no_question_metadata_and_confirmed_only(self):
        segments, _ = self.plan(100, "questions")
        item = next(x for x in segments["questions"].messages if x.question_id)
        self.feed(op="sent", count=1)
        await self.f.dispatch([item], self.f.control.now(), 1, {"sent": 0, "missed": 0}, False)
        sent = json.loads(self.f.worker.stdin.write.call_args.args[0])
        self.assertEqual(sent["actions"], [{"participant": item.participant, "text": item.text}])
        self.f.register_questions()
        self.assertEqual(self.f.questions.report()["tracked"], 0)
        self.f.sessions[100 + item.participant - 1] = Mock()
        self.feed(
            op="stats",
            stats={
                **self.f.stats(),
                "accepted_at": {"1": "2026-12-21T01:00:00Z"},
                "event_ended": False,
            },
        )
        await self.f.refresh_stats()
        row = self.f.report_film("stopped")
        self.assertEqual(row["questions"]["tracked"], 1)
        self.assertNotIn("accepted_at", row)
        self.assertNotIn("private", json.dumps(row))

    async def test_worker_failure_and_early_eof_are_not_success(self):
        self.feed(op="entry", joined=90, approved=70)
        self.feed(op="final", status="verify")
        with self.assertRaises(ConnectionError):
            await self.f.receive("ready")
        self.assertEqual(self.f.joined, 90)
        self.f.worker.stdout.feed_eof()
        with self.assertRaises(ConnectionError):
            await self.f.receive("final")

    def test_viewers_have_separate_credentials_and_fixed_origin(self):
        client = Mock()
        for p in self.f.people[:2]:
            viewer = Viewer(client, p)
            viewer.get("/api/me/questions", allow_redirects=False)
            self.assertEqual(
                client.get.call_args.kwargs["cookies"], {"__Host-qkok-access": p.cookie}
            )
            self.assertNotIn(p.cookie, repr(viewer))
            with self.assertRaises(PermissionError):
                viewer.get("//example.org/api/me", allow_redirects=False)
            with self.assertRaises(PermissionError):
                viewer.get("/api/me", allow_redirects=True)

    async def test_timeline_records_partial_go_entry_without_an_extra_worker_call(self):
        import io

        from qkok_traffic_generator.film_timeline import Timeline

        stream = io.StringIO()
        self.f.update({"op": "entry", "joined": 75, "approved": 60})
        Timeline(stream, "b" * 32).sample(self.f)
        row = json.loads(stream.getvalue())
        self.assertEqual((row["engine"], row["joined"], row["approved"]), ("go", 75, 60))
        self.assertNotIn("private", stream.getvalue())
        self.f.worker.stdin.write.assert_not_called()
