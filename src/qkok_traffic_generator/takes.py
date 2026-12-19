"""회차별 초기 행사 구성. 실제 시작은 호스트가 담당한다."""

import hashlib
import json
import re
import secrets
from pathlib import Path

from .config import read_yaml
from .coupons import STYLES
from .readiness import PROFILE, check_profile, check_schema
from .seed import SetupError, ensure_users


def valid_name(value, limit):
    return (
        isinstance(value, str)
        and value.isprintable()
        and value.strip() == value
        and 0 < len(value) <= limit
    )


def integer(value, low, high):
    return type(value) is int and low <= value <= high


def read_take(path: Path, name: str) -> dict:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", name):
        raise SetupError("회차 이름은 영문 소문자·숫자로 시작하는 1~40자(-, _ 허용)입니다.")
    try:
        cfg = read_yaml(path)
    except ValueError:
        raise SetupError("시연 설정 파일의 경로와 문법을 확인하세요.") from None
    if (
        set(cfg) != {"title", "host_id", "participants", "giveaways"}
        or not valid_name(cfg["title"], 200)
        or not integer(cfg["host_id"], 1, 2**63 - 1)
        or not integer(cfg["participants"], 1, 10000)
    ):
        raise SetupError("행사 제목·호스트 ID·방당 참여 인원(1~10000)을 확인하세요.")
    prizes = cfg["giveaways"]
    if not isinstance(prizes, list):
        raise SetupError("giveaways에는 목록을 입력하세요.")
    for p in prizes:
        if (
            not isinstance(p, dict)
            or set(p) != {"type", "prize_name", "style", "capacity", "stock"}
            or p["type"] not in ("FIRST_COME", "RANDOM")
            or not valid_name(p["prize_name"], 100)
            or not isinstance(p["style"], str)
            or p["style"] not in STYLES
            or not integer(p["capacity"], 1, 2**31 - 1)
            or not integer(p["stock"], 0, 1000)
        ):
            raise SetupError("경품 종류·이름·스타일·정원·재고를 확인하세요.")
    if sum(p["type"] == "FIRST_COME" for p in prizes) > 1 or sum(p["stock"] for p in prizes) > 1000:
        raise SetupError("회차당 선착순은 최대 1개, 시연 쿠폰 합계는 최대 1000장입니다.")
    return cfg


def digest(cfg):
    return hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()


def lookup(db, name, cfg):
    host = cfg["host_id"]
    if not db.execute(
        "SELECT 1 FROM public.users WHERE id=%s AND provider_subject NOT LIKE 'qkok-demo:v1:%%'",
        (host,),
    ).fetchone():
        raise SetupError("시연 DB에서 가상 참여자와 다른 호스트 계정을 확인하세요.")
    take = db.execute(
        """
        SELECT t.room_id,t.settings_hash,r.status,r.host_id,r.title,p.user_id
        FROM qkok_rehearsal.takes t LEFT JOIN public.chat_rooms r ON r.id=t.room_id
        LEFT JOIN public.chat_room_participants p ON p.chat_room_id=r.id AND p.user_id=r.host_id
        WHERE t.name=%s
    """,
        (name,),
    ).fetchone()
    if take and (take[1] != digest(cfg) or take[3:] != (host, cfg["title"], host)):
        raise SetupError("동일 회차의 설정 또는 기존 행사 정보가 다릅니다. 새 이름을 사용하세요.")
    if take:
        check_profile(db, name)
    return take


def prepare_room(db, name, cfg, apply):
    check_schema(db)
    take = lookup(db, name, cfg)
    current, missing = ensure_users(db, cfg["participants"], apply)
    summary = f"사용자 기존 {current}명·추가 {missing}명"
    if take:
        return f"기존 행사 {take[0]} ({take[2]}) 유지 | {summary}"
    if not apply:
        return f"새 행사와 호스트 입장 준비 예정 | {summary}"
    for _ in range(5):
        code = "".join(secrets.choice("23456789ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(8))
        row = db.execute(
            """INSERT INTO public.chat_rooms(host_id,title,join_code,status)
            VALUES (%s,%s,%s,'SCHEDULED') ON CONFLICT(join_code) DO NOTHING RETURNING id,embedding_profile""",
            (cfg["host_id"], cfg["title"], code),
        ).fetchone()
        if row:
            if row[1] != PROFILE:
                raise SetupError("새 행사의 기본 임베딩 프로필을 확인하세요.")
            break
    else:
        raise SetupError("행사 참여 코드 충돌로 중단했습니다.")
    db.execute(
        "INSERT INTO public.chat_room_participants(chat_room_id,user_id) VALUES (%s,%s)",
        (row[0], cfg["host_id"]),
    )
    db.execute(
        "INSERT INTO qkok_rehearsal.takes(name,room_id,settings_hash) VALUES (%s,%s,%s)",
        (name, row[0], digest(cfg)),
    )
    return f"새 행사 {row[0]} (SCHEDULED) | {summary} | 호스트가 직접 시작하세요."
