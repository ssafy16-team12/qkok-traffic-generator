import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import yaml

from qkok_traffic_generator.film_questions import Questions

SAMPLES = Path(__file__).resolve().parents[1] / "scenarios" / "film.questions.yaml"
ACK = "2026-12-21T01:00:00.123456Z"
ASKED = "2026-12-21T10:00:00.123456+09:00"


def row(text, group=31, status="OPEN", number=1, asked=ASKED):
    return {
        "text": text,
        "questionId": number,
        "askedAt": asked,
        "groupId": group,
        "groupStatus": status,
        "representativeText": "비공개" if group is not None else None,
    }


def session(*responses):
    client = MagicMock()
    response = AsyncMock(status=200)
    response.json.side_effect = responses
    client.get.return_value.__aenter__.return_value = response
    return client


class FilmQuestionsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.sessions = {}
        self.probe = Questions(7, self.sessions, SAMPLES)
        self.qid, self.text = self.probe.samples("questions")[0]

    def track(self, user, *responses, scene="questions", index=0):
        key, text = self.probe.samples(scene)[index]
        self.sessions[user] = session(*responses)
        self.probe.track(key, user, text, 1.5, ACK)

    async def test_same_text_with_prior_take_and_time_zone(self):
        previous = row(self.text, number=2, asked="2026-12-21T10:00:00.123455+09:00")
        self.track(
            1,
            [previous],
            [row(self.text, None, None)],
            [row(self.text, status="ANSWERING")],
            [row(self.text, status="ANSWERED")],
        )
        self.assertEqual(self.probe.report()["unchecked"], 1)
        await self.probe.refresh()
        self.assertEqual(self.probe.report()["unseen"], 1)
        self.sessions[1].get.assert_called_once_with(
            "/api/me/questions", params={"eventId": "7"}, allow_redirects=False
        )
        await self.probe.refresh()
        self.assertEqual(self.probe.report()["pending_or_failed"], 1)
        self.assertEqual(self.probe.report()["observed_ms"]["n"], 0)
        with patch("qkok_traffic_generator.film_questions.time") as clock:
            clock.monotonic.return_value = 3.75
            await self.probe.refresh()
            self.assertEqual(self.probe.report()["answering"], 1)
            clock.monotonic.return_value = 6
            await self.probe.refresh()
        report = self.probe.report()
        self.assertEqual(report["answered"], 1)
        self.assertEqual(report["grouped"], 1)
        self.assertEqual(report["observed_ms"]["p95"], 2250)
        self.assertNotIn("비공개", str(report))
        self.assertNotIn(self.text, str(report))

    async def test_same_text_after_answer_expects_a_new_group(self):
        key, repeated = self.probe.samples("encore")[0]
        self.assertEqual(self.text, repeated)
        later = "2026-12-21T01:02:00Z"
        earlier = row(self.text, status="ANSWERED")
        self.track(1, [earlier, row(repeated, 32, number=2, asked=later)])
        self.probe.track(key, 1, repeated, 2, later)
        await self.probe.refresh()
        self.assertEqual(self.sessions[1].get.call_count, 1)
        report = self.probe.report()
        self.assertEqual((report["groups"], report["grouped"]), (2, 2))
        self.assertEqual(report["merged_groups"], 0)
        self.assertEqual(report["split_groups"], 0)

    async def test_split_and_merge_are_counted_only_on_matched_samples(self):
        _, second = self.probe.samples("questions")[1]
        self.track(1, [row(self.text)])
        self.track(2, [row(second, 32)], index=1)
        self.track(3, [row(self.text)], scene="encore")
        self.track(4, [], scene="answer")
        await self.probe.refresh()
        report = self.probe.report()
        self.assertEqual(report["grouped"], 3)
        self.assertEqual(report["unseen"], 1)
        self.assertEqual(report["split_groups"], 1)
        self.assertEqual(report["merged_groups"], 1)

    async def test_ambiguous_rows_and_unidentified_lookup_failures(self):
        self.track(1, [row(self.text), row(self.text, number=2)])
        self.track(2, [row(self.text), row(self.text)])
        self.track(3, OSError("비밀"))
        self.track(4, [row(self.text)])
        self.probe.track(self.qid, 4, self.text, 1.5, ACK)
        await self.probe.refresh()
        report = self.probe.report()
        self.assertEqual(report["ambiguous"], 3)
        self.assertEqual(report["lookup_failed"], 2)
        self.assertEqual(report["errors"], 2)
        self.assertEqual(report["grouped"], 0)
        self.assertEqual(report["observed_ms"]["n"], 0)
        self.assertNotIn("비밀", json.dumps(report, ensure_ascii=False))

    async def test_bounded_refresh_and_rotation(self):
        for user in range(1, 15):
            self.track(user, [], [])
        await self.probe.refresh()
        self.assertEqual(self.probe.report()["unchecked"], 2)
        await self.probe.refresh()
        self.assertEqual(self.probe.report()["unchecked"], 0)

    async def test_cancel_propagates(self):
        self.track(1, asyncio.CancelledError())
        with self.assertRaises(asyncio.CancelledError):
            await self.probe.snapshot()

    async def test_snapshot_does_not_credit_prior_questions_to_this_take(self):
        self.sessions.update(
            {
                1: session([row(self.text), row(self.text, None, None, 2)]),
                2: session([row(self.text, status="ANSWERED")]),
                3: session([]),
                4: session(ValueError("비밀")),
            }
        )
        with patch(
            "qkok_traffic_generator.film_questions.asyncio.sleep", new_callable=AsyncMock
        ) as wait:
            report = await self.probe.snapshot()
        self.assertEqual(wait.await_count, 3)
        self.assertEqual(report["checked_users"], 3)
        self.assertEqual(report["lookup_failed"], 1)
        self.assertEqual(report["grouped"], 2)
        self.assertEqual(report["groups"], 1)
        self.assertEqual(report["pending_or_failed"], 1)
        self.assertEqual(self.probe.report()["tracked"], 0)

    def test_invalid_expectations_and_identity(self):
        data = yaml.safe_load(SAMPLES.read_text())
        data["expected"]["another"] = [self.qid]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.yaml"
            path.write_text(yaml.safe_dump(data))
            with self.assertRaises(ValueError):
                Questions(7, {}, path)
        self.sessions[1] = session()
        for user, text, at in (
            (1, "다른 문장", ACK),
            (1, self.text, "2026-12-21"),
            (2, self.text, ACK),
        ):
            with self.assertRaises(ValueError):
                self.probe.track(self.qid, user, text, 1, at)
