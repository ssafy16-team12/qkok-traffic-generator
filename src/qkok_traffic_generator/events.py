"""큐콕의 개인 접수 채널과 방 전파를 대조한다. 순번은 한 행사 안에서만 사용한다."""

import json
from dataclasses import dataclass, field
from datetime import datetime

from .chat import Results
from .stomp import Frame


def number(value, minimum=1):
    if type(value) is not int or not minimum <= value < 2**63:
        raise ValueError("행사·사용자 번호 또는 접수 순번 오류")
    return value


def timestamp(value):
    if not isinstance(value, str) or datetime.fromisoformat(value).tzinfo is None:
        raise ValueError("접수 시각 오류")
    return value


@dataclass
class Room:
    event: int
    results: Results = field(default_factory=Results)
    # 개인 응답과 여러 소켓의 배치 도착 순서가 다를 수 있다.
    content: dict[int, tuple[int, str, str]] = field(default_factory=dict, repr=False)

    # 실부하에서만 사용한다. 같은 방에서 검증한 완전히 동일한 본문에 한정한다.
    batches: dict[bytes, tuple[int, ...]] | None = field(default=None, repr=False)

    def match(self, seq, user, text, accepted_at):
        entry = user, text, timestamp(accepted_at)
        if self.content.setdefault(seq, entry) != entry:
            raise ValueError("동일 순번의 발신자·본문·접수 시각 불일치")


@dataclass
class Listener:
    room: Room
    user: int
    ready: bool = False
    receipts: dict[str, tuple] = field(default_factory=dict, repr=False)
    early: list[int] = field(default_factory=list)

    def handle(self, frame: Frame, now: float):
        if frame.command != "MESSAGE":
            raise ValueError("예상하지 않은 STOMP 명령")
        channel = frame.headers.get("subscription")
        cache = self.room.batches
        if channel == "room" and cache is not None and frame.body in cache:
            self.observe_batch(cache[frame.body])
            return
        data = json.loads(frame.body.decode())
        if not isinstance(data, dict) or not isinstance(data.get("type"), str):
            raise ValueError("큐콕 이벤트 형식 오류")  # noqa: TRY004
        if "roomId" in data and number(data["roomId"]) != self.room.event:
            raise ValueError("다른 행사의 이벤트")
        if channel == "ack":
            self.personal(data, now)
        elif channel == "room":
            sequences = self.broadcast(data)
            if sequences and cache is not None:
                if len(cache) >= 16:
                    del cache[next(iter(cache))]
                cache[frame.body] = sequences
        else:
            raise ValueError("알 수 없는 구독")

    def personal(self, data, now):
        kind = data["type"]
        results = self.room.results
        if kind == "ROOM_JOIN_FAILED":
            raise ConnectionError("구독 경계 조회 실패")
        if kind == "ROOM_JOINED":
            if self.ready or number(data.get("roomId")) != self.room.event:
                raise ValueError("행사 구독 승인 오류")
            results.approve(self.user, number(data.get("fromSeq"), 0))
            self.ready = True
            for seq in self.early:
                results.observe(self.user, seq)
            self.early.clear()
            return
        key = data.get("clientMsgId")
        if not isinstance(key, str) or not key:
            raise ValueError("개인 응답 식별자 누락")
        receipt = (
            kind,
            data.get("seq"),
            data.get("acceptedAt"),
            data.get("reason"),
            data.get("retryAfterSeconds"),
        )
        if key in self.receipts:
            if self.receipts[key] != receipt:
                raise ValueError("같은 메시지의 접수 응답 불일치")
            # 같은 ID로 재전송한 뒤 늦게 도착한 동일 응답은 한 번만 반영한다.
            return
        pending = results.pending.get(key)
        if not self.ready or pending is None or pending.user != self.user:
            raise ValueError("승인되지 않았거나 일치하지 않는 개인 응답")
        if kind == "CHAT_ACCEPTED":
            seq = number(data.get("seq"))
            if not pending.subscription.includes(seq):
                raise ValueError("구독 경계 이전의 접수 응답")
            self.room.match(seq, self.user, pending.text, data.get("acceptedAt"))
        elif kind != "CHAT_REJECTED" or not isinstance(data.get("reason"), str):
            raise ValueError("개인 응답 형식 오류")
        results.acknowledge(self.user, kind, data, now)
        self.receipts[key] = receipt

    def broadcast(self, data):
        kind = data["type"]
        results = self.room.results
        if kind == "EVENT_ENDED":
            results.ended = True
            results.active.clear()
            return
        if kind.startswith("GIVEAWAY_"):
            return
        if kind != "CHAT_BATCH" or number(data.get("roomId")) != self.room.event:
            raise ValueError("방 전파 형식 오류")
        items = data.get("items")
        if not isinstance(items, list) or not 1 <= len(items) <= 500:
            raise ValueError("채팅 배치 크기 오류")
        sequences = []
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("text"), str):
                raise ValueError("배치 항목 오류")  # noqa: TRY004
            seq = number(item.get("seq"))
            self.room.match(seq, number(item.get("userId")), item["text"], item.get("acceptedAt"))
            sequences.append(seq)
        self.observe_batch(sequences)
        return tuple(sequences)

    def observe_batch(self, sequences):
        for seq in sequences:
            if self.ready:
                self.room.results.observe(self.user, seq)
            elif len(self.early) < 5000:
                self.early.append(seq)
            else:
                raise ValueError("승인 대기 중 배치 한도 초과")
