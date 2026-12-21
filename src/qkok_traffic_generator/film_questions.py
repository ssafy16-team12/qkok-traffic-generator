"""시연용 질문 발화의 접수 시각을 내 질문 API와 대조한다."""

import asyncio
import math
import time
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import aiohttp

from .config import read_yaml, validate_text
from .measure import distribution
from .observations import fetch_questions, positive_id, validate

SCENES = ("questions", "answer", "encore")


def load_samples(path):
    source = read_yaml(path)
    if set(source) != {*SCENES, "expected"} or not all(
        isinstance(section, dict) and section for section in source.values()
    ):
        raise ValueError("촬영 질문 장면과 기대 관계를 확인하세요.")
    expected = {}
    for label, keys in source.pop("expected").items():
        validate_text(label)
        if not isinstance(keys, list) or not keys:
            raise ValueError("기대 묶음마다 질문 ID 목록이 필요합니다.")
        for key in keys:
            validate_text(key)
            if key in expected:
                raise ValueError("하나의 질문에 기대 묶음을 여러 번 지정할 수 없습니다.")
            expected[key] = label
    texts = {}
    for scene in source.values():
        for key, text in scene.items():
            validate_text(key)
            validate_text(text)
            if key in texts:
                raise ValueError("장면별 질문 ID는 전체에서 고유해야 합니다.")
            texts[key] = text
    if expected.keys() != texts.keys():
        raise ValueError("질문 표본과 기대 관계의 ID를 대조하세요.")
    return source, texts, expected


@dataclass(repr=False)
class Sample:
    label: str
    sent_at: float
    state: str = "unchecked"
    group: int | None = None
    delay: float | None = None


class Questions:
    def __init__(self, event: int, sessions: dict[int, aiohttp.ClientSession], path: Path):
        if not positive_id(event):
            raise ValueError("행사 번호를 확인하세요.")
        self.scenes, self.texts, self.expected = load_samples(path)
        self.event = event
        self.sessions = sessions
        self.queue = deque()
        self.by_user = {}
        self.errors = 0

    def samples(self, scene: str) -> list[tuple[str, str]]:
        return list(self.scenes[scene].items())

    def track(self, question_id: str, user_id: int, text: str, sent_at: float, accepted_at: str):
        """CHAT_ACCEPTED와 연결된 발화만 등록한다. 재사용한 표본도 별도 접수로 센다."""
        at = datetime.fromisoformat(accepted_at)
        if (
            at.tzinfo is None
            or not positive_id(user_id)
            or user_id not in self.sessions
            or self.texts.get(question_id) != text
            or not math.isfinite(sent_at)
        ):
            raise ValueError("발화 표본과 개인 접수 정보를 확인하세요.")
        if user_id not in self.by_user:
            self.queue.appendleft(user_id)
            self.by_user[user_id] = defaultdict(list)
        entries = self.by_user[user_id][text, at]
        entries.append(Sample(self.expected[question_id], sent_at))
        if len(entries) > 1:
            for item in entries:
                item.state, item.group, item.delay = "ambiguous", None, None

    async def _read(self, session):
        try:
            async with asyncio.timeout(3):
                rows = await fetch_questions(session, self.event)
            seen = set()
            for row in rows:
                validate(row, seen)
            return rows
        except (aiohttp.ClientError, OSError, ValueError, TypeError, OverflowError, RecursionError):
            return None

    async def snapshot(self):
        """단독 장면에서는 기존 발화 전체를 읽고 이번 촬영의 지연·기대값 대조는 생략한다."""
        sessions = list(self.sessions.values())
        groups = set()
        grouped = pending = failed = 0
        for start in range(0, len(sessions), 3):
            tasks = []
            async with asyncio.TaskGroup() as batch:
                for session in sessions[start : start + 3]:
                    if start or tasks:
                        await asyncio.sleep(0.1)
                    tasks.append(batch.create_task(self._read(session)))
            for task in tasks:
                rows = task.result()
                if rows is None:
                    failed += 1
                    continue
                for row in rows:
                    if row["groupId"] is not None:
                        groups.add(row["groupId"])
                        grouped += 1
                    else:
                        pending += 1
        return {
            "users": len(sessions),
            "checked_users": len(sessions) - failed,
            "lookup_failed": failed,
            "errors": failed,
            "grouped": grouped,
            "groups": len(groups),
            "pending_or_failed": pending,
        }

    async def refresh(self):
        """한 번에 최대 12명, 동시에 3명까지만 읽는다. 장면 루프가 주기를 정한다."""
        users = []
        for _ in range(min(12, len(self.queue))):
            user = self.queue.popleft()
            self.queue.append(user)
            users.append(user)
        for start in range(0, len(users), 3):
            async with asyncio.TaskGroup() as tasks:
                for user in users[start : start + 3]:
                    tasks.create_task(self._observe(user))

    async def _observe(self, user):
        # 요청 도중 추가로 접수한 질문을 빈 응답으로 잘못 처리하지 않는다.
        keys = list(self.by_user[user])
        rows = await self._read(self.sessions[user])
        if rows is None:
            self.errors += 1
            for key in keys:
                for item in self.by_user[user][key]:
                    item.state, item.group = "lookup_failed", None
            return

        now = time.monotonic()
        matches = defaultdict(list)
        for row in rows:
            key = row["text"], datetime.fromisoformat(row["askedAt"])
            matches[key].append((row["groupId"], row["groupStatus"]))
        for key in keys:
            samples = self.by_user[user][key]
            hits = matches[key]
            if len(samples) != 1 or len(hits) > 1:
                for item in samples:
                    item.state, item.group, item.delay = "ambiguous", None, None
                continue
            item = samples[0]
            if not hits:
                item.state, item.group = "unseen", None
                continue
            item.group, status = hits[0]
            item.state = status.lower() if status else "pending_or_failed"
            if item.group is not None and item.delay is None:
                item.delay = now - item.sent_at

    def report(self):
        """첫 관측 지연은 누적하고 묶음 관계는 각 발화자의 최근 조회로만 판단한다."""
        states = Counter()
        groups = defaultdict(set)
        labels = defaultdict(set)
        delays = []
        for entries in self.by_user.values():
            for samples in entries.values():
                for item in samples:
                    states[item.state] += 1
                    if item.group is not None:
                        groups[item.label].add(item.group)
                        labels[item.group].add(item.label)
                    if item.delay is not None:
                        delays.append(item.delay)
        return {
            "tracked": states.total(),
            "grouped": states["open"] + states["answering"] + states["answered"],
            "groups": len(labels),
            "answering": states["answering"],
            "answered": states["answered"],
            "unchecked": states["unchecked"],
            "unseen": states["unseen"],
            "pending_or_failed": states["pending_or_failed"],
            "ambiguous": states["ambiguous"],
            "lookup_failed": states["lookup_failed"],
            "errors": self.errors,
            "split_groups": sum(len(ids) > 1 for ids in groups.values()),
            "merged_groups": sum(len(names) > 1 for names in labels.values()),
            "observed_ms": distribution(delays),
        }
