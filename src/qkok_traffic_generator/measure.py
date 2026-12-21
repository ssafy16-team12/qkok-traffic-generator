"""한 번씩 발화하는 로컬 단계의 승인, 개인 응답과 전원 전파 지연."""

import math
import time
from dataclasses import dataclass, field

from .chat import Results


def distribution(seconds):
    """관측한 표본만 사용한다. nearest-rank 방식, 단위 ms."""
    samples = sorted(seconds)
    result = {"n": len(samples)}
    for p in (50, 95, 99, 100):
        rank = math.ceil(len(samples) * p / 100)
        result[f"p{p}"] = round(samples[rank - 1] * 1000, 3) if samples else None
    return result


@dataclass
class StageResults(Results):
    """단계마다 새 방 세션을 사용한다. 재구독과 재전송은 없다."""

    starts: dict = field(default_factory=dict)
    approvals: list = field(default_factory=list)
    sent_at: dict = field(default_factory=dict)
    ack_at: dict = field(default_factory=dict)
    first: dict = field(default_factory=dict)
    last: dict = field(default_factory=dict)
    slots: dict = field(default_factory=dict)
    masks: dict = field(default_factory=dict)

    def approve(self, user, after_seq):
        if user in self.slots:
            raise ValueError("단계 안에서 중복 구독")
        super().approve(user, after_seq)
        self.slots[user] = len(self.slots)
        self.approvals.append(time.monotonic() - self.starts[user])

    async def send(self, send_body, user, text, now):
        if user in self.sent_at:
            raise ValueError("단계 안에서 중복 발화")
        self.sent_at[user] = now
        return await super().send(send_body, user, text, now)

    def acknowledge(self, user, kind, payload, now):
        super().acknowledge(user, kind, payload, now)
        if kind == "CHAT_ACCEPTED":
            self.ack_at[payload["seq"]] = (self.sent_at[user], now)

    def observe(self, user, seq):
        # 각 순번에 대해 수신자당 1비트만 보관한다. 배치가 개인 응답보다 먼저 올 수 있다.
        sub = self.subscriptions[user][0]
        if not sub.includes(seq):
            self.before_subscription += 1
            return
        bit = 1 << self.slots[user]
        mask = self.masks.get(seq, 0)
        if mask & bit:
            self.duplicates += 1
            return
        if sub.previous is not None and seq < sub.previous:
            self.out_of_order += 1
        sub.previous = seq
        self.masks[seq] = mask | bit
        now = time.monotonic()
        self.first.setdefault(seq, now)
        self.last[seq] = now

    def report(self):
        # 전체 승인이 끝난 뒤 전송하므로 접수 건마다 모든 구독자가 수신 대상이다.
        count = len(self.slots)
        delivered = sum(self.masks.get(seq, 0).bit_count() for seq in self.accepted)
        complete = [seq for seq in self.accepted if self.masks.get(seq, 0).bit_count() == count]
        return {
            "approved": count,
            "sent": self.sent,
            "accepted": len(self.accepted),
            "rejected": dict(self.rejected),
            "unconfirmed": len(self.pending),
            "received": delivered,
            "missing": count * len(self.accepted) - delivered,
            "duplicates": self.duplicates,
            "out_of_order": self.out_of_order,
            "before_boundary": self.before_subscription,
            "unmatched_sequences": len(self.masks.keys() - self.accepted.keys()),
            "entry_ms": distribution(self.approvals),
            "ack_ms": distribution(end - start for start, end in self.ack_at.values()),
            "first_ms": distribution(
                self.first[seq] - start
                for seq, (start, _) in self.ack_at.items()
                if seq in self.first
            ),
            "all_ms": distribution(self.last[seq] - self.ack_at[seq][0] for seq in complete),
        }
