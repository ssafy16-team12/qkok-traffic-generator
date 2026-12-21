"""시연 서버에서만 실행하는 격리 DB 준비 도구."""

import argparse
import os
from contextlib import contextmanager
from pathlib import Path

import psycopg


class SetupError(Exception):
    """화면에 표시해도 되는 점검 오류."""


def count_arg(value: str) -> int:
    if value.isascii() and value.isdecimal() and len(value) <= 5 and 1 <= int(value) <= 20000:
        return int(value)
    raise argparse.ArgumentTypeError("사용자 수는 1~20000명입니다.")


def connect():
    port = os.getenv("QKOK_DEMO_PGPORT", "5432")
    password = os.getenv("QKOK_DEMO_PGPASSWORD")
    if (
        not password
        or not port.isascii()
        or not port.isdecimal()
        or len(port) > 5
        or not 1 <= int(port) <= 65535
    ):
        raise SetupError("시연 DB 비밀번호와 로컬 포트를 확인하세요.")
    return psycopg.connect(
        host="127.0.0.1",
        hostaddr="127.0.0.1",
        port=int(port),
        dbname="qkok_demo",
        user="qkok_seed",
        password=password,
        connect_timeout=5,
        options="-c search_path=pg_catalog -c lock_timeout=5s -c statement_timeout=30s",
    )


@contextmanager
def database(apply: bool, *, snapshot: bool = False):
    with connect() as db:
        if snapshot:
            if apply:
                raise SetupError("스냅샷 조회에는 쓰기를 허용하지 않습니다.")
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        elif not apply:
            db.execute("SET TRANSACTION READ ONLY")
        safe = db.execute("""
            SELECT current_database()='qkok_demo' AND current_user='qkok_seed'
              AND session_user=current_user AND NOT rolsuper AND NOT rolcreatedb
              AND NOT rolcreaterole AND NOT rolbypassrls
              AND NOT has_schema_privilege('qkok_rehearsal','CREATE')
              AND NOT has_table_privilege('qkok_rehearsal.marker','INSERT,UPDATE,DELETE,TRUNCATE')
              AND NOT has_table_privilege('public.users','UPDATE,DELETE,TRUNCATE')
              AND has_table_privilege('public.users','INSERT')
              AND has_table_privilege('qkok_rehearsal.actors','INSERT')
              AND NOT has_table_privilege('qkok_rehearsal.actors','UPDATE,DELETE,TRUNCATE')
            FROM pg_roles WHERE rolname=current_user
        """).fetchone()
        if safe != (True,):
            raise SetupError("시연 DB 또는 전용 역할 권한이 올바르지 않습니다.")
        marker = db.execute("SELECT instance FROM qkok_rehearsal.marker WHERE id").fetchone()
        if not marker or not marker[0]:
            raise SetupError("시연 DB 표식이 없습니다.")
        if apply:
            db.execute("SELECT pg_advisory_xact_lock(171224)")
        yield db


def inspect_users(db) -> int:
    columns = db.execute("""
        SELECT column_name,data_type,character_maximum_length,is_identity
        FROM information_schema.columns WHERE table_schema='public' AND table_name='users'
    """).fetchall()
    required = {
        ("id", "bigint", None, "YES"),
        ("provider", "character varying", 20, "NO"),
        ("provider_subject", "character varying", 255, "NO"),
        ("nickname", "character varying", 50, "NO"),
    }
    if not required.issubset(columns):
        raise SetupError("큐콕 users V2 필드와 일치하지 않습니다.")
    count, maximum, invalid = db.execute("""
        SELECT count(*),coalesce(max(a.ordinal),0),count(*) FILTER (
            WHERE u.id IS NULL OR u.provider IS DISTINCT FROM 'google'
            OR u.provider_subject IS DISTINCT FROM 'qkok-demo:v1:' || a.ordinal)
        FROM qkok_rehearsal.actors a LEFT JOIN public.users u ON u.id=a.user_id
    """).fetchone()
    orphan = db.execute("""
        SELECT EXISTS(SELECT 1 FROM public.users u
          WHERE provider='google' AND provider_subject LIKE 'qkok-demo:v1:%'
          AND NOT EXISTS(SELECT 1 FROM qkok_rehearsal.actors a WHERE a.user_id=u.id))
    """).fetchone()[0]
    if invalid or maximum != count or orphan:
        raise SetupError(
            "합성 식별자 충돌 또는 시연 사용자 기록 불일치. 기존 데이터는 수정하지 않습니다."
        )
    return count


def ensure_users(db, target: int, apply: bool) -> tuple[int, int]:
    current = inspect_users(db)
    missing = max(0, target - current)
    if apply and missing:
        db.execute(
            """
            WITH added AS (
              INSERT INTO public.users(provider,provider_subject,nickname)
              SELECT 'google','qkok-demo:v1:'||n,
                 (ARRAY['푸른','밝은','용감한','차분한','즐거운','신나는'])[(n-1)%%6+1]
                 || (ARRAY['여우','고래','수달','하늘','토끼','나무','별'])[(n-1)%%7+1]
                 || n
              FROM generate_series(%s::int,%s::int) n RETURNING id,provider_subject
            )
            INSERT INTO qkok_rehearsal.actors(ordinal,user_id)
            SELECT split_part(provider_subject,':',3)::int,id FROM added
        """,
            (current + 1, target),
        )
        if inspect_users(db) != target:
            raise SetupError("등록 수가 목표와 달라 취소했습니다.")
    return current, missing


def add_mode(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--dry-run", action="store_true", help="읽기 전용 사전 확인 (기본값)")
    group.add_argument("--apply", action="store_true", help="격리 시연 DB에 적용")


def main() -> int:
    parser = argparse.ArgumentParser(description="큐콕 시연 서버 준비", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    doctor = commands.add_parser("doctor", allow_abbrev=False, help="시연 DB와 등록 상태 점검")
    doctor.add_argument("--take", help="기존 회차의 임베딩 프로필도 확인")
    users = commands.add_parser("users", allow_abbrev=False, help="시연 사용자 확보")
    users.add_argument("--count", type=count_arg, required=True)
    add_mode(users)
    for command in ("demo", "prizes"):
        sub = commands.add_parser(
            command,
            allow_abbrev=False,
            help="행사 준비" if command == "demo" else "LIVE 회차 경품 최초 등록",
        )
        sub.add_argument("--take", required=True, help="촬영 회차 이름")
        sub.add_argument("-c", "--config", type=Path, default=Path("demo.local.yaml"))
        add_mode(sub)
    args = parser.parse_args()
    apply = getattr(args, "apply", False)
    try:
        with database(apply) as db:
            if args.command == "doctor":
                from .readiness import check_profile, check_schema

                check_schema(db)
                if args.take is not None:
                    check_profile(db, args.take)
                count = inspect_users(db)
                message = f"시연 DB·사용자·분류 구조 확인 | 등록 {count}명 | 인증·입장·AI 미검증"
            elif args.command in ("demo", "prizes"):
                from .takes import prepare_room, read_take

                config = read_take(args.config, args.take)
                if args.command == "demo":
                    message = prepare_room(db, args.take, config, apply)
                else:
                    from .stock import prepare_prizes

                    message = prepare_prizes(db, args.take, config, apply)
            else:
                current, missing = ensure_users(db, args.count, apply)
                message = f"기존 {current}명 | 추가 {missing}명 | 목표 {args.count}명"
    except SetupError as error:
        parser.error(str(error))
    except (psycopg.Error, OSError, ValueError):
        parser.error("시연 DB 처리 실패. 접속·권한·스키마를 확인하고 재실행 전 상태를 점검하세요.")
    print("적용 완료" if apply else "읽기 전용", "|", message)
    return 0
