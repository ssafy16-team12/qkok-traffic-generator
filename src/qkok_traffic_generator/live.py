"""격리된 행사 한 곳에서 실제 참가자 세션과 발화 시간표를 실행한다."""

import asyncio
import json
import time
from functools import partial
from pathlib import Path

from . import service, stomp
from .events import Listener, Room
from .schedule import plan
from .session_check import read_batch


class Run:
    heartbeat_tolerance = 2

    def __init__(self, settings, event, people, expiry):
        self.resolver = None
        self.ssl_context = True
        self.settings = settings
        self.people = people
        self.expiry = expiry
        self.room = Room(event)
        self.sockets = {}
        self.sessions = {}
        self.closing = False
        self.ready = asyncio.Event()
        self.connect_lock = asyncio.Lock()
        self.next_socket = 0.0
        self.retries = 0
        self.observer = None
        self.joined = 0
        self.phase = "입장"

    def check_time(self, seconds=0):
        if time.time() + seconds >= self.expiry:
            raise PermissionError("남은 로그인 시간 부족")

    async def participant(self, person):
        cfg = self.settings
        event = self.room.event
        user = person.user_id
        self.check_time()
        async with service.session_for(
            cfg.base_url, person, resolver=self.resolver, ssl_context=self.ssl_context
        ) as session:
            await service.identify(session, person)
            if await service.event_by_code(session, cfg.join_code) != (event, "LIVE"):
                raise PermissionError("행사 불일치 또는 LIVE 아님")
            headers = await service.csrf_headers(session)
            await service.join(session, event, headers)
            self.joined += 1
            # REST 응답이 동시에 끝나더라도 소켓 연결을 몰아서 시작하지 않는다.
            async with self.connect_lock:
                await asyncio.sleep(max(0, self.next_socket - time.monotonic()))
                self.check_time()
                self.next_socket = time.monotonic() + 1 / cfg.connections_per_second
            async with stomp.channel(
                session, cfg.base_url, event, headers, tolerance=self.heartbeat_tolerance
            ) as (socket, stream):
                self.sessions[user] = session
                listener = Listener(self.room, user)
                async with asyncio.timeout(10):
                    while not listener.ready:
                        listener.handle(await anext(stream), time.monotonic())
                        if self.room.results.ended:
                            raise ConnectionError("행사 종료")
                self.sockets[user] = socket
                if person == self.people[0]:
                    self.observer = session
                if len(self.sockets) == len(self.people):
                    self.ready.set()
                async for frame in stream:
                    listener.handle(frame, time.monotonic())
                    if self.closing and self.room.results.ended:
                        return
                    if self.room.results.ended or user not in self.room.results.active:
                        raise ConnectionError("행사 종료 또는 입장 권한 상실")
                raise ConnectionError("수신 중단")

    async def send(self, user, body):
        self.check_time()
        frame = stomp.chat_frame(self.room.event, body)
        async with asyncio.timeout(5):
            await self.sockets[user].send_str(frame.encode())

    async def play(self, items):
        results = self.room.results
        start = time.monotonic()
        end = start + self.settings.duration_seconds
        interval = 1 / self.settings.messages_per_second
        next_send = start
        cooldown = {}
        retry = {}
        index = 0

        def eligible(user):
            return max(cooldown.get(user, 0), results.blocked_until.get(user, 0))

        while True:
            now = time.monotonic()
            if now >= end:
                break
            # 응답이 도착한 ID는 다시 보내지 않는다. 모든 시도에 같은 속도 제한을 적용한다.
            for key in list(retry):
                if key not in results.pending or now >= retry[key][1]:
                    del retry[key]
            item = items[index] if index < len(items) else None

            when = end
            if item:
                user = self.people[item.participant - 1].user_id
                when = min(end, max(start + item.at, eligible(user)))
            repeat = None
            for key, (due, until, _) in retry.items():
                other = results.pending[key].user
                at = max(due, eligible(other))
                if at < when and at < until:
                    when, user, repeat = at, other, key
            due = min(end, max(next_send, when))
            if now < due:
                # 대기 중 거절·접수로 조건이 바뀔 수 있어 깨어난 뒤 다시 판정한다.
                await asyncio.sleep(min(due - now, 0.25))
                continue
            if results.ended or user not in results.active:
                raise PermissionError("전송 권한 없음")
            if repeat is None:
                key = await results.send(partial(self.send, user), user, item.text, now)
                index += 1
                retry[key] = (now + 3, now + 60, 1)
            else:
                pending = results.pending[repeat]
                body = json.dumps({"clientMsgId": repeat, "text": pending.text}).encode()
                await self.send(user, body)
                self.retries += 1
                _, until, backoff = retry[repeat]
                retry[repeat] = (now + 3 + backoff, until, backoff * 2)
            next_send = now + interval
            cooldown[user] = now + 1.3

    def progress(self):
        results = self.room.results
        print(
            f"{self.phase} | 입장 {self.joined}/{len(self.people)}명 | 구독 승인 {len(self.sockets)}명"
            f" | 발화 {results.sent} | 재시도 {self.retries} | 접수 {len(results.accepted)}"
            f" | 거절 {sum(results.rejected.values())} | 미확인 {len(results.pending)}",
            flush=True,
        )

    async def monitor(self):
        while True:
            await asyncio.sleep(5)
            self.progress()
            if self.phase == "채팅":
                await service.verify_visit(self.observer, self.room.event)

    async def before_entry(self):
        """촬영 일시정지 중에는 새 입장을 시작하지 않는다."""

    async def execute(self, items):
        cfg = self.settings
        self.check_time(
            (len(self.people) - 1) / cfg.connections_per_second + cfg.duration_seconds + 3
        )
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(self.monitor())]
            for index, person in enumerate(self.people):
                if index:
                    await asyncio.sleep(1 / cfg.connections_per_second)
                await self.before_entry()
                tasks.append(group.create_task(self.participant(person)))
            self.phase = "구독 대기"
            async with asyncio.timeout(60):
                await self.ready.wait()
            # 입장 대기 중 행사가 끝났을 수 있다. 서버의 종료 이벤트 유무에 의존하지 않는다.
            await service.verify_visit(self.observer, self.room.event)
            self.check_time(cfg.duration_seconds + 3)
            self.phase = "채팅"
            self.progress()
            await self.play(items)
            self.phase = "응답 대기"
            await asyncio.sleep(3)
            for task in tasks:
                task.cancel()


async def live(settings, scenario):
    try:
        event, people, expiry = read_batch(Path.home() / ".qkok-demo-cookies.tsv", settings)
    except (ValueError, OSError, OverflowError, AttributeError):
        print("시연 로그인 파일의 권한·출처·인원·만료 시간을 확인하세요.")
        return 2
    items = list(plan(settings, scenario))
    if not items:
        print("전송할 채팅이 없습니다.")
        return 2
    run = Run(settings, event, people, expiry)
    completed = False
    try:
        await run.execute(items)
        completed = True
    except (ExceptionGroup, OSError, ValueError):
        # 네트워크 오류와 중첩된 작업 예외에는 인증 정보가 들어갈 수 있다.
        print(f"{run.phase} 중단 | 로그인 수명·행사 상태·구독 및 서버 응답을 확인하세요.")
    finally:
        run.progress()
        summary = run.room.results.summary()
        unsent = len(items) - run.room.results.sent
        print(f"미발화 {unsent} | {summary} | 수신은 구독자별 합계 | 저장·AI 별도 검증")
    return int(
        not completed
        or bool(
            unsent
            or summary["미확인"]
            or summary["거절"]
            or summary["미수신"]
            or summary["중복"]
            or summary["역순"]
        )
    )
