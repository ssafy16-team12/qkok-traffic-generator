import asyncio
import unittest
from unittest.mock import AsyncMock

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from qkok_traffic_generator.stomp import Decoder, Frame, chat_frame, receive, subscribed


class FrameTest(unittest.TestCase):
    def test_split_utf8_combined_frames_and_heartbeats(self):
        frame = chat_frame(5, "화면 보여요 👏".encode())
        raw = frame.encode().encode()
        self.assertIn(f"content-length:{len(frame.body)}".encode(), raw)
        decoder = Decoder()
        pos = raw.index("화".encode()) + 1
        self.assertEqual(decoder.feed(b"\n" + raw[:pos]), [])
        first, second = decoder.feed(raw[pos:] + b"\r\nMESSAGE\r\nid:2\r\n\r\nok\0")
        self.assertEqual(first.headers["destination"], "/app/events/5/chat")
        self.assertEqual(first.body, frame.body)
        self.assertEqual(second.body, b"ok")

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
                    subscribed(ws, "localhost", 3, {"test-csrf": "placeholder"}) as stream,
                ):
                    chat = chat_frame(3, f"반갑습니다 {index}".encode())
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
