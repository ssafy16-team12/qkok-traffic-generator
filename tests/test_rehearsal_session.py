"""시연 도구의 로컬 연결 검증. REST는 실제 계약을, 방 전파는 로컬 에코를 사용한다."""

import asyncio
import io
import json
import shutil
import ssl
import subprocess
import tempfile
import unittest
from contextlib import AsyncExitStack, redirect_stdout
from dataclasses import replace
from functools import partial
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer

from qkok_traffic_generator import chat, config, live, schedule, service, session_check, stomp

ROOT = Path(__file__).resolve().parents[1]


def tls_contexts(directory):
    # 이 테스트에서만 신뢰할 임시 서버 인증서를 만든다. 클라이언트의 인증서 검증은 유지한다.
    cert = Path(directory) / "localhost.pem"
    key = Path(directory) / "localhost.key"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=DNS:localhost",
            "-keyout",
            str(key),
            "-out",
            str(cert),
        ],
        capture_output=True,
        check=True,
        timeout=15,
    )
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(cert, key)
    return server, ssl.create_default_context(cafile=str(cert))


@unittest.skipUnless(shutil.which("openssl"), "임시 HTTPS 인증서 생성에 OpenSSL 필요")
class RehearsalSessionTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.people = [service.Participant(i, f"test-user-{i}") for i in (1, 2)]
        self.paths = {person.user_id: [] for person in self.people}
        self.listeners = {}
        self.ready = asyncio.Event()
        self.redirect = False
        self.sent = []
        self.commands = []
        self.role = "PARTICIPANT"
        self.status = "LIVE"
        self.member = True
        self.reply = "CONNECTED"
        self.approve = None
        self.closed = set()
        self.headers = {i: {"X-XSRF-TOKEN": f"test-only-{i}"} for i in self.paths}
        with tempfile.TemporaryDirectory() as directory:
            tls, self.trust = await asyncio.to_thread(tls_contexts, directory)
        app = web.Application()
        app.router.add_get("/api/me", self.handle)
        app.router.add_get("/api/me/questions", self.handle)
        app.router.add_get("/api/events/by-code/DEMO2026", self.handle)
        self.bad_csrf = False
        app.router.add_get("/api/csrf", self.handle)
        app.router.add_get("/api/events/7", self.handle)
        app.router.add_post("/api/events/7/join", self.handle)
        app.router.add_get("/ws", self.handle)
        server = TestServer(app, host="127.0.0.1")
        self.addAsyncCleanup(server.close)
        await server.start_server(ssl=tls)
        self.origin = f"https://localhost:{server.port}"

    async def handle(self, request):
        cookie = request.cookies.get("__Host-qkok-access")
        user = next((p.user_id for p in self.people if p.cookie == cookie), None)
        if not request.secure or user is None:
            raise web.HTTPUnauthorized()
        self.paths[user].append(request.path)
        if request.path == "/api/me":
            return web.json_response({"id": user})
        if request.path == "/api/me/questions":
            if not self.member or request.query.get("eventId") != "7":
                raise web.HTTPForbidden()
            return web.json_response([])
        if request.path == "/api/csrf":
            token = self.headers[user][service.CSRF_HEADER]
            response = web.json_response({"headerName": service.CSRF_HEADER, "token": token})
            response.set_cookie(
                service.CSRF_COOKIE,
                "different" if self.bad_csrf else token,
                secure=True,
                httponly=True,
                samesite="Lax",
            )
            return response
        if request.path.endswith("/join"):
            if request.cookies.get(service.CSRF_COOKIE) != self.headers[user][service.CSRF_HEADER]:
                raise web.HTTPForbidden()
            if request.headers.get("X-XSRF-TOKEN") != self.headers[user]["X-XSRF-TOKEN"]:
                raise web.HTTPForbidden()
        if request.path.endswith("/join") or request.path == "/api/events/7":
            return web.json_response(
                {"id": 7, "title": "시연", "status": self.status, "myRole": self.role}
            )
        if request.path != "/ws":
            return web.json_response({"id": 7, "status": self.status})
        if self.redirect:
            raise web.HTTPFound("/api/me")
        if request.headers.get("Origin") != self.origin:
            raise web.HTTPForbidden()
        ws = web.WebSocketResponse(protocols=["v12.stomp"])
        await ws.prepare(request)
        decoder = stomp.Decoder()
        destinations = set()
        async for message in ws:
            for frame in decoder.feed(message.data.encode()):
                self.commands.append(frame.command)
                if frame.command == "CONNECT":
                    if frame.headers.get("X-XSRF-TOKEN") != self.headers[user]["X-XSRF-TOKEN"]:
                        await ws.close()
                        return ws
                    if self.reply == "expired":
                        await ws.close(code=4401)
                        return ws
                    await ws.send_str(stomp.Frame(self.reply, {"version": "1.2"}).encode())
                elif frame.command == "SUBSCRIBE":
                    destinations.add(frame.headers["destination"])
                    if destinations == {"/user/queue/events", "/topic/events/7"}:
                        self.listeners[user] = ws
                        if self.approve:
                            await self.event(ws, "ack", type=self.approve, roomId=7, fromSeq=0)
                        if len(self.listeners) == len(self.people):
                            self.ready.set()
                elif frame.command == "SEND":
                    self.sent.append((user, frame.headers, json.loads(frame.body)))
                    if self.approve:
                        data = self.sent[-1][2]
                        at = "2026-12-20T07:31:00Z"
                        seq = len(self.sent)
                        await self.event(
                            ws,
                            "ack",
                            type="CHAT_ACCEPTED",
                            clientMsgId=data["clientMsgId"],
                            seq=seq,
                            acceptedAt=at,
                        )
                        for listener in self.listeners.values():
                            await self.event(
                                listener,
                                "room",
                                type="CHAT_BATCH",
                                roomId=7,
                                items=[
                                    {
                                        "seq": seq,
                                        "userId": user,
                                        "text": data["text"],
                                        "nickname": "시연",
                                        "acceptedAt": at,
                                    }
                                ],
                            )
                        continue
                    # 전송 본문을 그대로 돌려준다. 접수 결과와 AI 결과는 만들지 않는다.
                    echo = stomp.Frame("MESSAGE", {"subscription": "room"}, frame.body).encode()
                    for listener in self.listeners.values():
                        await listener.send_str(echo)
                elif frame.command == "DISCONNECT":
                    self.closed.add(user)
                    await ws.close()
        return ws

    async def open_session(self, stack, person):
        create = partial(aiohttp.ClientSession, connector=aiohttp.TCPConnector(ssl=self.trust))
        with patch.object(aiohttp, "ClientSession", create):
            return await stack.enter_async_context(service.session_for(self.origin, person))

    async def test_redirect_stops_before_connect(self):
        self.redirect = True
        async with asyncio.timeout(10), AsyncExitStack() as stack:
            session = await self.open_session(stack, self.people[0])
            with self.assertRaises(PermissionError):
                async with stomp.channel(session, self.origin, 7, self.headers[1]):
                    self.fail("주소가 바뀐 소켓이 열렸습니다.")
        self.assertEqual(self.paths[1], ["/ws"])
        self.assertFalse(self.listeners)

    async def test_chat_reaches_both_participants(self):
        with patch.dict("os.environ", {"QKOK_BASE_URL": ""}):
            settings, scenario, _ = config.load(ROOT / "config.example.yaml")
        settings = replace(settings, participant_count=2, duration_seconds=5)
        items = list(schedule.plan(settings, scenario))
        self.assertEqual({item.participant for item in items}, {1, 2})
        self.assertTrue(any(item.question_id for item in items))
        self.assertTrue(any(not item.question_id for item in items))
        service.check_participants(self.people, settings.participant_count)
        channels = {}
        async with asyncio.timeout(10), AsyncExitStack() as stack:
            for person in self.people:
                session = await self.open_session(stack, person)
                event = 7
                csrf = await service.enter(session, person, settings.join_code, event)
                channels[person.user_id] = await stack.enter_async_context(
                    stomp.channel(session, self.origin, event, csrf)
                )
            await self.ready.wait()
            for item in items:
                _, body = chat.outgoing(item.text)
                sender, _ = channels[item.participant]
                await sender.send_str(stomp.chat_frame(event, body).encode())
                for _, stream in channels.values():
                    self.assertEqual((await anext(stream)).body, body)

        self.assertEqual(self.closed, {1, 2})
        for paths in self.paths.values():
            self.assertEqual(
                paths,
                [
                    "/api/me",
                    "/api/events/by-code/DEMO2026",
                    "/api/csrf",
                    "/api/events/7/join",
                    "/api/events/7",
                    "/ws",
                ],
            )
        self.assertEqual(len(items), len(self.sent))
        for item, (user, headers, payload) in zip(items, self.sent, strict=True):
            self.assertEqual(user, item.participant)
            self.assertEqual(headers["destination"], "/app/events/7/chat")
            self.assertEqual(set(headers), {"destination", "content-type", "content-length"})
            self.assertEqual(set(payload), {"clientMsgId", "text"})
            self.assertEqual(UUID(payload["clientMsgId"]).version, 4)
            self.assertEqual(payload["text"], item.text)

    async def test_wrong_room_or_csrf_stops_before_join(self):
        async with AsyncExitStack() as stack:
            person = self.people[0]
            session = await self.open_session(stack, person)
            with self.assertRaises(PermissionError):
                await service.enter(session, person, "DEMO2026", 8)
            self.bad_csrf = True
            with self.assertRaises(PermissionError):
                await service.enter(session, person, "DEMO2026", 7)
            self.assertNotIn("/api/events/7/join", self.paths[1])

    async def probe(self, mode="ws-check"):
        settings, scenario, labels = config.load(ROOT / "config.example.yaml")
        settings = replace(
            settings, participant_count=2, base_url=self.origin, connections_per_second=10
        )
        make_session = aiohttp.ClientSession

        def trusted(**kwargs):
            return make_session(connector=aiohttp.TCPConnector(ssl=self.trust), **kwargs)

        with (
            patch.object(aiohttp, "ClientSession", trusted),
            patch.object(session_check, "read_batch", return_value=(7, self.people, float("inf"))),
            redirect_stdout(io.StringIO()) as output,
        ):
            result = await session_check.run(settings, scenario, labels, None, mode)
        self.assertNotIn("test-only", output.getvalue())
        return result, output.getvalue()

    async def test_probe_connects_without_join_subscribe_or_send(self):
        result, message = await self.probe()
        self.assertEqual(result, 0)
        self.assertIn("구독 승인·접수·전파·AI 미검증", message)
        self.assertEqual(self.commands, ["CONNECT", "DISCONNECT"] * 2)
        self.assertEqual(self.closed, {1, 2})
        for paths in self.paths.values():
            self.assertEqual(
                paths,
                ["/api/me", "/api/events/by-code/DEMO2026", "/api/events/7", "/api/csrf", "/ws"],
            )

    async def test_probe_rejects_wrong_role_and_bad_csrf_before_socket(self):
        self.role = "HOST"
        self.assertEqual((await self.probe())[0], 1)
        self.role = "PARTICIPANT"
        self.bad_csrf = True
        self.assertEqual((await self.probe())[0], 1)
        self.assertNotIn("/ws", self.paths[1])
        self.assertEqual(self.paths[2], [])

    async def test_probe_stops_on_expiry_or_error(self):
        self.reply = "expired"
        result, message = await self.probe()
        self.assertEqual(result, 1)
        self.assertIn("4401", message)
        self.reply = "ERROR"
        self.assertEqual((await self.probe())[0], 1)
        self.assertEqual(self.commands, ["CONNECT", "CONNECT"])
        self.assertEqual(self.paths[2], [])

    async def test_scheduled_can_join_but_not_connect(self):
        self.status = "SCHEDULED"
        self.assertEqual((await self.probe("join"))[0], 0)
        self.assertEqual((await self.probe())[0], 1)
        self.assertIn("/api/events/7/join", self.paths[1])
        self.assertNotIn("/ws", self.paths[1])

    async def test_ended_existing_member_can_read_but_cannot_join_or_connect(self):
        self.status = "ENDED"
        self.assertIn("ENDED", (await self.probe("check"))[1])
        self.assertEqual((await self.probe("join"))[0], 1)
        self.assertEqual((await self.probe())[0], 1)
        result, message = await self.probe("questions")
        self.assertEqual(result, 1)
        self.assertIn("미관측", message)
        for paths in self.paths.values():
            self.assertIn("/api/me/questions", paths)
            self.assertNotIn("/api/events/7/join", paths)
            self.assertNotIn("/api/csrf", paths)
            self.assertNotIn("/ws", paths)
        self.member = False
        result, message = await self.probe("questions")
        self.assertEqual(result, 1)
        self.assertIn("중단", message)
        self.assertNotIn("미관측", message)

    async def test_unknown_event_state_stops_before_join(self):
        self.status = "UNKNOWN"
        self.assertEqual((await self.probe("join"))[0], 1)
        self.assertNotIn("/api/csrf", self.paths[1])

    async def event(self, ws, channel, **data):
        await ws.send_str(
            stomp.Frame("MESSAGE", {"subscription": channel}, json.dumps(data).encode()).encode()
        )

    async def live_probe(self, approval):
        self.approve = approval
        settings, scenario, _ = config.load(ROOT / "config.example.yaml")
        settings = replace(
            settings,
            participant_count=2,
            base_url=self.origin,
            connections_per_second=10,
            duration_seconds=1,
            messages_per_second=2,
        )
        create = aiohttp.ClientSession

        def trusted(**kwargs):
            return create(connector=aiohttp.TCPConnector(ssl=self.trust), **kwargs)

        with (
            patch.object(aiohttp, "ClientSession", trusted),
            patch.object(live, "read_batch", return_value=(7, self.people, float("inf"))),
            redirect_stdout(io.StringIO()) as output,
        ):
            code = await live.live(settings, scenario)
        self.assertNotIn("test-only", output.getvalue())
        return code, output.getvalue()

    async def test_live_requires_approval_and_counts_all_clients(self):
        code, output = await self.live_probe("ROOM_JOINED")
        self.assertEqual(code, 0)
        self.assertEqual(len(self.sent), 2)
        self.assertIn("'수신': 4", output)
        self.assertEqual(self.closed, {1, 2})
        self.assertTrue(all(set(data) == {"clientMsgId", "text"} for _, _, data in self.sent))

    async def test_failed_approval_stops_without_sending(self):
        code, _ = await self.live_probe("ROOM_JOIN_FAILED")
        self.assertEqual(code, 1)
        self.assertFalse(self.sent)
        self.assertEqual(self.closed, set(self.listeners))

    async def test_scheduled_live_does_not_join(self):
        self.status = "SCHEDULED"
        code, _ = await self.live_probe("ROOM_JOINED")
        self.assertEqual(code, 1)
        self.assertFalse(self.sent)
        self.assertNotIn("/api/events/7/join", self.paths[1])
