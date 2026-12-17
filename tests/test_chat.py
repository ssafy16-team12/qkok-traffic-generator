import json
import unittest
from unittest.mock import AsyncMock
from uuid import UUID

from qkok_traffic_generator.chat import Results, outgoing


class OutgoingTest(unittest.TestCase):
    def test_only_text_and_message_id(self):
        key, body = outgoing("질문이에요 👏")
        self.assertEqual(UUID(key).version, 4)
        self.assertEqual(json.loads(body), {"clientMsgId": key, "text": "질문이에요 👏"})
        self.assertNotEqual(key, outgoing("질문이에요 👏")[0])
        for value in ("", "a" * 501, "a\0"):
            with self.assertRaises(ValueError):
                outgoing(value)


class ChatTest(unittest.IsolatedAsyncioTestCase):
    async def test_receipt_and_room_ordering(self):
        report = Results()
        socket = AsyncMock()
        with self.assertRaises(PermissionError):
            await report.send(socket.send_str, 1, "안녕", 0)
        report.approve(1, 5)
        report.approve(2, 6)
        key = await report.send(socket.send_str, 1, "안녕", 0)
        report.observe(1, 6)
        report.observe(2, 6)
        report.observe(1, 6)
        payload = {"clientMsgId": key, "seq": 6, "acceptedAt": "2026-12-20T10:00:00Z"}
        with self.assertRaises(ValueError):
            report.acknowledge(2, "CHAT_ACCEPTED", payload, 0)
        report.acknowledge(1, "CHAT_ACCEPTED", payload, 0)
        self.assertEqual(
            report.summary(),
            {"접수": 1, "거절": {}, "미확인": 0, "수신": 1, "미수신": 0, "중복": 1, "승인 이전": 1},
        )
        key = await report.send(socket.send_str, 1, "반가워요", 3)
        report.acknowledge(1, "CHAT_ACCEPTED", {**payload, "seq": 7, "clientMsgId": key}, 3)
        self.assertEqual(report.summary()["미수신"], 2)

    async def test_rate_limit_and_unconfirmed(self):
        report = Results()
        report.approve(2, 0)
        socket = AsyncMock()
        key = await report.send(socket.send_str, 2, "처음", 1)
        report.acknowledge(
            2,
            "CHAT_REJECTED",
            {"clientMsgId": key, "reason": "RATE_LIMITED", "retryAfterSeconds": 3},
            1,
        )
        with self.assertRaises(PermissionError):
            await report.send(socket.send_str, 2, "대기", 2)
        await report.send(socket.send_str, 2, "다음", 4)
        self.assertEqual(report.summary()["거절"], {"RATE_LIMITED": 1})
        self.assertEqual(report.summary()["미확인"], 1)
        self.assertEqual(socket.send_str.await_count, 2)

    async def test_uncertain_send_does_not_retry(self):
        send = AsyncMock(side_effect=ConnectionError)
        report = Results()
        report.approve(1, 0)
        with self.assertRaises(ConnectionError):
            await report.send(send, 1, "연결 확인", 0)
        send.assert_awaited_once()
        self.assertEqual(report.summary()["미확인"], 1)
