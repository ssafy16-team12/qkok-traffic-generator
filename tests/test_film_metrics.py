import json
import unittest
from unittest.mock import AsyncMock, patch

from qkok_traffic_generator.events import Listener, Room
from qkok_traffic_generator.film_metrics import FilmResults
from qkok_traffic_generator.measure import StageResults
from qkok_traffic_generator.stomp import Frame

AT = "2026-12-20T00:00:00Z"


def event(kind, channel="ack", **fields):
    body = json.dumps({"type": kind, **fields}).encode()
    return Frame("MESSAGE", {"subscription": channel}, body)


def batch(seq, sender, text="민감한 본문"):
    item = {"seq": seq, "userId": sender, "text": text, "acceptedAt": AT}
    return event("CHAT_BATCH", "room", roomId=7, items=[item])


def accepted(key, seq):
    return event("CHAT_ACCEPTED", clientMsgId=key, seq=seq, acceptedAt=AT)


class FilmResultsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.room = Room(7, batches={})
        self.stats = self.room.results = FilmResults(self.room, {11, 12})
        self.stats.starts.update({11: 1, 12: 1})
        self.first, self.second = Listener(self.room, 11), Listener(self.room, 12)
        self.join(self.first, 4)

    def join(self, listener, after):
        listener.handle(event("ROOM_JOINED", roomId=7, fromSeq=after), 2)

    def test_external_during_entry(self):
        for seq in (4, 5, 6):
            self.first.handle(batch(seq, 987654), 3)
            self.second.handle(batch(seq, 987654), 3)
        self.join(self.second, 5)
        report = self.stats.report()
        self.assertEqual(report["before_boundary"], 3)
        self.assertEqual(report["external"], 2)
        self.assertEqual(report["external_senders"], 1)
        self.assertEqual(report["received_external"], 3)
        self.assertEqual(report["missing_external"], 0)
        self.assertEqual(report["unmatched_sequences"], 0)
        self.assertEqual(report["received"], 0)
        self.assertEqual(report["all_ms"]["n"], 0)
        self.assertNotIn("987654", str(report))
        self.assertNotIn("민감한 본문", str(report))

    async def test_external_does_not_mask_ack_loss_or_virtual_delivery_errors(self):
        self.join(self.second, 4)
        key = await self.stats.send(AsyncMock(), 11, "민감한 본문", 2)
        self.first.handle(batch(5, 11), 3)
        for listener in (self.first, self.second):
            listener.handle(batch(6, 13), 3)
        self.first.handle(batch(5, 11), 3)
        report = self.stats.report()
        self.assertEqual(report["unconfirmed"], 1)
        self.assertEqual(report["unmatched_sequences"], 1)
        self.assertEqual(report["external"], 1)
        self.assertEqual(report["received_external"], 2)
        self.assertEqual(report["duplicates"], 1)
        self.assertEqual(report["external_duplicates"], 0)
        self.first.handle(accepted(key, 5), 4)
        report = self.stats.report()
        self.assertEqual(report["unconfirmed"], 0)
        self.assertEqual(report["unmatched_sequences"], 0)
        self.assertEqual(report["received"], 1)
        self.assertEqual(report["missing"], 1)
        self.assertEqual(report["all_ms"]["n"], 0)
        self.second.handle(batch(5, 11), 5)
        report = self.stats.report()
        self.assertEqual(report["out_of_order"], 1)
        self.assertEqual(report["missing"], 0)
        self.assertEqual(report["all_ms"]["n"], 1)

    def test_external_errors_and_issued_but_not_yet_connected_sender(self):
        self.first.handle(batch(5, 12), 3)
        self.join(self.second, 5)
        self.first.handle(batch(7, 13), 3)
        self.first.handle(batch(7, 13), 3)
        self.first.handle(batch(6, 14), 3)
        self.second.handle(batch(6, 14), 3)
        report = self.stats.report()
        self.assertEqual(report["unmatched_sequences"], 1)
        self.assertEqual(report["external"], 2)
        self.assertEqual(report["external_senders"], 2)
        self.assertEqual(report["missing_external"], 1)
        self.assertEqual(report["external_out_of_order"], 1)
        self.assertEqual(report["external_duplicates"], 1)
        self.assertEqual(report["duplicates"], 0)
        self.assertEqual(report["out_of_order"], 0)

    async def test_multiple_sends_acknowledged_in_reverse_order(self):
        first = await self.stats.send(AsyncMock(), 11, "첫 발화", 3)
        second = await self.stats.send(AsyncMock(), 11, "다음 발화", 5)
        self.first.handle(accepted(second, 6), 5.25)
        self.first.handle(accepted(first, 5), 5.5)
        self.first.handle(accepted(first, 5), 5.75)
        with patch("qkok_traffic_generator.measure.time") as clock:
            clock.monotonic.return_value = 6
            self.first.handle(batch(5, 11, "첫 발화"), 6)
            self.first.handle(batch(6, 11, "다음 발화"), 6)
        self.assertEqual(self.stats.accepted_details, {first: (5, AT), second: (6, AT)})
        report = self.stats.report()
        self.assertEqual(report["sent"], 2)
        self.assertEqual(report["accepted"], 2)
        self.assertEqual(report["ack_ms"]["p50"], 250)
        self.assertEqual(report["ack_ms"]["p95"], 2500)
        self.assertEqual(report["first_ms"]["p50"], 1000)
        self.assertEqual(report["all_ms"]["p99"], 3000)
        self.assertNotIn(first, str(report))

    async def test_response_while_sending_and_rate_limit(self):
        async def receive_early(body):
            key = json.loads(body)["clientMsgId"]
            self.first.handle(accepted(key, 5), 3.5)

        await self.stats.send(receive_early, 11, "첫 발화", 3)
        report = self.stats.report()
        self.assertEqual(report["ack_ms"]["p95"], 500)
        self.assertEqual(report["missing"], 1)
        key = await self.stats.send(AsyncMock(), 11, "두 번째 발화", 4)
        self.first.handle(
            event("CHAT_REJECTED", clientMsgId=key, reason="RATE_LIMITED", retryAfterSeconds=2),
            4.5,
        )
        with self.assertRaises(PermissionError):
            await self.stats.send(AsyncMock(), 11, "차단", 5)
        report = self.stats.report()
        self.assertEqual(report["sent"], 2)
        self.assertEqual(report["unconfirmed"], 0)
        self.assertEqual(report["accepted"], 1)
        self.assertEqual(report["rejected"], {"RATE_LIMITED": 1})

    async def test_sender_conflicts_still_fail_closed(self):
        self.first.handle(batch(5, 13), 3)
        key = await self.stats.send(AsyncMock(), 11, "민감한 본문", 3)
        with self.assertRaises(ValueError):
            self.first.handle(accepted(key, 5), 4)
        self.assertEqual(self.stats.report()["unconfirmed"], 1)
        with self.assertRaises(ValueError):
            self.first.handle(batch(5, 14), 4)
        with self.assertRaises(ValueError):
            self.join(Listener(self.room, 13), 4)

    def test_strict_load_still_flags_external_sequence(self):
        room = Room(7, results=StageResults(starts={11: 1}))
        listener = Listener(room, 11)
        self.join(listener, 4)
        listener.handle(batch(5, 13), 3)
        self.assertEqual(room.results.report()["unmatched_sequences"], 1)
