import unittest
from dataclasses import replace

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from yarl import URL

from qkok_traffic_generator.service import (
    Participant,
    check_participants,
    event_by_code,
    identify,
    join,
    session_for,
    validate_visit,
)


class ParticipantTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.origin = "https://demo.example.invalid"
        self.first = Participant(1, "first-placeholder")
        self.second = Participant(2, "second-placeholder")

    def test_identity_uniqueness_and_redaction(self):
        check_participants([self.first, self.second], 2)
        for person in (replace(self.first, user_id=2), replace(self.second, user_id=1)):
            with self.assertRaises(ValueError):
                check_participants([self.first, person], 2)
        self.assertNotIn(self.first.cookie, repr(self.first))

    async def test_secure_host_only_cookie_isolation(self):
        async with (
            session_for(self.origin, self.first) as a,
            session_for(self.origin, self.second) as b,
        ):
            for client, person in ((a, self.first), (b, self.second)):
                jar = client.cookie_jar
                for url in ("https://demo.example.invalid/api/me", "wss://demo.example.invalid/ws"):
                    self.assertEqual(
                        jar.filter_cookies(URL(url))["__Host-qkok-access"].value, person.cookie
                    )
                for url in ("http://demo.example.invalid", "https://other.demo.example.invalid"):
                    self.assertFalse(jar.filter_cookies(URL(url)))
        self.assertTrue(a.closed and b.closed)

    async def test_local_rest_sequence(self):
        app = web.Application()
        calls = []

        async def handler(request):
            calls.append((request.method, request.path))
            if request.path == "/api/me":
                return web.json_response({"id": 1})
            if request.path.endswith("join"):
                if request.headers.get("X-XSRF-TOKEN") != "placeholder":
                    raise web.HTTPForbidden()
                return web.json_response({"id": 7, "myRole": "PARTICIPANT", "status": "LIVE"})
            if request.path == "/api/events/7":
                return web.json_response({"id": 7, "myRole": "PARTICIPANT", "status": "LIVE"})
            return web.json_response(
                {"id": 7, "status": "LIVE" if request.path.endswith("DEMO2026") else "ENDED"}
            )

        app.router.add_route("*", "/{tail:.*}", handler)
        async with TestClient(TestServer(app)) as client:
            await identify(client, self.first)
            event_id, status = await event_by_code(client, "DEMO2026")
            self.assertEqual(status, "LIVE")
            with self.assertRaises(ValueError):
                await join(client, event_id, {})
            await join(client, event_id, {"X-XSRF-TOKEN": "placeholder"})
            self.assertEqual(
                calls,
                [
                    ("GET", "/api/me"),
                    ("GET", "/api/events/by-code/DEMO2026"),
                    ("POST", "/api/events/7/join"),
                    ("GET", "/api/events/7"),
                ],
            )
            with self.assertRaises(PermissionError):
                await identify(client, self.second)
            self.assertEqual(await event_by_code(client, "OLD"), (7, "ENDED"))

    def test_visit_must_match(self):
        valid = {"id": 1, "myRole": "PARTICIPANT", "status": "LIVE"}
        for changed in (
            {"id": True},
            {"id": 2},
            {"myRole": "HOST"},
            {"status": "SCHEDULED"},
            {"status": "ENDED"},
        ):
            with self.assertRaises(PermissionError):
                validate_visit(valid | changed, 1)
        with self.assertRaises(PermissionError):
            validate_visit(None, 1)
