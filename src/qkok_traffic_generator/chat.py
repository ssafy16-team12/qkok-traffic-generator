"""채팅 전송 형식과 개인 접수·방 전파 집계. 배치 외형은 확정 후 분리해 해석한다."""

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
class Results:
    """한 행사에서 모든 참여자의 접수 결과와 구독자별 수신 순번을 비교한다."""

    pending: dict[str, int] = field(default_factory=dict)
    accepted: dict[int, int] = field(default_factory=dict)
    rejected: Counter = field(default_factory=Counter)
    boundaries: dict[int, int] = field(default_factory=dict)
    received: dict[int, set[int]] = field(default_factory=dict)
    blocked_until: dict[int, float] = field(default_factory=dict)
    duplicates: int = 0
    before_subscription: int = 0

    def approve(self, user: int, after_seq: int) -> None:
        if type(user) is not int or user < 1 or type(after_seq) is not int or after_seq < 0:
            raise ValueError("구독자 번호와 승인 순번을 확인하세요.")
        self.boundaries[user] = after_seq
        self.received[user] = set()

    async def send(self, send_body, user: int, text: str, now: float) -> str:
        """승인된 사용자의 전송 함수에 본문만 넘긴다. 전송 중 단절은 미확인으로 남긴다."""
        if user not in self.boundaries or self.blocked_until.get(user, 0) > now:
            raise PermissionError("구독 승인 또는 전송 대기 시간이 필요합니다.")
        key, body = outgoing(text)
        self.pending[key] = user
        await send_body(body)
        return key

    def acknowledge(self, user: int, kind: str, payload: dict, now: float) -> None:
        key = payload.get("clientMsgId")
        if not isinstance(key, str) or self.pending.get(key) != user:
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
            self.accepted[seq] = user
        elif kind == "CHAT_REJECTED":
            reason = payload.get("reason")
            if reason == "RATE_LIMITED":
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
        if user not in self.boundaries or seq <= self.boundaries[user]:
            self.before_subscription += 1
        elif seq in self.received[user]:
            self.duplicates += 1
        else:
            self.received[user].add(seq)

    def summary(self) -> dict:
        missing = sum(
            seq > boundary and seq not in self.received[user]
            for user, boundary in self.boundaries.items()
            for seq in self.accepted
        )
        return {
            "접수": len(self.accepted),
            "거절": dict(self.rejected),
            "미확인": len(self.pending),
            "수신": sum(map(len, self.received.values())),
            "미수신": missing,
            "중복": self.duplicates,
            "승인 이전": self.before_subscription,
        }
