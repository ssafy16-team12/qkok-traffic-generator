"""Linux/WSL의 터미널에서 읽는다. 촬영 시계만 멈추고 수신과 인증 시계는 유지한다."""

import asyncio
import os
import sys
import time


class Stop(Exception):
    pass


class Control:
    def __init__(self):
        self.on_pause = None
        self.generation = 0
        self.paused = None
        self.offset = 0.0
        self.changed = asyncio.Event()
        self.waiting = False
        self.cue = ""

    def now(self):
        return (self.paused if self.paused is not None else time.monotonic()) - self.offset

    def command(self, key):
        if key == "q":
            raise Stop
        if key == "p" and self.paused is None:
            if self.on_pause:
                self.on_pause(True)
            self.generation += 1
            self.paused = time.monotonic()
            print("일시정지 | 수신 및 로그인 시계 유지", flush=True)
        elif key == "r" and self.paused is not None:
            if self.on_pause:
                self.on_pause(False)
            self.offset += time.monotonic() - self.paused
            self.paused = None
            print("재개", flush=True)
        elif key == "n" and self.paused is None and self.waiting:
            self.waiting = False
        self.changed.set()

    async def until(self, deadline):
        while True:
            self.changed.clear()
            if self.paused is not None:
                await self.changed.wait()
                continue
            remaining = deadline - self.now()
            if remaining <= 0:
                return
            try:
                async with asyncio.timeout(remaining):
                    await self.changed.wait()
            except TimeoutError:
                pass

    async def gate(self, cue):
        self.cue = cue
        self.waiting = True
        print(f"대기 | {cue} | n 다음 · p 정지 · r 재개 · q 중단 (Enter)", flush=True)
        while self.waiting or self.paused is not None:
            self.changed.clear()
            await self.changed.wait()
        self.cue = ""

    async def listen(self):
        loop = asyncio.get_running_loop()
        fd = sys.stdin.fileno()
        ready = asyncio.Event()
        # 읽기 이벤트가 중복 통지돼도 두 번째 read에서 수신 루프를 막지 않는다.
        was_blocking = os.get_blocking(fd)
        loop.add_reader(fd, ready.set)
        pending = b""
        try:
            os.set_blocking(fd, False)
            while True:
                await ready.wait()
                ready.clear()
                try:
                    chunk = os.read(fd, 1024)
                except BlockingIOError:
                    continue
                if not chunk:
                    raise Stop
                pending += chunk
                while b"\n" in pending:
                    line, pending = pending.split(b"\n", 1)
                    self.command(line.strip().lower().decode("ascii", "replace"))
                if len(pending) > 1024:
                    raise Stop
        finally:
            loop.remove_reader(fd)
            os.set_blocking(fd, was_blocking)
