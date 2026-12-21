"""촬영 중 참여자 권한으로만 경품 상태를 기다리고 발표 조회를 관측한다."""

import asyncio
import time
from collections import Counter
from dataclasses import dataclass, field
from itertools import islice

import aiohttp

from .measure import distribution
from .observations import positive_id

TYPES = {"first": "FIRST_COME", "random": "RANDOM"}
STATES = {"first": ("SCHEDULED", "OPEN", "CLOSED"), "random": ("OPEN", "CLOSED", "DRAWN")}


def _select(rows, key, giveaway_id, kind):
    if not isinstance(rows, list) or any(
        not isinstance(row, dict) or not positive_id(row.get(key)) for row in rows
    ):
        raise ValueError("경품 목록 형식 오류")
    matches = [row for row in rows if row[key] == giveaway_id]
    if len(matches) != 1:
        raise ValueError("경품 번호를 확인하세요.")
    row = matches[0]
    if row.get("type") != TYPES[kind] or row.get("status") not in STATES[kind]:
        raise ValueError("경품 종류 또는 진행 상태 오류")
    return row


def _card(rows, giveaway_id, kind):
    item = _select(rows, "id", giveaway_id, kind)
    state = item["status"]
    capacity = item.get("capacity")
    count = item.get("winnerCount")
    limit = item.get("effectiveCapacity")
    if not positive_id(capacity) or type(count) is not int or not 0 <= count <= capacity:
        raise ValueError("경품 정원 또는 당첨 수 오류")
    if kind == "first" and state != "SCHEDULED":
        if type(limit) is not int or not count <= limit <= capacity:
            raise ValueError("선착순 당첨 상한 오류")
    elif kind == "random" and state == "DRAWN":
        if type(limit) is not int or limit != count:
            raise ValueError("랜덤 당첨 상한 오류")
    elif limit is not None or count != 0:
        raise ValueError("확정 전 경품의 당첨 정보 오류")
    # 임의의 응답 필드, 경품명, 쿠폰 정보 등은 보고서에 전달하지 않는다.
    return {"state": state, "capacity": capacity, "effective_capacity": limit, "winners": count}


def _board(body, giveaway_id, kind, expected):
    if not isinstance(body, dict):
        raise ValueError("현황판 형식 오류")  # noqa: TRY004
    item = _select(body.get("giveaways"), "giveawayId", giveaway_id, kind)
    winners = item.get("winners")
    if not isinstance(winners, list) or any(
        not isinstance(row, dict)
        or row.get("deliveryStatus") not in ("PENDING", "DELIVERED")
        or row.get("claimStatus") not in ("CLAIMED", "UNCLAIMED")
        for row in winners
    ):
        raise ValueError("현황판 지급 상태 오류")
    if item["status"] != STATES[kind][-1]:
        # 카드와 달리 현황판은 방별로 짧게 캐시된다.
        return None
    if len(winners) != expected:
        raise ValueError("경품 카드와 현황판 당첨 수 불일치")
    return sum(row["deliveryStatus"] == "DELIVERED" for row in winners)


def _wins(rows, seen):
    # WinResponse에는 giveawayId가 없다. 같은 이름이 있어도 특정 경품으로 단정하지 않는다.
    if not isinstance(rows, list):
        raise ValueError("내 당첨 형식 오류")  # noqa: TRY004
    current = set()
    for row in rows:
        if (
            not isinstance(row, dict)
            or not positive_id(row.get("winnerId"))
            or not positive_id(row.get("winRank"))
            or row.get("status") not in ("ASSIGNED", "CLAIMED", "COUPON_PENDING")
            or row["winnerId"] in current
            or row["winnerId"] in seen
        ):
            raise ValueError("내 당첨 응답 오류 또는 중복 당첨 행")
        current.add(row["winnerId"])
    seen.update(current)
    return len(current)


@dataclass
class _Reads:
    requests: int = 0
    latencies: list = field(default_factory=list)
    errors: Counter = field(default_factory=Counter)

    async def get(self, session, path, parse):
        self.requests += 1
        start = time.monotonic()
        try:
            async with session.get(path, allow_redirects=False) as response:
                if response.status != 200:
                    self.errors[f"http_{response.status}"] += 1
                    if response.status in (401, 403):
                        raise PermissionError("경품 조회 인증과 행사 입장을 확인하세요.")
                    return False, None
                value = parse(await response.json())
        except PermissionError:
            raise PermissionError("경품 조회 권한을 확인하세요.") from None
        except TimeoutError:
            self.errors["timeout"] += 1
            return False, None
        except (aiohttp.ContentTypeError, ValueError, OverflowError, RecursionError):
            self.errors["invalid_response"] += 1
            return False, None
        except (aiohttp.ClientError, OSError):
            self.errors["transport"] += 1
            return False, None
        self.latencies.append(time.monotonic() - start)
        return True, value

    def report(self):
        return {
            "requests": self.requests,
            "errors": dict(self.errors),
            "success_ms": distribution(self.latencies),
        }


class Prizes:
    """기존 입장 세션을 공유한다. 발화 시작 권한은 실제 경품 카드에서만 얻는다."""

    def __init__(self, event, sessions, *, pause=None):
        if not positive_id(event):
            raise ValueError("행사 번호 오류")
        self.event = event
        self.sessions = sessions
        self.pause = pause
        self.status = "경품 대기 전"
        self.cards = {}
        self.reads = {}
        self.announcements = {}

    def report(self):
        return {
            kind: {
                **self.cards.get(kind, {}),
                **self.announcements.get(kind, {}),
                "reads": {name: meter.report() for name, meter in reads.items()},
            }
            for kind, reads in self.reads.items()
        }

    async def _poll(self, giveaway_id, kind):
        if not self.sessions or not positive_id(giveaway_id) or kind not in TYPES:
            raise ValueError("참여자 세션과 경품 번호·종류를 확인하세요.")
        meter = self.reads.setdefault(kind, {}).setdefault("cards", _Reads())
        while True:
            if self.pause:
                await self.pause.until(self.pause.now())
                generation = self.pause.generation
            ok, card = await meter.get(
                next(iter(self.sessions.values())),
                f"/api/events/{self.event}/giveaways",
                lambda rows: _card(rows, giveaway_id, kind),
            )
            if not ok:
                raise ValueError("경품 카드 조회 실패. 번호·상태·정원을 확인하세요.")
            if not self.pause or generation == self.pause.generation:
                break
            # 확인 도중 정지했으면 재개한 뒤 상태를 새로 받아야 한다.
        self.cards[kind] = card
        label = "선착순" if kind == "first" else "랜덤"
        self.status = f"{label} {card['state']} · 당첨 {card['winners']}/{card['capacity']}"
        return card["state"]

    async def is_open(self, giveaway_id, kind):
        return await self._poll(giveaway_id, kind) == "OPEN"

    async def wait_open(self, giveaway_id, kind):
        """관측 전에 마감됐다면 가상 참여자의 발화를 건너뛴다."""
        while True:
            state = await self._poll(giveaway_id, kind)
            if state != "SCHEDULED":
                return state == "OPEN"
            await asyncio.sleep(0.25)

    async def wait_result(self, giveaway_id, kind):
        """랜덤의 CLOSED는 응모 마감일 뿐 아직 추첨 결과가 아니다."""
        while await self._poll(giveaway_id, kind) != STATES[kind][-1]:
            await asyncio.sleep(0.25)

    async def announcement(self, giveaway_id, kind, count, seconds):
        if (
            type(count) is not int
            or not 1 <= count <= min(1000, len(self.sessions))
            or type(seconds) not in (int, float)
            or not count / 100 <= seconds <= 900
        ):
            raise ValueError("발표 조회는 1~1,000명, 초당 최대 100명으로 설정하세요.")
        await self.wait_result(giveaway_id, kind)
        expected = self.cards[kind]["winners"]
        reads = self.reads[kind]
        board, wins = _Reads(), _Reads()
        reads.pop("recheck", None)
        reads.update(board=board, wins=wins)
        summary = self.announcements[kind] = {
            "planned": count,
            "launched": 0,
            "stale": 0,
            "board_delivered": None,
            "event_wins": 0,
            "complete": False,
        }
        seen = set()
        path = f"/api/events/{self.event}/board"

        def check(body):
            return _board(body, giveaway_id, kind, expected)

        async def view(session, deadline):
            if self.pause:
                await self.pause.until(now())
            if now() >= deadline:
                return
            summary["launched"] += 1
            async with asyncio.TaskGroup() as pair:
                public = pair.create_task(board.get(session, path, check))
                private = pair.create_task(
                    wins.get(
                        session,
                        f"/api/me/wins?eventId={self.event}",
                        lambda rows: _wins(rows, seen),
                    )
                )
            valid, delivered = public.result()
            if valid:
                if delivered is None:
                    summary["stale"] += 1
                else:
                    # 일부 응답이 지급 대기였다면 나중의 지급 완료 응답으로 덮어쓰지 않는다.
                    previous = summary["board_delivered"]
                    summary["board_delivered"] = (
                        delivered if previous is None else min(previous, delivered)
                    )
            summary["event_wins"] += private.result()[1] or 0

        # 사용자당 두 GET을 동시에 시작한다. 늦은 슬롯이나 과부하로 생략한 요청은 보충하지 않는다.
        now = self.pause.now if self.pause else time.monotonic
        start = now()
        interval = seconds / count
        active = set()
        async with asyncio.TaskGroup() as group:
            for index, session in enumerate(islice(self.sessions.values(), count)):
                due = start + index * interval
                if self.pause:
                    await self.pause.until(due)
                else:
                    await asyncio.sleep(max(0, due - now()))
                if now() >= due + interval or len(active) >= 32:
                    continue
                task = group.create_task(view(session, due + interval))
                active.add(task)
                task.add_done_callback(active.discard)

        # 발표 직후의 조회가 전부 캐시였으면 별도 한 건으로 최종 상태를 확인한다.
        if summary["stale"] == count:
            await asyncio.sleep(1.1)
            if self.pause:
                await self.pause.until(self.pause.now())
            reads["recheck"] = _Reads()
            _, summary["board_delivered"] = await reads["recheck"].get(
                next(iter(self.sessions.values())), path, check
            )
        summary["complete"] = (
            summary["launched"] == count
            and not board.errors
            and not wins.errors
            and summary["board_delivered"] == expected
        )
        return summary["complete"]
