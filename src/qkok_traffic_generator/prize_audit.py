"""격리된 시연 서버에서 seed 회차의 경품 결과를 읽기 전용으로 대조한다."""

import argparse
import re
from dataclasses import dataclass
from pathlib import Path

import psycopg

from .seed import SetupError, database
from .takes import lookup, read_take


@dataclass(frozen=True)
class Prize:
    giveaway: int
    kind: str
    status: str
    capacity: int
    count: int
    opens: int | None
    cutoff: int | None
    stream: str | None
    original: bool


def stream_position(value):
    # Redis 위치는 문자열 순서로 비교하면 10-0이 9-0보다 작아진다.
    if not value or not re.fullmatch(r"[0-9]+-[0-9]+", value):
        raise SetupError("마감 또는 저장 커서의 Stream 위치를 확인하세요.")
    position = tuple(map(int, value.split("-")))
    if max(position) >= 2**64:
        raise SetupError("Stream 위치의 숫자 범위를 확인하세요.")
    return position


def check_prizes(db, name, cfg):
    take = lookup(db, name, cfg)
    batch = db.execute(
        "SELECT giveaway_ids FROM qkok_rehearsal.batches WHERE take_name=%s", (name,)
    ).fetchone()
    if not take or not batch or not batch[0]:
        raise SetupError("해당 이름으로 준비한 행사와 경품을 확인하세요.")
    room = take[0]
    rows = db.execute(
        """
        SELECT id, type, status, capacity, winner_count, opens_seq, cutoff_seq,
               cutoff_stream_id, lineage_id IS NULL AND replaces_giveaway_id IS NULL
        FROM public.giveaways WHERE chat_room_id=%s ORDER BY id
        """,
        (room,),
    ).fetchall()
    if [row[0] for row in rows] != batch[0] or len(rows) != len(cfg["giveaways"]):
        raise SetupError("경품 추가·삭제 또는 대체가 있으면 원본 회차와 대조할 수 없습니다.")
    results = []
    for row, initial in zip(rows, cfg["giveaways"], strict=True):
        prize = Prize(*row)
        if (
            not prize.original
            or prize.kind != initial["type"]
            or prize.capacity != initial["capacity"]
        ):
            raise SetupError("최초 경품과 현재 종류·정원·계열이 다릅니다.")
        results.append(audit(db, room, cfg["host_id"], prize, initial["stock"]))
    return results


def candidates(db, room, host, prize):
    if prize.kind == "FIRST_COME":
        if prize.opens is None or prize.opens < 0:
            raise SetupError("시작 순번이 없는 선착순은 대조할 수 없습니다.")
        # 마감 뒤 추가 발화도 포함되므로 순위 대조에는 상한까지의 앞부분만 사용한다.
        rows = db.execute(
            """
            SELECT user_id FROM public.chat_messages
            WHERE chat_room_id=%s AND user_id<>%s AND chat_seq>%s
            GROUP BY user_id ORDER BY min(chat_seq)
            """,
            (room, host, prize.opens),
        ).fetchall()
    else:
        if prize.cutoff is None or prize.cutoff < 0:
            raise SetupError("랜덤 마감 순번을 확인하세요.")
        cursor = db.execute(
            "SELECT last_stream_id FROM public.room_cursor WHERE chat_room_id=%s", (room,)
        ).fetchone()
        if stream_position(cursor[0] if cursor else "0-0") < stream_position(prize.stream):
            raise SetupError("저장 커서가 추첨 마감 위치에 도달하지 못했습니다.")
        rows = db.execute(
            """
            SELECT DISTINCT user_id FROM public.chat_messages
            WHERE chat_room_id=%s AND user_id<>%s AND chat_seq<=%s ORDER BY user_id
            """,
            (room, host, prize.cutoff),
        ).fetchall()
        snapshot = db.execute(
            """
            SELECT seq, user_id FROM public.giveaway_entries
            WHERE giveaway_id=%s ORDER BY seq
            """,
            (prize.giveaway,),
        ).fetchall()
        if snapshot != [(i, user) for i, (user,) in enumerate(rows)]:
            raise SetupError("마감까지의 고유 발화자와 랜덤 응모 명단이 다릅니다.")
    return [user for (user,) in rows]


def verify(prize, eligible, winners, stock):
    """당첨과 쿠폰이 함께 커밋된 결과만 확인한다. 무작위 추첨을 재현하지 않는다."""
    users = [user for _, user, _ in winners]
    if prize.count != len(users) or len(set(users)) != len(users):
        return "불일치 | 당첨자 수 또는 중복"
    if any(rank != index or not assigned for index, (rank, _, assigned) in enumerate(winners, 1)):
        return "불일치 | 순위 또는 쿠폰 배정"
    limit = min(prize.capacity, stock)
    if prize.kind == "FIRST_COME":
        if limit == 0 or len(users) != limit or users != eligible[:limit]:
            return "불일치 | 선착순 시작 경계 이후 순위 또는 상한"
    elif len(users) != min(limit, len(eligible)) or not set(users).issubset(eligible):
        return "불일치 | 랜덤 후보 자격 또는 상한"
    return None


def audit(db, room, host, prize, initial_stock):
    first = prize.kind == "FIRST_COME"
    if prize.status != ("CLOSED" if first else "DRAWN"):
        return False, "보류 | 취소됨" if prize.status == "CANCELLED" else "보류 | 마감·추첨 미완료"

    # seed가 만료일 없이 같은 트랜잭션에서 넣은 쿠폰만 지원한다.
    stock, changed, assigned = db.execute(
        """
        SELECT count(*), count(*) FILTER (WHERE c.expires_at IS NOT NULL OR c.status='VOID'
            OR c.image_key IS NULL OR c.created_at<>g.created_at),
            count(*) FILTER (WHERE c.status='ASSIGNED')
        FROM public.coupons c JOIN public.giveaways g ON g.id=c.giveaway_id
        WHERE g.id=%s
        """,
        (prize.giveaway,),
    ).fetchone()
    if changed or stock != initial_stock:
        return False, "보류 | 최초 쿠폰 구성과 달라 판정 시점의 재고 대조 불가"
    eligible = candidates(db, room, host, prize)
    winners = db.execute(
        """
        SELECT w.win_rank, w.user_id,
               w.status IN ('ASSIGNED', 'CLAIMED') AND c.status='ASSIGNED'
               AND c.assigned_at IS NOT NULL
        FROM public.giveaway_winners w LEFT JOIN public.coupons c
          ON c.giveaway_id=w.giveaway_id AND c.winner_id=w.id
        WHERE w.giveaway_id=%s ORDER BY w.win_rank
        """,
        (prize.giveaway,),
    ).fetchall()
    mismatch = verify(prize, eligible, winners, stock)
    if mismatch or assigned != prize.count:
        return False, mismatch or "불일치 | 배정된 쿠폰 수"
    pool = "시작 후 고유 발화" if first else "마감 후보"
    return True, (
        f"DB 대조 일치 | {pool} {len(eligible)}명 | 정원 {prize.capacity}명"
        f" | 최초 재고 {stock}장 | 당첨 {prize.count}명 | 배정 {assigned}장"
    )


def main():
    parser = argparse.ArgumentParser(description="격리 시연 DB 경품 결과 대조", allow_abbrev=False)
    parser.add_argument("--take", required=True)
    parser.add_argument("-c", "--config", type=Path, default=Path("demo.local.yaml"))
    args = parser.parse_args()
    try:
        cfg = read_take(args.config, args.take)
        with database(False, snapshot=True) as db:
            results = check_prizes(db, args.take, cfg)
    except SetupError as error:
        parser.error(str(error))
    except (psycopg.Error, OSError, ValueError):
        parser.error("격리 시연 DB 접속·조회 권한·스키마를 확인하세요.")
    for i, (initial, (_, message)) in enumerate(zip(cfg["giveaways"], results, strict=True), 1):
        print(f"경품 {i} | {initial['type']} | {message}")
    print("읽기 전용 | 기기 알림·이미지 열람·난수 공정성 미검증")
    return int(not all(ok for ok, _ in results))


if __name__ == "__main__":
    raise SystemExit(main())
