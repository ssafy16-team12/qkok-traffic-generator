"""영상에 맞출 단조 시각과 가상 참여자의 누적 관측값만 기록한다."""

import asyncio
import hashlib
import json
import os
import re
import time
from contextlib import contextmanager
from pathlib import Path


def boot_tag():
    return hashlib.sha256(Path("/proc/sys/kernel/random/boot_id").read_bytes()).hexdigest()[:16]


@contextmanager
def open_timeline(take):
    if take is None:
        yield None
        return
    meta = json.loads((take / "record.json").read_text(encoding="utf-8"))
    if (
        meta["version"] != 1
        or meta["boot"] != boot_tag()
        or meta["state"] != "recording"
        or not re.fullmatch("[0-9a-f]{32}", meta["id"])
        or not 0 < meta["start_ns"] <= time.monotonic_ns()
    ):
        raise ValueError
    fd = os.open(take / "timeline.jsonl", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        yield Timeline(stream, meta["id"])


class Timeline:
    def __init__(self, stream, take_id):
        self.stream = stream
        self.take_id = take_id

    def sample(self, film, status=None):
        stats = film.stats()
        ai = film.questions.report()
        row = {
            "version": 1,
            "id": self.take_id,
            "mono_ns": time.monotonic_ns(),
            "engine": film.engine,
            "scene": film.scene,
            "paused": film.control.paused is not None,
            "waiting": film.control.waiting,
            "status": status,
            "target": len(film.people),
            "joined": film.joined,
            "rejected": sum(stats["rejected"].values()),
            **{k: stats[k] for k in ("approved", "sent", "accepted", "unconfirmed", "received")},
            **{k: ai[k] for k in ("tracked", "grouped", "groups")},
        }
        print(json.dumps(row), file=self.stream, flush=True)

    async def follow(self, film):
        while True:
            await asyncio.sleep(0.5)
            self.sample(film)
