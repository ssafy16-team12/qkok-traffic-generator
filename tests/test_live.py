import io
import json
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from qkok_traffic_generator import live
from qkok_traffic_generator.config import load
from qkok_traffic_generator.schedule import Chat
from qkok_traffic_generator.service import Participant


class LiveTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        settings, self.scenario, _ = load(
            Path(__file__).resolve().parents[1] / "config.example.yaml"
        )
        self.settings = replace(
            settings, participant_count=1, messages_per_second=2, duration_seconds=8
        )
        self.person = Participant(17, "private")
        self.run_live = live.Run(self.settings, 7, [self.person], float("inf"))
        self.results = self.run_live.room.results
        self.results.approve(17, 0)
        self.now = 0
        self.sent = []
        self.enterContext(
            patch.object(live, "time", SimpleNamespace(monotonic=lambda: self.now, time=lambda: 0))
        )
        self.enterContext(patch.object(live.asyncio, "sleep", self.sleep))

    async def sleep(self, seconds):
        self.now += seconds

    async def test_timeout_reuses_key_and_text(self):
        async def send(user, body):
            self.sent.append((self.now, user, json.loads(body)))

        self.run_live.send = send
        await self.run_live.play([Chat(0, 1, "쿠폰은요?", "not-on-wire")])
        self.assertEqual([int(t) for t, _, _ in self.sent], [0, 3, 7])
        self.assertEqual(len({p["clientMsgId"] for _, _, p in self.sent}), 1)
        self.assertTrue(all(set(p) == {"text", "clientMsgId"} for _, _, p in self.sent))
        self.assertEqual(self.run_live.retries, 2)
        self.assertEqual(len(self.results.pending), 1)

    async def test_no_burst_or_retry_after_rate_limit(self):
        async def send(user, body):
            self.sent.append(self.now)
            self.results.acknowledge(
                user,
                "CHAT_REJECTED",
                {
                    "clientMsgId": json.loads(body)["clientMsgId"],
                    "reason": "RATE_LIMITED",
                    "retryAfterSeconds": 3,
                },
                self.now,
            )

        self.run_live.send = send
        await self.run_live.play([Chat(0, 1, "하나"), Chat(1, 1, "둘"), Chat(2, 1, "셋")])
        self.assertEqual(self.sent, [0, 3, 6])
        self.assertEqual(self.run_live.retries, 0)

    async def test_short_lifetime_rejected_before_network(self):
        with (
            patch.object(live, "read_batch", return_value=(7, [self.person], 10)),
            patch.object(live.service, "session_for") as connect,
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(await live.live(self.settings, self.scenario), 1)
            connect.assert_not_called()
        self.assertNotIn("private", output.getvalue())

    async def test_no_live_session_for_missing_file(self):
        with (
            patch.object(live, "read_batch", side_effect=OSError("private")),
            patch.object(live.Run, "execute", new_callable=AsyncMock) as execute,
            redirect_stdout(io.StringIO()) as output,
        ):
            self.assertEqual(await live.live(self.settings, self.scenario), 2)
            execute.assert_not_called()
        self.assertNotIn("private", output.getvalue())
