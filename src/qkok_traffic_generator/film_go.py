"""장면과 읽기 전용 관측은 Python, 실제 입장·소켓·발화 대조는 Go가 맡는다."""

import asyncio
import json
import os
import time
from dataclasses import dataclass

import aiohttp
from yarl import URL

from . import go_load, service
from .film import Film
from .resources import Resources


@dataclass(repr=False)
class Viewer:
    client: aiohttp.ClientSession
    person: service.Participant

    def get(self, path, *, allow_redirects, params=None):
        if allow_redirects or not path.startswith("/api/"):
            raise PermissionError
        return self.client.get(
            path,
            params=params,
            allow_redirects=False,
            cookies={"__Host-qkok-access": self.person.cookie},
        )


class GoFilm(Film):
    engine = "go"

    def __init__(self, *args):
        super().__init__(*args)
        self.binary = go_load.executable()
        self.current = super().stats()
        self.ordinal = 0
        self.lock = asyncio.Lock()
        self.status = None

    def stats(self):
        return self.current

    def update(self, row):
        self.joined = row.get("joined", self.joined)
        if "approved" in row:
            self.current["approved"] = row["approved"]
        if "stats" in row:
            self.current = row["stats"]
            self.room.results.accepted_details = {
                int(k): (None, stamp) for k, stamp in self.current.pop("accepted_at").items()
            }
            self.room.results.ended = self.current["event_ended"]
        if row["op"] == "final":
            self.status = row["status"]

    async def receive(self, expected):
        while line := await self.worker.stdout.readline():
            row = json.loads(line)
            self.update(row)
            if row["op"] == "entry":
                continue
            if self.status is not None:
                if self.closing and (self.room.results.ended or self.status == "verify"):
                    # REST 종료 확인과 종료 프레임·주기 검증은 순서가 다를 수 있다.
                    return row
                if expected != "final" or self.status != "done":
                    raise ConnectionError
            if row["op"] != expected:
                raise ConnectionError
            return row
        raise ConnectionError

    def write(self, op, **kwargs):
        data = json.dumps({"op": op, **kwargs}, ensure_ascii=False)
        self.worker.stdin.write(data.encode() + b"\n")

    async def refresh_stats(self):
        async with self.lock:
            if self.status is None:
                self.write("stats")
                async with asyncio.timeout(10):
                    await self.receive("stats")
        return self.stats()

    async def poll_worker(self):
        # Go가 대기 중에도 5초마다 LIVE와 역할을 확인한다.
        while True:
            await asyncio.sleep(0.5)
            if self.sessions and not self.closing:
                await self.refresh_stats()

    async def dispatch(self, items, due, slot, step, burst):
        async with self.lock:
            self.check_time(5)
            now = time.monotonic()
            lag = self.control.now() - due
            allowed = [
                (item, self.people[item.participant - 1].user_id)
                for item in items
                if now - self.last_send.get(self.people[item.participant - 1].user_id, -10) >= 1.3
            ]
            if not allowed or lag >= slot or self.control.paused is not None:
                step["missed"] += len(items)
                return
            self.write(
                "send",
                burst=burst,
                deadline=time.time_ns() + int((slot - lag) * 1e9),
                actions=[{"participant": m.participant, "text": m.text} for m, _ in allowed],
            )
            async with asyncio.timeout(slot + 5):
                count = (await self.receive("sent"))["count"]
            if not 0 <= count <= len(allowed):
                raise ConnectionError
            step["missed"] += len(items) - count
            step["sent"] += count
            for item, user in allowed[:count]:
                self.ordinal += 1
                self.send_lags.append(lag)
                self.last_send[user] = time.monotonic()
                if item.question_id:
                    self.question_keys[self.ordinal] = (item.question_id, user, item.text, now)

    async def settle(self):
        await super().settle()
        if self.current["sent"] != self.ordinal:
            raise ConnectionError

    async def finish(self):
        # 호스트가 종료하면 워커가 REST 확인보다 먼저 끝날 수 있다.
        self.resources.pids.pop("worker", None)
        self.control.on_pause = None
        await super().finish()

    async def run_scenes(self, items, client):
        batch = (self.room.event, self.people, self.expiry)
        self.worker.stdin.write(go_load.payload(self.settings, "film", batch, []))
        self.control.on_pause = lambda paused: self.write("pause" if paused else "resume")
        if self.control.paused is not None:
            self.control.on_pause(True)
        await self.worker.stdin.drain()
        await self.receive("ready")
        self.joined = len(self.people)
        await self.refresh_stats()
        if self.current["approved"] != len(self.people):
            raise ConnectionError
        self.sessions.update({p.user_id: Viewer(client, p) for p in self.people})
        self.observer = next(iter(self.sessions.values()))
        self.phase = "채팅"
        self.check_time(self.settings.duration_seconds + 3)
        async with asyncio.TaskGroup() as group:
            poll = group.create_task(self.poll_worker())
            await self.play(items)
            async with self.lock:
                poll.cancel()
        self.closing = True
        self.control.on_pause = None
        async with self.lock:
            if self.status is None:
                self.resources.pids.pop("worker", None)
                if not self.worker.stdin.is_closing():
                    self.write("stop")
                async with asyncio.timeout(10):
                    await self.receive("final")
        if self.status != "done" and not self.confirmed_end:
            raise ConnectionError

    async def execute(self, items):
        env = {k: os.environ[k] for k in ("SSL_CERT_FILE", "SSL_CERT_DIR") if k in os.environ}
        async with aiohttp.ClientSession(
            base_url=self.settings.base_url,
            cookie_jar=aiohttp.DummyCookieJar(),
            trace_configs=[service.OriginGuard(URL(self.settings.base_url))],
            connector=aiohttp.TCPConnector(resolver=self.resolver, limit=64),
            timeout=aiohttp.ClientTimeout(total=10),
        ) as client:
            self.worker = await asyncio.create_subprocess_exec(
                self.binary,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                env=env,
                limit=4 << 20,
            )
            try:
                self.resources = Resources({**self.resources.pids, "worker": self.worker.pid})
                async with asyncio.TaskGroup() as group:
                    monitor = group.create_task(self.monitor())
                    await self.run_scenes(items, client)
                    monitor.cancel()
            finally:
                self.control.on_pause = None
                self.resources.pids.pop("worker", None)
                self.worker.stdin.close()
                try:
                    async with asyncio.timeout(6):
                        while line := await self.worker.stdout.readline():
                            self.update(json.loads(line))
                        await self.worker.wait()
                finally:
                    if self.worker.returncode is None:
                        self.worker.kill()
                        await self.worker.wait()
            if self.worker.returncode:
                raise ConnectionError

    def report_film(self, reason):
        if not reason and any(step.get("skipped_closed") for step in self.steps):
            reason = "skipped_closed"
        return {**super().report_film(reason), "worker_status": self.status}
