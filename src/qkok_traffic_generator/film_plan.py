"""촬영 전 전체 설정과 사용자별 간격을 검증한다."""

import random
from dataclasses import dataclass

from .config import read_yaml, validate_text
from .load_test import burst_offset
from .scale import load_scale
from .schedule import Chat

ORDER = (
    "entry",
    "chat",
    "questions",
    "clusters",
    "answer",
    "encore",
    "first",
    "announcement",
    "celebrate",
    "random",
    "closing",
)
QA = ("questions", "answer", "encore")
TALK = (*QA, "chat", "celebrate", "random", "closing")


@dataclass(frozen=True)
class Segment:
    seconds: int
    messages: list[Chat]
    delay: float = 0


def number(value, low, high, *, integer=False):
    if (
        type(value) is not int and (integer or type(value) is not float)
    ) or not low <= value <= high:
        raise ValueError("촬영 설정 범위 오류")
    return value


def participants(section, people, limit):
    seconds = number(section["seconds"], 1, 120, integer=True)
    count = max(1, round(people * number(section["ratio"], 0.001, 1)))
    if count > seconds * limit:
        raise ValueError("발화·조회 상한 초과")
    return count, seconds


def load_script(path):
    spec = read_yaml(path)
    if set(spec) != {"questions_file", "scale", "refresh_seconds", "first", "announcement", *TALK}:
        raise ValueError("촬영 설정 키 오류")
    number(spec["refresh_seconds"], 2, 30, integer=True)
    if not all(isinstance(spec[name], dict) for name in (*TALK, "first", "announcement")):
        raise ValueError("장면 설정 오류")
    if set(spec["first"]) != {"seconds", "delay_seconds", "ratio"} or set(spec["announcement"]) != {
        "seconds",
        "ratio",
    }:
        raise ValueError("경품 설정 오류")
    return spec


def prepare(path, spec, settings, scenario, questions, selected, *, go=False):
    people = settings.participant_count
    segments = {}
    for name in TALK:
        item = spec[name]
        keys = {"seconds", "speakers", "count", "question_ratio" if name in QA else "lines"}
        if set(item) != keys:
            raise ValueError("장면 설정 오류")
        rng = random.Random(f"{settings.seed}/{name}")
        seconds = number(item["seconds"], 1, 300, integer=True)
        count = number(item["count"], 1, 1000, integer=True)
        speakers = min(people, number(item["speakers"], 1, 1000, integer=True), count)
        users = rng.sample(range(1, people + 1), speakers)
        interval = seconds / count
        if name in selected and (
            count > seconds * 10 or (count > speakers and interval * speakers < 1.3)
        ):
            raise ValueError("사용자별 발화 간격 부족")
        lines = item.get("lines", list(scenario.chat))
        if not isinstance(lines, list) or not lines:
            raise ValueError("빈 대사")
        for line in lines:
            validate_text(line)
        samples = questions.samples(name) if name in QA else []
        n = round(count * number(item.get("question_ratio", 0), 0, 1))
        if name in selected and n > len(samples):
            raise ValueError("질문 표본 수 초과")
        positions = dict(
            zip(sorted(rng.sample(range(count), min(n, len(samples)))), samples, strict=False)
        )
        messages = []
        deck = []
        for i in range(count):
            if i in positions:
                qid, text = positions[i]
            else:
                if not deck:
                    deck = list(lines)
                    if name in QA or i:
                        rng.shuffle(deck)
                qid, text = None, deck.pop(0)
            messages.append(Chat(i * interval, users[i % speakers], text, qid))
        segments[name] = Segment(seconds, messages)
    if "first" in selected:
        first = spec["first"]
        count, seconds = participants(first, people, 417 if go else 200)
        if go and (people > 2500 or count > 1250):
            raise ValueError("Go 선착순은 접속 2,500명·발화 1,250건 이하입니다.")
        delay = number(first["delay_seconds"], 0, 60)
        scale = load_scale(path.parent / spec["scale"], 1, 1)
        rng = random.Random(scale.seed)
        users = rng.sample(range(1, people + 1), count)
        deck = list(scale.phrases["first-come"])
        rng.shuffle(deck)
        segments["first"] = Segment(
            seconds,
            [
                Chat(burst_offset(i * seconds / count), user, deck[i % len(deck)])
                for i, user in enumerate(users)
            ],
            delay,
        )
    reads = (0, 0)
    if "announcement" in selected or "random" in selected:
        reads = participants(spec["announcement"], people, 100)
        if reads[0] > 1000:
            raise ValueError("발표 조회는 최대 1,000명입니다.")
    return segments, reads
