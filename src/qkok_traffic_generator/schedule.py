"""실제 시간과 무관하게 같은 설정으로 동일한 촬영 순서를 만든다."""

import random
from collections.abc import Iterator
from dataclasses import dataclass

from .config import Scenario, Settings


@dataclass(frozen=True)
class Chat:
    at: float
    participant: int
    text: str
    question_id: str | None = None


def plan(settings: Settings, scenario: Scenario) -> Iterator[Chat]:
    rng = random.Random(settings.seed)
    ready = {user: 0.0 for user in range(1, settings.participant_count + 1)}
    last_question = dict.fromkeys(ready, -1)
    questions = iter(scenario.questions.items())
    deck = []
    previous = None
    sent = asked = 0
    at = 0.0
    while at < settings.duration_seconds - 1e-9:
        available = [user for user, when in ready.items() if when <= at]
        if not available:
            at = min(ready.values())
            continue
        target = int((sent + 1) * settings.question_ratio + 0.5)
        question_id = None
        if target > asked:
            question = next(questions, None)
            if question is None:
                if settings.question_ratio == 1:
                    break
            else:
                question_id, text = question
                # 최근 질문한 사람을 늦게 선택해 여러 참여자의 발화를 섞는다.
                oldest = min(last_question[user] for user in available)
                available = [user for user in available if last_question[user] == oldest]
        user = rng.choice(available)
        if question_id:
            last_question[user] = sent
            asked += 1
        else:
            if not deck:
                deck = list(scenario.chat)
                rng.shuffle(deck)
                if len(deck) > 1 and deck[-1] == previous:
                    deck.reverse()
            text = previous = deck.pop()
        yield Chat(at, user, text, question_id)
        sent += 1
        # 한 참여자는 어떤 연속 5초에도 최대 4건으로 제한한다.
        ready[user] = at + rng.uniform(1.3, 3.7)
        at += 1 / settings.messages_per_second
