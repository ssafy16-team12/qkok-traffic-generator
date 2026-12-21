import asyncio
import json
import unittest
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from yarl import URL

from qkok_traffic_generator.service import OriginGuard, Participant, session_for
from qkok_traffic_generator.stomp import (
    Decoder,
    Frame,
    SessionExpired,
    channel,
    chat_frame,
    receive,
    subscribed,
)


def message(text):
    return json.dumps({"clientMsgId": str(uuid4()), "text": text}, ensure_ascii=False).encode()


class FrameTest(unittest.TestCase):
    def test_split_utf8_combined_frames_and_heartbeats(self):
        frame = chat_frame(5, message("화면 보여요 👏"))
        raw = frame.encode().encode()
        self.assertIn(f"content-length:{len(frame.body)}".encode(), raw)
        decoder = Decoder()
        pos = raw.index("화".encode()) + 1
        self.assertEqual(decoder.feed(b"\n" + raw[:pos]), [])
        first, second = decoder.feed(raw[pos:] + b"\r\nMESSAGE\r\nid:2\r\n\r\nok\0")
        self.assertEqual(first.headers["destination"], "/app/events/5/chat")
        self.assertEqual(first.body, frame.body)
        self.assertEqual(second.body, b"ok")

    def test_rejects_extra_fields_and_raw_text(self):
        data = json.loads(message("안녕하세요"))
        for body in (
            b"plain",
            b"{}",
            b"[]",
            json.dumps({**data, "expectedCluster": "answer"}).encode(),
            json.dumps({**data, "clientMsgId": "invalid"}).encode(),
        ):
            with self.assertRaises(ValueError):
                chat_frame(5, body)

    def test_invalid_header_and_length(self):
        for wire in (
            b"MESSAGE\nbad\n\n\0",
            b"MESSAGE\ncontent-length:-1\n\n\0",
            b"MESSAGE\ncontent-length:1\n\nxy\0",
        ):
            with self.assertRaises(ValueError):
                Decoder().feed(wire)
        with self.assertRaises(ValueError):
            Frame("CONNECT", {"x": "bad\nheader"}).encode()
        self.assertNotIn("sample", repr(Frame("CONNECT", {"x": "sample"})))


class SessionTest(unittest.IsolatedAsyncioTestCase):
    async def test_handshake_stays_on_participant_origin(self):
        async with session_for("https://demo.example.invalid", Participant(1, "placeholder")) as s:
            with self.assertRaises(PermissionError):
                async with channel(s, "https://other.example.invalid", 1, {"X-XSRF-TOKEN": "test"}):
                    self.fail()
            guard = next(t for t in s.trace_configs if isinstance(t, OriginGuard))
            with self.assertRaises(PermissionError):
                await guard.on_request_redirect.send(s, None, None)
            response = Mock(status=101, history=[], url=URL("wss://other.example.invalid/ws"))
            with self.assertRaises(PermissionError):
                await guard.on_request_end.send(s, None, Mock(response=response))
            response.close.assert_called_once()

    async def test_missing_csrf_and_error_response(self):
        from aiohttp import WSMessage, WSMsgType

        socket = AsyncMock()
        with self.assertRaises(ValueError):
            async with subscribed(socket, "localhost", 3, {}):
                self.fail()
        socket.send_str.assert_not_called()
        socket.receive.return_value = WSMessage(WSMsgType.TEXT, "ERROR\n\nprivate-example\0", None)
        with self.assertRaises(ConnectionError) as failure:
            await anext(receive(socket))
        self.assertNotIn("private-example", str(failure.exception))

    async def test_concurrent_loopback_connections_and_cleanup(self):
        histories = []

        async def handler(request):
            ws = web.WebSocketResponse(protocols=["v12.stomp"])
            await ws.prepare(request)
            decoder = Decoder()
            log = []
            histories.append(log)
            async for message in ws:
                for frame in decoder.feed(message.data.encode()):
                    log.append(frame.command)
                    if frame.command == "CONNECT":
                        await ws.send_str("CONNECTED\nversion:1.2\nheart-beat:10000,10000\n\n\0")
                    elif frame.command == "SEND":
                        await ws.send_str(
                            Frame("MESSAGE", {"subscription": "room"}, frame.body).encode()
                        )
                    elif frame.command == "DISCONNECT":
                        await ws.close()
            return ws

        app = web.Application()
        app.router.add_get("/ws", handler)
        async with TestClient(TestServer(app)) as client:

            async def participant(index):
                async with (
                    client.ws_connect("/ws", protocols=("v12.stomp",)) as ws,
                    subscribed(ws, "localhost", 3, {"X-XSRF-TOKEN": "placeholder"}) as stream,
                ):
                    chat = chat_frame(3, message(f"반갑습니다 {index}"))
                    await ws.send_str(chat.encode())
                    self.assertEqual((await anext(stream)).body, chat.body)
                self.assertTrue(ws.closed)

            await asyncio.gather(*(participant(i) for i in range(3)))
        self.assertEqual(
            histories,
            [
                [
                    "CONNECT",
                    "SUBSCRIBE",
                    "SUBSCRIBE",
                    "SEND",
                    "UNSUBSCRIBE",
                    "UNSUBSCRIBE",
                    "DISCONNECT",
                ]
            ]
            * 3,
        )

    async def test_session_expiry(self):
        from aiohttp import WSMessage, WSMsgType

        socket = AsyncMock()
        socket.receive.return_value = WSMessage(WSMsgType.CLOSE, 4401, "SESSION_EXPIRED")
        with self.assertRaises(SessionExpired):
            await anext(receive(socket))

    async def test_load_tolerance_only_after_connected(self):
        import asyncio
        from unittest.mock import patch

        from aiohttp import WSMessage, WSMsgType

        from qkok_traffic_generator.live import Run
        from qkok_traffic_generator.load_test import Stage

        connected = "CONNECTED\nversion:1.2\nheart-beat:10000,10000\n\n\0"
        for cls, expected in ((Run, 20), (Stage, 30)):
            socket = AsyncMock()
            socket.receive.side_effect = [
                WSMessage(WSMsgType.TEXT, connected, None),
                TimeoutError(),
            ]
            stream = receive(socket, tolerance=cls.heartbeat_tolerance)
            with patch(
                "qkok_traffic_generator.stomp.asyncio.timeout", wraps=asyncio.timeout
            ) as deadline:
                self.assertEqual((await anext(stream)).command, "CONNECTED")
                with self.assertRaises(TimeoutError):
                    await anext(stream)
                self.assertEqual([call.args[0] for call in deadline.call_args_list], [10, expected])
