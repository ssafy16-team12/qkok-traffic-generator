"""혼합 촬영의 가상 발화와 다른 계정의 방 전파를 구분한다."""

from bisect import bisect_left

from .chat import Results
from .events import Room
from .measure import StageResults


class FilmResults(StageResults):
    """가상 발화는 전원 승인 후 시작한다. 외부 발화는 입장 중에도 관측할 수 있다."""

    def __init__(self, room: Room, virtual_ids: set[int]):
        super().__init__()
        self._content = room.content
        self._virtual_ids = frozenset(virtual_ids)
        self._external_masks: dict[int, int] = {}
        self.external_duplicates = 0
        self.external_out_of_order = 0
        self.accepted_details: dict[str, tuple[int, str]] = {}

    def approve(self, user, after_seq):
        if user not in self._virtual_ids:
            raise ValueError("발급 목록에 없는 가상 구독자")
        super().approve(user, after_seq)

    async def send(self, send_body, user, text, now):
        # 한 사용자가 여러 장면에서 발화한다. 응답 순서와 무관하게 시도별 시각을 보존한다.
        async def timed_send(body):
            self.sent_at[self.sent] = now
            await send_body(body)

        return await Results.send(self, timed_send, user, text, now)

    def acknowledge(self, user, kind, payload, now):
        Results.acknowledge(self, user, kind, payload, now)
        if kind == "CHAT_ACCEPTED":
            seq = payload["seq"]
            self.ack_at[seq] = (self.sent_at[self.accepted[seq]], now)
            self.accepted_details[payload["clientMsgId"]] = (seq, payload["acceptedAt"])

    def observe(self, user, seq):
        # Listener가 발신자·본문·접수 시각을 검증했다. 개인 응답 유무로 외부 발화를 추론하지 않는다.
        sender = self._content[seq][0]
        if sender in self._virtual_ids:
            super().observe(user, seq)
            return

        sub = self.subscriptions[user][0]
        if not sub.includes(seq):
            self.before_subscription += 1
            return
        bit = 1 << self.slots[user]
        mask = self._external_masks.get(seq, 0)
        if mask & bit:
            self.external_duplicates += 1
            return
        if sub.previous is not None and seq < sub.previous:
            self.external_out_of_order += 1
        else:
            sub.previous = seq
        self._external_masks[seq] = mask | bit

    def report(self):
        # 관측 가능한 외부 발화에 대해서만 fromSeq < seq인 가상 구독자 수와 대조한다.
        boundaries = sorted(history[0].after for history in self.subscriptions.values())
        expected = sum(bisect_left(boundaries, seq) for seq in self._external_masks)
        received = sum(mask.bit_count() for mask in self._external_masks.values())
        return {
            **super().report(),
            "external": len(self._external_masks),
            "external_senders": len({self._content[seq][0] for seq in self._external_masks}),
            "received_external": received,
            "missing_external": expected - received,
            "external_duplicates": self.external_duplicates,
            "external_out_of_order": self.external_out_of_order,
        }
