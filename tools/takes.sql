-- bootstrap.sql 실행 후 격리 DB 소유자가 최초 한 번 적용한다.
BEGIN;
DO $$
BEGIN
    IF current_database() <> 'qkok_demo' OR current_user = 'qkok_seed'
       OR NOT EXISTS (SELECT 1 FROM qkok_rehearsal.marker WHERE id) THEN
        RAISE EXCEPTION '시연 DB 표식을 확인하세요';
    END IF;
END $$;
CREATE TABLE qkok_rehearsal.takes (
    name text PRIMARY KEY,
    room_id bigint NOT NULL UNIQUE,
    settings_hash text NOT NULL
);
CREATE TABLE qkok_rehearsal.batches (
    take_name text PRIMARY KEY REFERENCES qkok_rehearsal.takes(name),
    giveaway_ids bigint[] NOT NULL
);
GRANT SELECT, INSERT ON qkok_rehearsal.takes, qkok_rehearsal.batches,
    public.chat_rooms, public.chat_room_participants, public.giveaways, public.coupons TO qkok_seed;

-- 행사 종료와 경품 등록이 동시에 진행되지 않게 등록 직전에 해당 회차 한 행만 잠근다.
-- 실행 역할에 행사 UPDATE 권한을 부여하지 않는다.
CREATE FUNCTION qkok_rehearsal.lock_live(bigint) RETURNS boolean
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog
AS $$
    SELECT r.status = 'LIVE'
    FROM public.chat_rooms r JOIN qkok_rehearsal.takes t ON r.id=t.room_id
    WHERE r.id=$1 FOR UPDATE OF r
$$;
REVOKE ALL ON FUNCTION qkok_rehearsal.lock_live(bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION qkok_rehearsal.lock_live(bigint) TO qkok_seed;
COMMIT;
