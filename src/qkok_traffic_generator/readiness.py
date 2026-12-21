"""Flyway의 저장·분류·임베딩 구조를 데이터 조회 없이 확인한다."""

from .seed import SetupError

PROFILE = "oai-te3l-1536-sym-v1"
SUPPORTED_PROFILES = (PROFILE, "oai-te3s-1536-sym-v1")
COLUMNS = {
    "questions": {
        "stage": "varchar(20)",
        "claim_token": "uuid",
        "lease_until": "timestamptz",
        "content_version": "int8",
        "attempts": "int4",
        "next_attempt_at": "timestamptz",
        "last_error_code": "varchar(40)",
        "retry_batch_limit": "int4",
        "source": "varchar(10)",
        "embedding": "vector(1536)",
        "embedding_profile": "varchar(50)",
        "embedding_version": "int8",
        "match_similarity": "float8",
        "joined_at": "timestamptz",
    },
    "chat_rooms": {"embedding_profile": "varchar(50)", "end_stream_id": "varchar(40)"},
    "room_cursor": {"last_chat_seq": "int8", "last_stream_id": "varchar(40)"},
    "question_groups": {"representative_question_id": "int8"},
}


def check_schema(db):
    rows = db.execute(
        """
        SELECT c.relname,a.attname,
          CASE WHEN t.typname='varchar' THEN 'varchar('||(a.atttypmod-4)||')'
               WHEN t.typname='vector' AND EXISTS (
                  SELECT 1 FROM pg_depend d JOIN pg_extension e ON e.oid=d.refobjid
                  WHERE d.classid='pg_type'::regclass AND d.objid=t.oid
                    AND d.refclassid='pg_extension'::regclass AND d.deptype='e'
                    AND e.extname='vector')
               THEN 'vector('||a.atttypmod||')'
               ELSE t.typname::text END
        FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid
        JOIN pg_type t ON t.oid=a.atttypid
        WHERE c.relnamespace='public'::regnamespace AND a.attnum>0 AND NOT a.attisdropped
          AND c.relname = ANY(%s)
    """,
        (list(COLUMNS),),
    ).fetchall()
    actual = {(table, column): kind for table, column, kind in rows}
    for table, columns in COLUMNS.items():
        for column, kind in columns.items():
            if actual.get((table, column)) != kind:
                raise SetupError(
                    f"큐콕 MVP 스키마와 pgvector를 확인하세요. {table}.{column} 불일치"
                )


def check_profile(db, take):
    row = db.execute(
        """
        SELECT r.embedding_profile FROM qkok_rehearsal.takes t
        JOIN public.chat_rooms r ON r.id=t.room_id WHERE t.name=%s
    """,
        (take,),
    ).fetchone()
    if not row or row[0] not in SUPPORTED_PROFILES:
        raise SetupError("등록된 회차와 행사 임베딩 프로필을 확인하세요.")
