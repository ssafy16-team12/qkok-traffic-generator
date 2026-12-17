"""SPEC 4장에 맞춰 방별 참여 시각과 인원을 구성한다. 네트워크 실행과 분리한다."""

import asyncio
import random
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .config import read_yaml, validate_text

PROFILES = {"normal": "평시 채팅", "first-come": "선착순 채팅", "announcement": "당첨 발표 조회"}


@dataclass(frozen=True)
class Scale:
    stages: tuple[int, ...]
    stage: int
    rooms: int
    connections_per_second: float
    seed: int
    phrases: dict[str, tuple[str, ...]]

    @property
    def people(self) -> int:
        return self.stages[self.stage - 1]


def load_scale(path: Path, stage: int | None, rooms: int | None) -> Scale:
    data = read_yaml(path)
    if set(data) != {
        "stages",
        "stage",
        "rooms",
        "connections_per_second",
        "seed",
        "normal",
        "first-come",
    }:
        raise ValueError("규모 설정은 scale.example.yaml과 대조하세요.")
    steps = data["stages"]
    if (
        not isinstance(steps, list)
        or not steps
        or any(type(n) is not int or not 100 <= n <= 10000 or n % 100 for n in steps)
        or steps != sorted(set(steps))
    ):
        raise ValueError("stages는 방당 100~10000명 사이 100명 단위의 오름차순 목록입니다.")
    selected = data["stage"] if stage is None else stage
    count = data["rooms"] if rooms is None else rooms
    rate = data["connections_per_second"]
    if type(selected) is not int or not 1 <= selected <= len(steps):
        raise ValueError("stage는 목록의 첫 단계(1)부터 마지막 단계까지 선택하세요.")
    if type(count) is not int or count not in (1, 2):
        raise ValueError("rooms는 1 또는 2입니다.")
    if type(rate) not in (float, int) or not 0.1 <= rate <= 20000:
        raise ValueError("초당 전체 연결 준비 인원은 0.1~20000입니다.")
    if type(data["seed"]) is not int:
        raise ValueError("seed는 정수여야 합니다.")
    phrases = {}
    for key in ("normal", "first-come"):
        values = data[key]
        if not isinstance(values, list) or not values:
            raise ValueError("상황별 일반 채팅 목록이 필요합니다.")
        for value in values:
            validate_text(value)
        if len(set(values)) != len(values):
            raise ValueError("한 목록에 같은 문장이 두 번 들어 있습니다.")
        phrases[key] = tuple(values)
    return Scale(tuple(steps), selected, count, rate, data["seed"], phrases)


@dataclass(frozen=True)
class Action:
    room: int
    participant: int
    at: float
    text: str | None  # 조회 계획에는 채팅 본문이 없다.


def target(people: int, profile: str) -> tuple[int, int]:
    if profile not in PROFILES:
        raise ValueError("알 수 없는 시연 상황입니다.")
    return (people // 100, 60) if profile == "normal" else (people // 2, 3)


def build(scale: Scale, profile: str) -> list[Action]:
    size, seconds = target(scale.people, profile)
    actions = []
    for room in range(1, scale.rooms + 1):
        rng = random.Random(scale.seed + room)
        start = (room - 1) * scale.people + 1
        users = rng.sample(range(start, start + scale.people), size)
        deck = []
        previous = None
        for index, user in enumerate(users):
            if profile != "announcement":
                if not deck:
                    deck = list(scale.phrases[profile])
                    rng.shuffle(deck)
                    if len(deck) > 1 and deck[-1] == previous:
                        deck.reverse()
                previous = deck.pop()
            # 매초 반올림한 건수를 반복하지 않고 정확한 인원을 시간창에 나눈다.
            actions.append(Action(room, user, index * seconds / size, previous))
    return sorted(actions, key=lambda item: item.at)


def check(scale: Scale, profile: str, actions: list[Action]) -> Counter:
    size, seconds = target(scale.people, profile)
    seen = set()
    buckets = Counter()
    for item in actions:
        if (
            not 1 <= item.room <= scale.rooms
            or (item.participant - 1) // scale.people != item.room - 1
            or item.participant in seen
            or not 0 <= item.at < seconds
            or (item.text is None) != (profile == "announcement")
        ):
            raise ValueError("방·참여자 중복 또는 행동 종류·시각 오류")
        seen.add(item.participant)
        buckets[item.room, int(item.at)] += 1
    for room in range(1, scale.rooms + 1):
        volumes = [buckets[room, t] for t in range(seconds)]
        if sum(volumes) != size or max(volumes) - min(volumes) > 1:
            raise ValueError("방별 목표 인원 불일치")
    return buckets


def list_stages(scale: Scale) -> None:
    print(f"방 {scale.rooms}개 | 전체 접속·행동 예정 인원 | 오프라인 목표")
    print("단계 | 방당 접속 | 전체 접속 | 평시/60초 | 선착순/3초 | 발표 조회/3초")
    for index, people in enumerate(scale.stages, 1):
        volumes = [str(target(people, key)[0] * scale.rooms) for key in PROFILES]
        print(" | ".join([str(index), str(people), str(people * scale.rooms), *volumes]))


async def run_scale(scale: Scale, profile: str, realtime: bool) -> None:
    actions = build(scale, profile)
    buckets = check(scale, profile, actions)
    size, seconds = target(scale.people, profile)
    count = scale.people * scale.rooms
    preparation = (count - 1) / scale.connections_per_second
    print("오프라인 계획 검사 통과 | 실제 전송 0건 | 접수·당첨·조회·성능 미검증")
    print(
        f"{PROFILES[profile]} | {scale.stage}단계 | 방 {scale.rooms}개 × {scale.people}명 = {count}명"
    )
    print(f"전체 초당 {scale.connections_per_second}명 준비 | 마지막 연결 예정 {preparation:.2f}초")
    print(
        f"{seconds}초간 방당 고유 {size}명 | 전체 {len(actions)}명 | 평균 {len(actions) / seconds:.2f}명/초",
        flush=True,
    )
    if scale.stage > 1:
        print(f"한 단계 낮추기 → --stage {scale.stage - 1}", flush=True)
    loop = asyncio.get_running_loop()
    start = loop.time() + preparation
    if realtime:
        for elapsed in range(0, int(preparation), 10):
            await asyncio.sleep(max(0, start - preparation + elapsed - loop.time()))
            print(f"준비 중 | 시작까지 약 {start - loop.time():.0f}초", flush=True)
    for second in range(seconds):
        if realtime:
            await asyncio.sleep(max(0, start + second - loop.time()))
        parts = [f"방{room} {buckets[room, second]}명" for room in range(1, scale.rooms + 1)]
        total = sum(buckets[room, second] for room in range(1, scale.rooms + 1))
        print(f"{second}~{second + 1}초 예정 | {' | '.join(parts)} | 합계 {total}명", flush=True)
    if realtime:
        await asyncio.sleep(max(0, start + seconds - loop.time()))
