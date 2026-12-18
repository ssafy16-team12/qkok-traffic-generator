-- 격리된 qkok_demo DB 관리자 전용. 큐콕 Flyway V2 적용 후 최초 한 번만 실행한다.
BEGIN;
DO $$
BEGIN
    IF current_database() <> 'qkok_demo' OR current_user = 'qkok_seed' THEN
        RAISE EXCEPTION '격리 시연 DB 관리자로 실행하세요';
    END IF;
END $$;

CREATE ROLE qkok_seed LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
CREATE SCHEMA qkok_rehearsal;
REVOKE ALL ON SCHEMA qkok_rehearsal FROM PUBLIC;
CREATE TABLE qkok_rehearsal.marker (
    id boolean PRIMARY KEY CHECK (id),
    instance uuid NOT NULL DEFAULT gen_random_uuid()
);
INSERT INTO qkok_rehearsal.marker VALUES (true, DEFAULT);
CREATE TABLE qkok_rehearsal.actors (
    ordinal integer PRIMARY KEY CHECK (ordinal BETWEEN 1 AND 20000),
    user_id bigint NOT NULL UNIQUE
);
GRANT CONNECT ON DATABASE qkok_demo TO qkok_seed;
GRANT USAGE ON SCHEMA qkok_rehearsal, public TO qkok_seed;
GRANT SELECT ON qkok_rehearsal.marker TO qkok_seed;
GRANT SELECT, INSERT ON qkok_rehearsal.actors, public.users TO qkok_seed;
COMMIT;
