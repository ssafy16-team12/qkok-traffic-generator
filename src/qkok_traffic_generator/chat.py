"""전송 형식과 개인 접수·방 전파 집계."""

import json
from collections import Counter
from dataclasses import dataclass, field
from uuid import uuid4


def outgoing(text: str) -> tuple[str, bytes]:
    if not isinstance(text, str) or not text.strip() or len(text) > 500 or not text.isprintable():
        raise ValueError("전송할 채팅 형식을 확인하세요.")
    message_id = str(uuid4())
    body = json.dumps({"clientMsgId": message_id, "text": text}, ensure_ascii=False).encode()
    return message_id, body


@dataclass
class Subscription:
    after: int
    through: int | None = None
    revoked_after_send: int | None = None
    received: set[int] = field(default_factory=set)
    previous: int | None = None

    def includes(self, seq: int) -> bool:
        return self.after < seq and (self.through is None or seq <= self.through)


@dataclass
class Pending:
    user: int
    subscription: Subscription
    send_index: int
    text: str = field(repr=False)


@dataclass
class Results:
    """한 행사에서 모든 참여자의 접수 결과와 구독자별 수신 순번을 비교한다."""

    sent: int = 0
    pending: dict[str, Pending] = field(default_factory=dict)
    # 서버의 접수 순번을 로컬 전송 순서와 연결한다.
    accepted: dict[int, int] = field(default_factory=dict)
    rejected: Counter = field(default_factory=Counter)
    subscriptions: dict[int, list[Subscription]] = field(default_factory=dict)
    active: set[int] = field(default_factory=set)
    ended: bool = False
    out_of_order: int = 0
    blocked_until: dict[int, float] = field(default_factory=dict)
    duplicates: int = 0
    before_subscription: int = 0

    def approve(self, user: int, after_seq: int) -> None:
        if type(user) is not int or user < 1 or type(after_seq) is not int or after_seq < 0:
            raise ValueError("구독자 번호와 승인 순번을 확인하세요.")
        if self.ended:
            raise PermissionError("종료된 행사에는 구독을 승인할 수 없습니다.")
        history = self.subscriptions.setdefault(user, [])
        if history:
            previous = history[-1]
            if after_seq < max(previous.received, default=previous.after):
                raise ValueError("구독 승인 순번이 역행했습니다.")
            # 늦게 도착하는 접수 응답도 원래 구독 구간과 비교한다.
            if previous.through is None:
                previous.through = after_seq
            elif previous.through > after_seq:
                raise ValueError("구독 구간이 겹칩니다.")
        history.append(Subscription(after_seq))
        self.active.add(user)

    async def send(self, send_body, user: int, text: str, now: float) -> str:
        """승인된 사용자의 전송 함수에 본문만 넘긴다. 전송 중 단절은 미확인으로 남긴다."""
        if user not in self.active or self.blocked_until.get(user, 0) > now:
            raise PermissionError("구독 승인 또는 전송 대기 시간이 필요합니다.")
        key, body = outgoing(text)
        self.sent += 1
        self.pending[key] = Pending(user, self.subscriptions[user][-1], self.sent, text)
        await send_body(body)
        return key

    def acknowledge(self, user: int, kind: str, payload: dict, now: float) -> None:
        key = payload.get("clientMsgId")
        pending = self.pending.get(key) if isinstance(key, str) else None
        if pending is None or pending.user != user:
            raise ValueError("대조할 수 없는 접수 응답")
        if kind == "CHAT_ACCEPTED":
            seq = payload.get("seq")
            if (
                type(seq) is not int
                or seq < 1
                or seq in self.accepted
                or not payload.get("acceptedAt")
            ):
                raise ValueError("접수 순번 또는 시각 오류")
            self.accepted[seq] = pending.send_index
        elif kind == "CHAT_REJECTED":
            reason = payload.get("reason")
            if reason == "EVENT_NOT_LIVE":
                self.ended = True
                self.active.clear()
            elif reason == "NOT_JOINED":
                # NOT_JOINED에는 종료 seq가 없다. 거절 시점까지 보낸 건은 응답이 늦어도 대조한다.
                sub = pending.subscription
                if sub is self.subscriptions[user][-1] and sub.revoked_after_send is None:
                    self.active.discard(user)
                    sub.revoked_after_send = self.sent
            elif reason == "RATE_LIMITED":
                delay = payload.get("retryAfterSeconds")
                if type(delay) is not int or delay < 0:
                    raise ValueError("재전송 대기 시간 오류")
                self.blocked_until[user] = max(self.blocked_until.get(user, 0), now + delay)
            if reason not in (
                "RATE_LIMITED",
                "NOT_JOINED",
                "TOO_LONG",
                "EVENT_NOT_LIVE",
                "TEMPORARILY_UNAVAILABLE",
                "INVALID_REQUEST",
            ):
                reason = "UNKNOWN"
            self.rejected[reason] += 1
        else:
            raise ValueError("알 수 없는 접수 응답")
        del self.pending[key]

    def observe(self, user: int, seq: int) -> None:
        if type(seq) is not int or seq < 1:
            raise ValueError("잘못된 채팅 순번")
        # 방 수신과 재구독 승인이 서로 다른 순서로 처리될 수 있다.
        history = self.subscriptions.get(user, [])
        current = next((sub for sub in reversed(history) if sub.includes(seq)), None)
        if current is None:
            self.before_subscription += 1
            return
        if seq in current.received:
            self.duplicates += 1
            return
        if current.previous is not None and seq < current.previous:
            self.out_of_order += 1
        current.received.add(seq)
        current.previous = seq

    def summary(self) -> dict:
        intervals = [sub for history in self.subscriptions.values() for sub in history]
        missing = sum(
            sub.includes(seq)
            and (sub.revoked_after_send is None or send_index <= sub.revoked_after_send)
            and seq not in sub.received
            for sub in intervals
            for seq, send_index in self.accepted.items()
        )
        return {
            "접수": len(self.accepted),
            "거절": dict(self.rejected),
            "미확인": len(self.pending),
            "수신": sum(len(sub.received) for sub in intervals),
            "미수신": missing,
            "중복": self.duplicates,
            "역순": self.out_of_order,
            "승인 이전": self.before_subscription,
        }
