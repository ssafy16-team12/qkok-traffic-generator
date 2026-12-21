import json
import unittest
from unittest.mock import AsyncMock

from qkok_traffic_generator.events import Listener, Room
from qkok_traffic_generator.stomp import Frame

AT = "2026-12-20T01:02:03.123456Z"


def message(kind, channel="ack", **fields):
    body = json.dumps({"type": kind, **fields}).encode()
    return Frame("MESSAGE", {"subscription": channel}, body)


def batch(seq, user=11, text="자료?"):
    item = {"seq": seq, "userId": user, "text": text, "nickname": "참여자", "acceptedAt": AT}
    return message("CHAT_BATCH", "room", roomId=7, items=[item])


class EventsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.room = Room(7)
        self.results = self.room.results
        self.first = Listener(self.room, 11)
        self.second = Listener(self.room, 12)
        self.approval = message("ROOM_JOINED", roomId=7, fromSeq=3)

    async def send(self):
        self.first.handle(self.approval, 0)
        key = await self.results.send(AsyncMock(), 11, "자료?", 0)
        return message("CHAT_ACCEPTED", clientMsgId=key, seq=4, acceptedAt=AT)

    async def test_batch_before_approval_and_receipt(self):
        reply = await self.send()
        self.second.handle(batch(3), 0)
        self.second.handle(batch(4), 0)
        self.assertFalse(self.second.ready)
        self.assertEqual(self.results.summary()["수신"], 0)
        self.second.handle(self.approval, 0)
        self.first.handle(reply, 1)
        self.first.handle(reply, 1)
        self.assertEqual(len(self.results.accepted), 1)
        self.assertEqual(self.results.summary()["미수신"], 1)
        self.first.handle(batch(4), 1)
        self.second.handle(batch(4), 1)
        self.assertEqual(self.results.summary()["수신"], 2)
        self.assertEqual(self.results.summary()["미수신"], 0)
        self.assertEqual(self.results.duplicates, 1)
        self.assertEqual(self.results.before_subscription, 1)

    async def test_receipt_identity_and_content(self):
        reply = await self.send()
        self.second.handle(self.approval, 0)
        with self.assertRaises(ValueError):
            self.second.handle(reply, 1)
        self.first.handle(reply, 1)
        self.first.handle(reply, 1)
        self.assertEqual(len(self.results.accepted), 1)
        for frame in (batch(4, 12), batch(4, text="다른 내용")):
            with self.assertRaises(ValueError):
                self.first.handle(frame, 1)
        self.assertEqual(self.results.summary()["수신"], 0)

    def test_fail_closed(self):
        for frame in (
            message("ROOM_JOINED", roomId=8, fromSeq=3),
            message("ROOM_JOINED", "room", roomId=7, fromSeq=3),
            message("ROOM_JOINED", roomId=7, fromSeq=True),
            message("CHAT_BATCH", "room", roomId=8, items=[]),
            message("CHAT_BATCH", "room", roomId=7, items=[{}]),
            message("ROOM_JOIN_FAILED", roomId=7),
        ):
            with self.assertRaises((ValueError, ConnectionError)):
                self.first.handle(frame, 0)
            self.assertFalse(self.first.ready)

    async def test_rate_limit_and_end(self):
        self.first.handle(self.approval, 0)
        key = await self.results.send(AsyncMock(), 11, "자료?", 0)
        self.first.handle(
            message("CHAT_REJECTED", clientMsgId=key, reason="RATE_LIMITED", retryAfterSeconds=4), 1
        )
        self.assertEqual(self.results.blocked_until[11], 5)
        self.first.handle(message("GIVEAWAY_OPENED", "room"), 1)
        self.assertFalse(self.results.ended)
        self.first.handle(message("EVENT_ENDED", "room"), 2)
        self.assertTrue(self.results.ended)
        self.assertFalse(self.results.active)

    async def test_identical_batches_are_still_counted_per_socket(self):
        self.room.batches = {}
        reply = await self.send()
        self.first.handle(reply, 1)
        self.first.handle(batch(4), 1)
        self.second.handle(batch(4), 1)
        self.assertEqual(self.second.early, [4])
        self.second.handle(self.approval, 1)
        self.second.handle(batch(4), 1)
        self.assertEqual(self.results.summary()["수신"], 2)
        self.assertEqual(self.results.duplicates, 1)
        with self.assertRaises(ValueError):
            self.first.handle(batch(4, text="변경"), 2)
        with self.assertRaises(ValueError):
            self.first.handle(Frame("MESSAGE", {"subscription": "ack"}, batch(4).body), 2)
        for seq in range(5, 22):
            self.first.handle(batch(seq), 2)
        self.assertEqual(len(self.room.batches), 16)
        self.assertNotIn(batch(4).body, self.room.batches)
        with self.assertRaises(ValueError):
            self.first.handle(batch(4, user=13), 3)
