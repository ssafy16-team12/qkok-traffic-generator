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
            {
                "접수": 1,
                "거절": {},
                "미확인": 0,
                "수신": 1,
                "미수신": 0,
                "중복": 1,
                "역순": 0,
                "승인 이전": 1,
            },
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

    async def test_send_requires_live_event_and_valid_membership(self):
        for reason in ("NOT_JOINED", "EVENT_NOT_LIVE"):
            with self.subTest(reason=reason):
                send = AsyncMock()
                report = Results()
                report.approve(1, 0)
                report.approve(2, 0)
                key = await report.send(send, 1, "첫 메시지", 0)
                report.acknowledge(1, "CHAT_REJECTED", {"clientMsgId": key, "reason": reason}, 1)
                with self.assertRaises(PermissionError):
                    await report.send(send, 1, "차단", 3)
                send.assert_awaited_once()
                if reason == "EVENT_NOT_LIVE":
                    with self.assertRaises(PermissionError):
                        await report.send(send, 2, "모든 참여자 중단", 3)
                else:
                    await report.send(send, 2, "다른 참여자는 유지", 3)
                    report.approve(1, 2)
                    await report.send(send, 1, "재입장", 6)

    def test_out_of_order_per_subscription(self):
        report = Results()
        report.approve(1, 0)
        report.approve(2, 0)
        report.observe(1, 4)
        report.observe(2, 1)
        report.observe(1, 2)
        report.observe(1, 2)
        self.assertEqual(report.summary()["역순"], 1)
        self.assertEqual(report.summary()["중복"], 1)

    async def test_resubscribe_keeps_previous_counts_and_late_receipts(self):
        report = Results()
        report.approve(1, 0)
        for seq in (1, 2, 3):
            key = await report.send(AsyncMock(), 1, "인사", seq * 3)
            payload = {"clientMsgId": key, "seq": seq, "acceptedAt": "2026-12-20T10:00:00Z"}
            if seq == 3:
                report.approve(1, 3)
            elif seq == 2:
                report.observe(1, seq)
            report.acknowledge(1, "CHAT_ACCEPTED", payload, seq * 3)
        self.assertEqual(report.summary()["수신"], 1)
        self.assertEqual(report.summary()["미수신"], 2)
        report.observe(1, 4)
        self.assertEqual(report.summary()["수신"], 2)

    async def test_late_receipt_after_membership_rejection(self):
        report = Results()
        report.approve(1, 0)
        first = await report.send(AsyncMock(), 1, "수신 누락", 0)
        second = await report.send(AsyncMock(), 1, "두 번째", 3)
        report.acknowledge(1, "CHAT_REJECTED", {"clientMsgId": second, "reason": "NOT_JOINED"}, 4)
        report.acknowledge(
            1,
            "CHAT_ACCEPTED",
            {"clientMsgId": first, "seq": 1, "acceptedAt": "2026-12-20T10:00:00Z"},
            5,
        )
        self.assertEqual(report.summary()["미수신"], 1)
        report.approve(2, 1)
        other = await report.send(AsyncMock(), 2, "재입장 전", 6)
        report.acknowledge(
            2,
            "CHAT_ACCEPTED",
            {"clientMsgId": other, "seq": 2, "acceptedAt": "2026-12-20T10:00:01Z"},
            7,
        )
        report.observe(2, 2)
        report.approve(1, 2)
        self.assertEqual(report.summary()["미수신"], 1)

    async def test_old_rejection_does_not_revoke_new_subscription(self):
        report = Results()
        report.approve(1, 0)
        old = await report.send(AsyncMock(), 1, "이전 구독", 0)
        report.approve(1, 1)
        report.acknowledge(1, "CHAT_REJECTED", {"clientMsgId": old, "reason": "NOT_JOINED"}, 1)
        await report.send(AsyncMock(), 1, "현재 구독", 3)

    async def test_delayed_room_delivery_matches_the_original_interval(self):
        report = Results()
        report.approve(1, 2)
        key = await report.send(AsyncMock(), 1, "지연된 메시지", 0)
        payload = {"clientMsgId": key, "seq": 3, "acceptedAt": "2026-12-20T10:00:00Z"}
        report.acknowledge(1, "CHAT_ACCEPTED", payload, 1)
        report.approve(1, 3)
        report.approve(1, 4)
        report.observe(1, 5)
        self.assertEqual(report.summary()["미수신"], 1)
        report.observe(1, 3)
        report.observe(1, 3)
        report.observe(1, 2)
        counts = report.summary()
        self.assertEqual(counts["수신"], 2)
        self.assertEqual(counts["미수신"], 0)
        self.assertEqual(counts["승인 이전"], 1)
        self.assertEqual(counts["중복"], 1)
        self.assertEqual(counts["역순"], 0)
